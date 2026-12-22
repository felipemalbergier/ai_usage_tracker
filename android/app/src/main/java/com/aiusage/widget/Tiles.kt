package com.aiusage.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.text.format.DateFormat
import android.widget.RemoteViews
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import kotlin.math.roundToInt

/** One 1×1 tile per subscription. Each provider only says which service it shows. */
abstract class TileProvider(private val service: String) : AppWidgetProvider() {

    override fun onEnabled(ctx: Context) = FetchWorker.schedulePeriodic(ctx)

    override fun onUpdate(ctx: Context, mgr: AppWidgetManager, ids: IntArray) {
        ids.forEach { mgr.updateAppWidget(it, Tiles.render(ctx, service, javaClass, it)) }
        FetchWorker.schedulePeriodic(ctx)
        FetchWorker.refreshNow(ctx)
    }

    override fun onReceive(ctx: Context, intent: Intent) {
        super.onReceive(ctx, intent)
        if (intent.action == Tiles.ACTION_TAP) {
            val id = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, -1)
            if (id == -1) return
            Store.flipPage(ctx, id)
            FetchWorker.refreshFromTap(ctx) // redraws at once, then again with the new data
        }
    }

    override fun onDeleted(ctx: Context, ids: IntArray) = ids.forEach { Store.forgetPage(ctx, it) }

    override fun onDisabled(ctx: Context) {
        if (!Tiles.anyTilePlaced(ctx)) FetchWorker.cancelAll(ctx)
    }
}

class ClaudeTileProvider : TileProvider("claude")
class CodexTileProvider : TileProvider("codex")
class GrokTileProvider : TileProvider("grok")
class OpenRouterTileProvider : TileProvider("openrouter")

/**
 * Design B ("budget bars"), drawn into a bitmap.
 * Page 1: fill = used, white line = share of the window's time already passed.
 * Page 2: exact local clock time each window resets.
 * OpenRouter is pay-as-you-go: page 2 shows dollars spent.
 * With no budget or limit there are only the dollar amounts, on both pages, and no reset times.
 * A tap flips the page and refreshes. Before pairing, a tap opens the app.
 * Works with 1 or 2 windows per service (see HANDOFF.md).
 */
object Tiles {
    const val ACTION_TAP = "com.aiusage.widget.TAP"

    private val PROVIDERS = listOf(
        "claude" to ClaudeTileProvider::class.java,
        "codex" to CodexTileProvider::class.java,
        "grok" to GrokTileProvider::class.java,
        "openrouter" to OpenRouterTileProvider::class.java,
    )
    private val NAMES = mapOf("claude" to "Claude", "codex" to "Codex", "grok" to "Grok", "openrouter" to "OpenRouter")
    private val BRAND = mapOf(
        "claude" to Color.parseColor("#D97757"),
        "codex" to Color.parseColor("#10A37F"),
        "grok" to Color.parseColor("#E7E9EA"),
        "openrouter" to Color.parseColor("#94A3B8"),
    )
    private val OK = Color.parseColor("#46A758")
    private val WARN = Color.parseColor("#F5C542")
    private val BAD = Color.parseColor("#E5484D")
    private val TRACK = Color.parseColor("#2FFFFFFF")
    private val DIM = Color.parseColor("#AAAAAA")
    private const val SIZE = 240f
    private const val STALE_SECS = 3 * 3600

    /**
     * used/elapsed are 0–100; elapsed is null when the reset time is unknown (rolling window).
     * spent/limit are US dollars, only for pay-as-you-go services; limit is null when there is none.
     */
    private data class Win(val label: String, val used: Int, val elapsed: Int?, val resetsAt: Double?, val estimate: Boolean,
                           val spent: Double? = null, val limit: Double? = null)

    private data class Data(val windows: List<Win>, val updated: Double, val error: String?)

    fun anyTilePlaced(ctx: Context): Boolean {
        val mgr = AppWidgetManager.getInstance(ctx)
        return PROVIDERS.any { mgr.getAppWidgetIds(ComponentName(ctx, it.second)).isNotEmpty() }
    }

    fun redrawAll(ctx: Context) {
        val mgr = AppWidgetManager.getInstance(ctx)
        for ((service, cls) in PROVIDERS) {
            mgr.getAppWidgetIds(ComponentName(ctx, cls)).forEach {
                mgr.updateAppWidget(it, render(ctx, service, cls, it))
            }
        }
    }

