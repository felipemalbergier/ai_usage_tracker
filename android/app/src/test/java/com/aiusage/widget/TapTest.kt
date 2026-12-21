package com.aiusage.widget

import android.app.Application
import android.appwidget.AppWidgetManager
import android.content.Intent
import android.view.View
import android.widget.FrameLayout
import androidx.test.core.app.ApplicationProvider
import androidx.work.Configuration
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.testing.WorkManagerTestInitHelper
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowSystemClock
import java.net.UnknownHostException
import java.time.Duration

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [28, 34])
class TapTest {
    private val ctx = ApplicationProvider.getApplicationContext<Application>()
    private var widget = 0

    @Before
    fun setUp() {
        // Work is queued but never run, so no test touches the network.
        WorkManagerTestInitHelper.initializeTestWorkManager(
            ctx, Configuration.Builder().setExecutor { }.setTaskExecutor { it.run() }.build()
        )
        Store.setGistId(ctx, "0123456789abcdef0123")
        widget = shadowOf(AppWidgetManager.getInstance(ctx))
            .createWidget(ClaudeTileProvider::class.java, R.layout.widget_tile)
    }

    private fun tap() = ClaudeTileProvider().onReceive(
        ctx, Intent(Tiles.ACTION_TAP).putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widget)
    )

    @Test
    fun tapRefreshesAndStaysOnThePage() {
        tap()
        assertEquals(0, Store.page(ctx, widget))
        assertEquals("updating…", Store.note(ctx))
        val work = WorkManager.getInstance(ctx).getWorkInfosForUniqueWork(FetchWorker.ONE_TIME).get()
        assertEquals(1, work.count { it.state == WorkInfo.State.ENQUEUED || it.state == WorkInfo.State.RUNNING })
    }

    @Test
    fun doubleTapFlipsAndSlowTapsDoNot() {
        tap(); tap()
        assertEquals(1, Store.page(ctx, widget))
        tap()
        assertEquals(1, Store.page(ctx, widget)) // a third quick tap starts a new pair
        ShadowSystemClock.advanceBy(Duration.ofSeconds(2))
        tap()
        assertEquals(1, Store.page(ctx, widget))
    }

    @Test
    fun unpairedTileOpensTheApp() {
        Store.setGistId(ctx, "")
        val tile = Tiles.render(ctx, "claude", ClaudeTileProvider::class.java, widget).apply(ctx, FrameLayout(ctx))
        tile.findViewById<View>(R.id.tile).performClick()
        assertEquals(MainActivity::class.java.name, shadowOf(ctx).nextStartedActivity.component?.className)
    }

    @Test
    fun notesSayWhatHappenedAndExpire() {
        val now = System.currentTimeMillis() / 1000
        assertEquals("✓ up to date", Tiles.freshness("""{"updated": ${now - 10}}"""))
        assertEquals("✓ data 4m old", Tiles.freshness("""{"updated": ${now - 250}}"""))
        assertEquals("⚠ PC offline", Tiles.freshness("""{"updated": ${now - 4 * 3600}}"""))
        assertEquals("⚠ no internet", FetchWorker.failure(UnknownHostException()))
        assertEquals("⚠ GitHub limit", FetchWorker.failure(FetchWorker.HttpError(403)))
        assertEquals("⚠ pair again", FetchWorker.failure(FetchWorker.HttpError(404)))
        Store.setNote(ctx, "old", -1)
        assertNull(Store.note(ctx))
    }
}
