package app.myinventory

import app.myinventory.assets.AssetDetailChartModel
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NativeAssetDetailTest {
    @Test fun chartableKeysMatchWeb() {
        assertTrue(AssetDetailChartModel.isChartableKey("gold", true))
        assertTrue(AssetDetailChartModel.isChartableKey("btc", true))
        assertFalse(AssetDetailChartModel.isChartableKey("cash", true))
        assertFalse(AssetDetailChartModel.isChartableKey("gold", false))
        assertFalse(AssetDetailChartModel.isChartableKey("", true))
    }

    @Test fun chipFromMatchesWebSignAndFlat() {
        val up = AssetDetailChartModel.chipFrom(100.0, 110.0)
        assertEquals("up", up.kind)
        assertTrue(up.label.startsWith("▲"))
        val down = AssetDetailChartModel.chipFrom(100.0, 90.0)
        assertEquals("down", down.kind)
        assertTrue(down.label.startsWith("▼"))
        val flat = AssetDetailChartModel.chipFrom(100.0, 100.0)
        assertEquals("flat", flat.kind)
        assertEquals("۰٪", flat.label)
    }

    @Test fun seriesForYearPrefersWeeklyAndAllUsesFull() {
        val daily = (0 until 10).map { i ->
            AssetDetailChartModel.Bar(
                t = 1_700_000_000_000L + i * 86_400_000L,
                o = 100.0 + i, h = 110.0 + i, l = 90.0 + i, c = 105.0 + i, label = "d$i",
            )
        }
        val weekly = (0 until 4).map { i ->
            AssetDetailChartModel.Bar(
                t = 1_700_000_000_000L + i * 7 * 86_400_000L,
                o = 100.0, h = 120.0, l = 80.0, c = 110.0 + i, label = "w$i",
            )
        }
        val asset = AssetDetailChartModel.AssetSeries("gold", "طلا", 200.0, daily, weekly)
        val now = daily.last().t
        val year = AssetDetailChartModel.seriesFor(asset, "365", now)
        assertEquals(weekly, year)
        val all = AssetDetailChartModel.seriesFor(asset, "all", now)
        assertEquals(weekly, all)
        val month = AssetDetailChartModel.seriesFor(asset, "30", now)
        assertTrue(month.size >= 2)
        assertTrue(month.all { it.label.startsWith("d") })
    }

    @Test fun scrubChipUsesHoverClose() {
        val bars = listOf(
            AssetDetailChartModel.Bar(1, 100.0, 110.0, 90.0, 100.0, "a"),
            AssetDetailChartModel.Bar(2, 100.0, 120.0, 95.0, 120.0, "b"),
            AssetDetailChartModel.Bar(3, 120.0, 130.0, 100.0, 110.0, "c"),
        )
        val mid = AssetDetailChartModel.scrubChip(bars, 1)
        assertEquals("up", mid.kind)
        val end = AssetDetailChartModel.scrubChip(bars, null)
        assertEquals(AssetDetailChartModel.chipFrom(100.0, 110.0).kind, end.kind)
    }

    @Test fun parsePayloadReadsOhlc() {
        val json = JSONObject(
            """
            {"now":1700000000000,"assets":{"gold":{"name":"طلا","price":1500,
              "daily":[{"t":1,"o":1,"h":2,"l":0.5,"c":1.5,"label":"۱/۱"},{"t":2,"o":1.5,"h":3,"l":1,"c":2,"label":"۱/۲"}],
              "weekly":[]}}}
            """.trimIndent(),
        )
        val payload = AssetDetailChartModel.parsePayload(json)!!
        assertEquals(1, payload.assets.size)
        assertEquals("طلا", payload.assets["gold"]!!.name)
        assertEquals(2, payload.assets["gold"]!!.daily.size)
        assertEquals(2.0, payload.assets["gold"]!!.daily[1].c, 0.0)
    }

    @Test fun formatPriceUsesPersianDigits() {
        assertEquals("۱٬۵۰۰", AssetDetailChartModel.formatPrice(1500.0))
    }
}
