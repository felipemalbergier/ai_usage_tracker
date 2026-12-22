package com.aiusage.widget

import android.content.Context

/** Tiny wrapper around SharedPreferences. */
object Store {
    private const val PREFS = "ai_usage"

    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun gistId(ctx: Context): String = prefs(ctx).getString("gist_id", "") ?: ""
    fun setGistId(ctx: Context, id: String) = prefs(ctx).edit().putString("gist_id", id).apply()

    fun lastJson(ctx: Context): String? = prefs(ctx).getString("last_json", null)
    fun lastError(ctx: Context): String? = prefs(ctx).getString("last_error", null)

    /** 0 = usage bars, 1 = reset times. Remembered per placed tile. */
    fun page(ctx: Context, widgetId: Int): Int = prefs(ctx).getInt("page_$widgetId", 0)
    fun flipPage(ctx: Context, widgetId: Int) =
        prefs(ctx).edit().putInt("page_$widgetId", 1 - page(ctx, widgetId)).apply()
    fun forgetPage(ctx: Context, widgetId: Int) = prefs(ctx).edit().remove("page_$widgetId").apply()

    /** Short message shown on every tile for a moment after a tap. Expires, so it can't get stuck. */
    fun note(ctx: Context): String? =
        prefs(ctx).getString("note", null)?.takeIf { System.currentTimeMillis() < prefs(ctx).getLong("note_until", 0) }
    fun setNote(ctx: Context, note: String?, millis: Long = 0) =
        prefs(ctx).edit().putString("note", note).putLong("note_until", System.currentTimeMillis() + millis).apply()

    fun saveResult(ctx: Context, json: String?, error: String?) {
        val e = prefs(ctx).edit().putString("last_error", error)
        if (json != null) e.putString("last_json", json)
        e.apply()
    }
}