    fun render(ctx: Context, service: String, cls: Class<*>, widgetId: Int): RemoteViews {
        val v = RemoteViews(ctx.packageName, R.layout.widget_tile)
        val paired = Store.gistId(ctx).isNotEmpty()
        val data = Store.lastJson(ctx)?.let { runCatching { parse(it, service) }.getOrNull() }
            ?: if (paired) Data(emptyList(), 0.0, null) else null
        val note = Store.note(ctx)
        // With only dollar amounts to show, both pages are the same: a tap just refreshes
        val amountsOnly = data != null && data.windows.isNotEmpty() && data.windows.all { it.spent != null && it.limit == null }
        val bmp = if (Store.page(ctx, widgetId) == 0 || amountsOnly) drawUsage(service, data, note)
            else drawResets(ctx, service, data, note)
        v.setImageViewBitmap(R.id.tile, bmp)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val tap = Intent(ctx, cls).setAction(ACTION_TAP).putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widgetId)
        v.setOnClickPendingIntent(
            R.id.tile,
            if (paired) PendingIntent.getBroadcast(ctx, widgetId, tap, flags)
            else PendingIntent.getActivity(ctx, 0, Intent(ctx, MainActivity::class.java), flags)
        )
        return v
    }

    // ------------------------------------------------------------------ data

    /** Reads schema v2 (HANDOFF.md "Data contract"). Keeps the shortest and longest window. */
    private fun parse(raw: String, service: String): Data {
        val root = org.json.JSONObject(raw)
        val now = System.currentTimeMillis() / 1000.0
        val error = root.optJSONObject("errors")?.optString(service)?.takeIf { it.isNotEmpty() }
        val services = root.optJSONArray("services")
        var wins = emptyList<Win>()
        for (i in 0 until (services?.length() ?: 0)) {
            val s = services!!.getJSONObject(i)
            if (s.optString("id") != service) continue
            val arr = s.optJSONArray("windows") ?: continue
            wins = (0 until arr.length()).map { arr.getJSONObject(it) }
                .sortedBy { it.optDouble("seconds", 0.0) }
                .map { w ->
                    val secs = w.optDouble("seconds", 0.0)
                    var resets = if (w.isNull("resets_at")) null else w.optDouble("resets_at")
                    var used = w.optDouble("used_percent", 0.0).roundToInt().coerceIn(0, 100)
                    var spent = if (w.isNull("spent_usd")) null else w.optDouble("spent_usd")
                    val limit = if (w.isNull("limit_usd")) null else w.optDouble("limit_usd")
                    if (resets != null && resets <= now) { // rolled over since last upload
                        resets = null
                        used = 0
                        if (spent != null) spent = 0.0
                    }
                    val elapsed = if (resets != null && secs > 0)
                        (100 - (resets - now) / secs * 100).roundToInt().coerceIn(0, 100) else null
                    Win(w.optString("id"), used, elapsed, resets, w.optBoolean("estimate"), spent, limit)
                }
        }
        if (wins.size > 2) wins = listOf(wins.first(), wins.last())
        return Data(wins, root.optDouble("updated", 0.0), error)
    }

    /** After a tap: how old the PC's upload is, since a tap can't get anything newer than that. */
    fun freshness(json: String): String {
        val age = System.currentTimeMillis() / 1000.0 - org.json.JSONObject(json).optDouble("updated", 0.0)
        return when {
            age > STALE_SECS -> "⚠ PC offline"
            age < 60 -> "✓ up to date"
            else -> "✓ data ${until(age)} old"
        }
    }

    private fun paceColor(w: Win): Int {
        val ahead = w.used - (w.elapsed ?: return if (w.used >= 85) BAD else if (w.used >= 60) WARN else OK)
        return when {
            ahead <= 0 -> OK
            ahead <= 15 -> WARN
            else -> BAD
        }
    }

    private fun until(secs: Double): String {
        val m = (secs / 60).toInt().coerceAtLeast(0)
        return when {
            m < 60 -> "${m}m"
            m < 48 * 60 -> "${m / 60}h ${m % 60}m"
            else -> "${m / 1440}d ${(m % 1440) / 60}h"
        }
    }

    /** $0.42, $12.30, $1234: cents only while they fit and matter. */
    fun dollars(v: Double): String = when {
        v > 0 && v < 0.01 -> "<$0.01"
        v < 999.995 -> "$" + String.format(Locale.US, "%.2f", v)
        else -> "$" + String.format(Locale.US, "%.0f", v)
    }

    private fun clock(ctx: Context, epoch: Double): String {
        val time = if (DateFormat.is24HourFormat(ctx)) "HH:mm" else "h:mm a"
        val target = Calendar.getInstance().apply { timeInMillis = (epoch * 1000).toLong() }
        val today = Calendar.getInstance()
        val sameDay = target.get(Calendar.YEAR) == today.get(Calendar.YEAR) &&
            target.get(Calendar.DAY_OF_YEAR) == today.get(Calendar.DAY_OF_YEAR)
        val pattern = if (sameDay) time else "EEE $time"
        return SimpleDateFormat(pattern, Locale.getDefault()).format(Date(target.timeInMillis))
    }

    // --------------------------------------------------------------- drawing

    private fun canvas(): Pair<Bitmap, Canvas> {
        val bmp = Bitmap.createBitmap(SIZE.toInt(), SIZE.toInt(), Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val p = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#EB16161A") }
        c.drawRoundRect(RectF(0f, 0f, SIZE, SIZE), 66f, 66f, p)
        return bmp to c
    }

    private fun text(c: Canvas, s: String, x: Float, y: Float, size: Float, color: Int,
                     bold: Boolean = false, align: Paint.Align = Paint.Align.LEFT) {
        val p = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            textSize = size; this.color = color; textAlign = align
            typeface = if (bold) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
        }
        c.drawText(s, x, y, p)
    }

    private fun header(c: Canvas, service: String, right: String = "") {
        val name = NAMES.getValue(service)
        val room = SIZE - 52f - if (right.isEmpty()) 0f else 40f
        val width = Paint().apply { textSize = 32f; typeface = Typeface.DEFAULT_BOLD }.measureText(name)
        val size = if (width > room) 32f * room / width else 32f // "OpenRouter" is long
        text(c, name, 26f, 62f, size, BRAND.getValue(service), bold = true)
        text(c, right, SIZE - 26f, 62f, 32f, Color.WHITE, bold = true, align = Paint.Align.RIGHT)
    }

    /** Returns true if it drew a placeholder instead of data. */
    private fun placeholder(c: Canvas, data: Data?, note: String?): Boolean {
        val msg = when {
            data == null -> listOf("Open app", "to set up")
            data.windows.isEmpty() && data.error != null -> listOf("⚠ can't", "read usage")
            data.windows.isEmpty() -> listOf("No data", "yet")
            else -> return false
        }
        text(c, msg[0], SIZE / 2, 130f, 26f, DIM, align = Paint.Align.CENTER)
        text(c, msg[1], SIZE / 2, 162f, 26f, DIM, align = Paint.Align.CENTER)
        if (note != null) text(c, note, SIZE / 2, 214f, 25f, Color.WHITE, align = Paint.Align.CENTER)
        return true
    }

    private fun isStale(data: Data, now: Double) = now - data.updated > STALE_SECS

    /** Page 1: usage bars. */
    private fun drawUsage(service: String, data: Data?, note: String?): Bitmap {
        val (bmp, c) = canvas()
        val now = System.currentTimeMillis() / 1000.0
        header(c, service)
        if (placeholder(c, data, note)) return bmp
        data!!

        if (data.windows.size == 1) {
            drawBar(c, data.windows[0], 112f, 40f)
        } else {
            drawBar(c, data.windows[0], 94f, 34f)
            drawBar(c, data.windows[1], 150f, 34f)
        }

        // Empty unless there's something to say; reset times are on page 2.
        val footer = note ?: if (isStale(data, now)) "⚠ PC offline" else return bmp
        text(c, footer, SIZE / 2, 214f, 25f, if (note != null) Color.WHITE else DIM, align = Paint.Align.CENTER)
        return bmp
    }

    private fun drawBar(c: Canvas, w: Win, top: Float, h: Float) {
        val left = 70f
        val right = 214f
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        text(c, (if (w.estimate) "~" else "") + w.label, 24f, top + h / 2 + 9f, 24f, DIM)
        if (w.spent != null && w.limit == null) { // no limit, so no honest bar: show the amount
            text(c, dollars(w.spent), right, top + h / 2 + 11f, 32f, Color.WHITE, bold = true, align = Paint.Align.RIGHT)
            return
        }
        p.color = TRACK
        c.drawRoundRect(RectF(left, top, right, top + h), 9f, 9f, p)
        val span = right - left
        if (w.used > 0) {
            p.color = paceColor(w)
            c.drawRoundRect(RectF(left, top, left + span * w.used / 100f, top + h), 9f, 9f, p)
        }
        w.elapsed?.let {
            val x = left + span * it / 100f
            p.color = Color.WHITE
            c.drawRoundRect(RectF(x - 3f, top - 6f, x + 3f, top + h + 6f), 3f, 3f, p)
        }
    }

    /** Page 2: exact reset clock time per window, or dollars spent for pay-as-you-go services. */
    private fun drawResets(ctx: Context, service: String, data: Data?, note: String?): Bitmap {
        val (bmp, c) = canvas()
        val now = System.currentTimeMillis() / 1000.0
        header(c, service, "↻")
        if (placeholder(c, data, note)) return bmp
        data!!

        val rows = data.windows
        val tops = if (rows.size == 1) listOf(118f) else listOf(100f, 168f)
        rows.forEachIndexed { i, w ->
            val y = tops[i]
            text(c, w.label, 24f, y, 24f, DIM)
            val (big, small) = when {
                w.spent != null -> dollars(w.spent) to (w.limit?.let { "of ${dollars(it)}" } ?: "")
                w.resetsAt != null -> clock(ctx, w.resetsAt) to "in ${until(w.resetsAt - now)}"
                w.used == 0 -> "not started" to ""
                else -> "rolling" to "no fixed reset"
            }
            text(c, big, SIZE - 24f, y, if (big.length > 9) 26f else 30f, Color.WHITE, bold = true, align = Paint.Align.RIGHT)
            if (small.isNotEmpty()) text(c, small, SIZE - 24f, y + 30f, 22f, DIM, align = Paint.Align.RIGHT)
        }
        if (note != null) text(c, note, SIZE / 2, 226f, 20f, Color.WHITE, align = Paint.Align.CENTER)
        else if (isStale(data, now)) text(c, "⚠ PC offline", SIZE / 2, 226f, 20f, WARN, align = Paint.Align.CENTER)
        return bmp
    }
}
