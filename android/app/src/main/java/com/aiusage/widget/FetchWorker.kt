package com.aiusage.widget

import android.content.Context
import android.os.Build
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.TimeUnit

/** Downloads usage.json from the secret Gist and redraws every widget. */
class FetchWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {

    override suspend fun doWork(): Result {
        val ctx = applicationContext
        val id = Store.gistId(ctx).trim()
        val tapped = inputData.getBoolean(KEY_TAPPED, false)
        if (id.isEmpty()) {
            Store.saveResult(ctx, null, "No Gist ID set")
            Tiles.redrawAll(ctx)
            return Result.success()
        }
        return try {
            val json = withContext(Dispatchers.IO) { fetch(id) }
            JSONObject(json) // validate
            Store.saveResult(ctx, json, null)
            if (tapped) flash(ctx, Tiles.freshness(json)) else Tiles.redrawAll(ctx)
            Result.success()
        } catch (e: CancellationException) {
            throw e // a newer tap replaced this one
        } catch (e: Exception) {
            Store.saveResult(ctx, null, e.message ?: e.javaClass.simpleName)
            if (tapped) {
                flash(ctx, failure(e))
                return Result.failure() // the user can tap again; the periodic refresh goes on
            }
            Tiles.redrawAll(ctx)
            Result.retry()
        }
    }

    /** Shows the outcome of a tap on the tiles for a moment, then the normal tile again. */
    private suspend fun flash(ctx: Context, note: String) {
        Store.setNote(ctx, note, NOTE_MS)
        Tiles.redrawAll(ctx)
        delay(NOTE_MS)
        Store.setNote(ctx, null)
        Tiles.redrawAll(ctx)
    }

    /** The changing "t" keeps caches on the way from answering with an older upload. */
    private fun fetch(id: String): String {
        val gist = JSONObject(get("https://api.github.com/gists/$id?t=${System.currentTimeMillis()}"))
        val file = gist.getJSONObject("files").getJSONObject("usage.json")
        return if (file.optBoolean("truncated")) get(file.getString("raw_url")) else file.getString("content")
    }

    private fun get(url: String): String {
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 15_000
        conn.readTimeout = 15_000
        conn.useCaches = false
        conn.setRequestProperty("Cache-Control", "no-cache")
        conn.setRequestProperty("Accept", "application/vnd.github+json")
        conn.setRequestProperty("User-Agent", "ai-usage-tiles")
        try {
            if (conn.responseCode != 200) throw HttpError(conn.responseCode)
            return conn.inputStream.bufferedReader().use { it.readText() }
        } finally {
            conn.disconnect()
        }
    }

    class HttpError(val code: Int) : Exception("GitHub HTTP $code")

    companion object {
        const val ONE_TIME = "ai-usage-now"
        private const val KEY_TAPPED = "tapped"
        private const val NOTE_MS = 4_000L
        private const val UPDATING_MS = 40_000L // longer than the network timeouts
        private val network = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        fun schedulePeriodic(ctx: Context) {
            val req = PeriodicWorkRequestBuilder<FetchWorker>(15, TimeUnit.MINUTES)
                .setConstraints(network).build()
            WorkManager.getInstance(ctx)
                .enqueueUniquePeriodicWork("ai-usage-periodic", ExistingPeriodicWorkPolicy.KEEP, req)
        }

        /**
         * A tap refreshes at once: no network constraint, so being offline is reported instead of
         * waited out, and expedited where that needs no foreground service (Android 12+).
         */
        fun refreshFromTap(ctx: Context) {
            Store.setNote(ctx, "updating…", UPDATING_MS)
            Tiles.redrawAll(ctx)
            val req = OneTimeWorkRequestBuilder<FetchWorker>().setInputData(workDataOf(KEY_TAPPED to true))
            if (Build.VERSION.SDK_INT >= 31) req.setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
            WorkManager.getInstance(ctx)
                .enqueueUniqueWork(ONE_TIME, ExistingWorkPolicy.REPLACE, req.build())
        }

        fun failure(e: Exception): String = when {
            e is HttpError && e.code == 404 -> "⚠ pair again"
            e is HttpError && (e.code == 403 || e.code == 429) -> "⚠ GitHub limit"
            e is IOException -> "⚠ no internet"
            else -> "⚠ update failed"
        }

        fun refreshNow(ctx: Context) {
            val req = OneTimeWorkRequestBuilder<FetchWorker>().setConstraints(network).build()
            WorkManager.getInstance(ctx)
                .enqueueUniqueWork(ONE_TIME, ExistingWorkPolicy.REPLACE, req)
        }

        fun cancelAll(ctx: Context) {
            WorkManager.getInstance(ctx).cancelUniqueWork("ai-usage-periodic")
        }
    }
}
