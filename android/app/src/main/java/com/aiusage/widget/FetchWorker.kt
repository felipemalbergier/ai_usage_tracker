package com.aiusage.widget

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.TimeUnit

/** Downloads usage.json from the secret Gist and redraws every widget. */
class FetchWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        val ctx = applicationContext
        val id = Store.gistId(ctx).trim()
        if (id.isEmpty()) {
            Store.saveResult(ctx, null, "No Gist ID set")
            Tiles.redrawAll(ctx)
            return Result.success()
        }
        return try {
            val json = withContext(Dispatchers.IO) { fetch(id) }
            JSONObject(json) // validate
            Store.saveResult(ctx, json, null)
            Tiles.redrawAll(ctx)
            Result.success()
        } catch (e: Exception) {
            Store.saveResult(ctx, null, e.message ?: e.javaClass.simpleName)
            Tiles.redrawAll(ctx)
            Result.retry()
        }
    }

    private fun fetch(id: String): String {
        val gist = JSONObject(get("https://api.github.com/gists/$id"))
        val file = gist.getJSONObject("files").getJSONObject("usage.json")
        return if (file.optBoolean("truncated")) get(file.getString("raw_url")) else file.getString("content")
    }

    private fun get(url: String): String {
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 15_000
        conn.readTimeout = 15_000
        conn.setRequestProperty("Accept", "application/vnd.github+json")
        conn.setRequestProperty("User-Agent", "ai-usage-tiles")
        try {
            if (conn.responseCode != 200) throw RuntimeException("GitHub HTTP ${conn.responseCode}")
            return conn.inputStream.bufferedReader().use { it.readText() }
        } finally {
            conn.disconnect()
        }
    }

    companion object {
        private val network = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        fun schedulePeriodic(ctx: Context) {
            val req = PeriodicWorkRequestBuilder<FetchWorker>(15, TimeUnit.MINUTES)
                .setConstraints(network).build()
            WorkManager.getInstance(ctx)
                .enqueueUniquePeriodicWork("ai-usage-periodic", ExistingPeriodicWorkPolicy.KEEP, req)
        }

        fun refreshNow(ctx: Context) {
            val req = OneTimeWorkRequestBuilder<FetchWorker>().setConstraints(network).build()
            WorkManager.getInstance(ctx)
                .enqueueUniqueWork("ai-usage-now", ExistingWorkPolicy.REPLACE, req)
        }

        fun cancelAll(ctx: Context) {
            WorkManager.getInstance(ctx).cancelUniqueWork("ai-usage-periodic")
        }
    }
}
