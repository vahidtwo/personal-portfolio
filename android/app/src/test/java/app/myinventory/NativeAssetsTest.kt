package app.myinventory

import app.myinventory.assets.AssetsModel
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NativeAssetsTest {
    @Test fun parsesAssetsPayload() {
        val page = AssetsModel.parsePage(JSONObject(
            """
            {
              "total":"1000","total_label":"۱٬۰۰۰",
              "groups":[{"key":"crypto","title":"رمزارز","count":1,"subtotal":"1000","subtotal_label":"۱٬۰۰۰",
                "rows":[{"key":"btc","field":"btc","name":"بیت‌کوین","symbol":"BTC","unit":"BTC","held":true,
                  "quantity":"0.25","quantity_label":"۰٫۲۵","unit_price":"4000","has_price":true,
                  "value":"1000","value_label":"۱٬۰۰۰","manual":false,"buy_total_toman":"800",
                  "buy_total_toman_label":"۸۰۰","gain_toman":"200","gain_toman_label":"۲۰۰","gain_sign":"+"}]}],
              "custom":[{"id":3,"key":"custom:3","name":"ملک","group_key":"property","group_fa":"ملک",
                "value":"500","value_label":"۵۰۰","meta":"","stale":false,"buy_total_toman":null,
                "gain_toman_label":null,"gain_sign":null}],
              "custom_total":"500","custom_total_label":"۵۰۰",
              "custom_groups":[{"key":"property","label":"ملک"},{"key":"other","label":"دیگر"}],
              "car":{"state":"none","value":null,"value_label":null,"count_label":null,"ago":null,"meta":null,"stale":false},
              "missing":[],"empty":false
            }
            """.trimIndent(),
        ))!!
        assertEquals("1000", page.total)
        assertEquals(1, page.groups.size)
        assertEquals("btc", page.groups[0].rows[0].field)
        assertEquals("0.25", page.groups[0].rows[0].quantity)
        assertEquals(3, page.custom[0].id)
        assertEquals("ملک · ۵۰۰ تومان · ملک", AssetsModel.deleteConfirmLine(page.custom[0], "۵۰۰"))
        assertTrue(AssetsModel.heldRows(page).size == 1)
        assertFalse(AssetsModel.carShown(page.car))
        assertNull(AssetsModel.parsePage(JSONObject("""{"total":"0"}""")))
    }

    @Test fun writeResultAndSaveBody() {
        val bad = AssetsModel.writeResult(422, JSONObject("""{"ok":false,"error":"بد","fields":{"btc":"نامعتبر"}}"""))
        assertFalse(bad.ok)
        assertEquals("نامعتبر", bad.fields["btc"])
        val good = AssetsModel.writeResult(200, JSONObject("""{"ok":true,"title":"ذخیره شد"}"""))
        assertTrue(good.ok)
        val body = AssetsModel.saveBody(mapOf("btc" to "1"), mapOf("btc" to "10"))
        assertEquals("1", body.getJSONObject("quantities").getString("btc"))
        assertEquals("10", body.getJSONObject("buy").getString("btc"))
    }

    @Test fun paths() {
        assertTrue(AssetsModel.isAssetsPath("/assets"))
        assertTrue(AssetsModel.isAssetsPath("/assets?edit=1"))
        assertTrue(AssetsModel.isAssetsPath("/profile?tab=assets"))
        assertFalse(AssetsModel.isAssetsPath("/dashboard?tab=daily"))
    }

    @Test fun quickAddsMatchLiveWelcome() {
        assertEquals(5, AssetsModel.QUICK_ADDS.size)
        assertEquals("gold_grams", AssetsModel.QUICK_ADDS[0].field)
        assertEquals("نقد", AssetsModel.QUICK_ADDS.last().title)
        val row = AssetsModel.rowForField(
            AssetsModel.parsePage(JSONObject("""{"total":"0","groups":[],"custom":[],"custom_groups":[],"car":{"state":"none"},"missing":[],"empty":true}"""))!!,
            "usd",
        )!!
        assertEquals("دلار آمریکا", row.name)
    }
}
