package com.aiusage.widget

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView

/** Setup only: store the Gist ID. Also opened by the pairing link aiusage://pair?gist=<id>. */
class MainActivity : Activity() {
    private lateinit var input: EditText
    private lateinit var status: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        input = findViewById(R.id.gistId)
        status = findViewById(R.id.status)
        input.setText(Store.gistId(this))
        findViewById<Button>(R.id.save).setOnClickListener { save(input.text.toString()) }

        val err = Store.lastError(this)
        status.text = when {
            err != null -> "Last refresh failed: $err"
            Store.lastJson(this) != null -> "Connected. Last refresh OK."
            else -> ""
        }
        handleLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLink(intent)
    }

    private fun handleLink(intent: Intent?) {
        val gist = intent?.data?.getQueryParameter("gist") ?: return
        val id = parseGistId(gist) ?: return
        val current = Store.gistId(this)
        input.setText(id)
        // Any web page can open an aiusage:// link. Only the first pairing is automatic; switching
        // an existing pairing to another Gist needs a tap on Save, so a page can't swap it silently.
        if (current.isEmpty() || current == id) save(id)
        else status.text = "A link wants to switch this phone to a different Gist. Tap Save only if you opened it yourself."
    }

    private fun save(raw: String) {
        val id = parseGistId(raw)
        if (id == null) {
            status.text = "That doesn't look like a Gist ID or link."
            return
        }
        input.setText(id)
        Store.setGistId(this, id)
        FetchWorker.schedulePeriodic(this)
        FetchWorker.refreshNow(this)
        status.text = "Paired. Now add the tiles: long-press your home screen → Widgets → AI Usage Tiles."
    }

    companion object {
        /** Accepts a bare ID, a gist.github.com URL, or the aiusage://pair link. */
        fun parseGistId(raw: String): String? =
            Regex("[0-9a-fA-F]{20,40}").findAll(raw.trim()).lastOrNull()?.value?.lowercase()
    }
}
