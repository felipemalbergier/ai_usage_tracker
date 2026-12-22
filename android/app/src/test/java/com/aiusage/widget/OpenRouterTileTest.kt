package com.aiusage.widget

import android.app.Application
import android.graphics.Bitmap
import android.graphics.drawable.BitmapDrawable
import android.widget.FrameLayout
import android.widget.ImageView
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/** Draws the real tile with real pixels. The pictures land in build/tiles for a look by eye. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class OpenRouterTileTest {
    private val ctx = ApplicationProvider.getApplicationContext<Application>()
    private val now = System.currentTimeMillis() / 1000
    private val green = 0xFF46A758.toInt()

    @Before
    fun setUp() = Store.setGistId(ctx, "0123456789abcdef0123")

    private fun window(id: String, secs: Int, used: String, spent: Double, limit: String) =
        """{"id":"$id","seconds":$secs,"used_percent":$used,"resets_at":${now + secs / 4},"estimate":false,""" +
            """"spent_usd":$spent,"limit_usd":$limit}"""

    private fun draw(name: String, page: Int, vararg windows: String): Bitmap {
        val json = """{"version":2,"updated":$now,"errors":{},"services":[{"id":"openrouter","name":"OpenRouter",""" +
            """"source":"api","windows":[${windows.joinToString(",")}]}]}"""
        Store.saveResult(ctx, json, null)
        if (Store.page(ctx, 1) != page) Store.flipPage(ctx, 1)
        val tile = Tiles.render(ctx, "openrouter", OpenRouterTileProvider::class.java, 1).apply(ctx, FrameLayout(ctx))
        val bmp = (tile.findViewById<ImageView>(R.id.tile).drawable as BitmapDrawable).bitmap
        val out = File("build/tiles").apply { mkdirs() }.resolve("$name.png")
        out.outputStream().use { bmp.compress(Bitmap.CompressFormat.PNG, 100, it) }
        return bmp
    }

    /** Nothing may touch the tile's right edge, so the long name and the amounts must fit. */
    private fun assertFits(b: Bitmap) {
        val background = b.getPixel(232, 120)
        for (y in 70 until 170) assertEquals("row $y", background, b.getPixel(228, y))
    }

    @Test
    fun budgetDrawsTwoBarsAndPageTwoShowsDollars() {
        val day = window("1d", 86_400, "40.0", 0.26, "0.65")
        val month = window("mo", 2_678_400, "31.0", 6.2, "20.0")
        val bars = draw("budget-page1", 0, day, month)
        assertEquals(green, bars.getPixel(90, 111))
        assertEquals(green, bars.getPixel(90, 167))
        assertFits(bars)
        assertFits(draw("budget-page2", 1, day, month))
    }

    @Test
    fun withoutALimitThereIsNoBar() {
        val b = draw("no-limit-page1", 0, window("1d", 86_400, "null", 0.26, "null"),
            window("mo", 2_678_400, "null", 1234.5, "null"))
        assertNotEquals(green, b.getPixel(90, 111))
        assertTrue((70 until 214).any { b.getPixel(it, 111) == 0xFFFFFFFF.toInt() })
        assertFits(b)
        val afterTap = draw("no-limit-page2", 1, window("1d", 86_400, "null", 0.26, "null"),
            window("mo", 2_678_400, "null", 1234.5, "null"))
        assertTrue("a tap must not add reset times", b.sameAs(afterTap))
    }

    @Test
    fun dollarsStayShort() {
        assertEquals("$0.00", Tiles.dollars(0.0))
        assertEquals("<$0.01", Tiles.dollars(0.004))
        assertEquals("$12.30", Tiles.dollars(12.3))
        assertEquals("$1235", Tiles.dollars(1234.56))
    }
}
