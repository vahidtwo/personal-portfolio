package app.myinventory

import app.myinventory.spends.SpendsModel
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NativeSpendsTest {
    @Test fun monthQueryPadsAndPages() {
        assertEquals("/api/spends?month=1405-07", SpendsModel.monthQuery(1405, 7))
        assertEquals("/api/spends?month=1405-07&page=2", SpendsModel.monthQuery(1405, 7, 2))
        assertEquals("/api/spends?month=1405-07&page=2&category=3", SpendsModel.monthQuery(1405, 7, 2, 3))
    }

    @Test fun parsesMonthPayload() {
        val resp = JSONObject(
            """
            {
              "year":1405,"month":7,"month_title":"مهر ۱۴۰۵","month_name":"مهر",
              "is_current_month":true,"is_future_month":false,
              "prev":{"year":1405,"month":6},"next":{"year":1405,"month":8},
              "today_label":"۱۲۵٬۰۰۰","month_label":"۱٬۷۹۹٬۰۰۰",
              "top":[{"name":"خوراک","color":"#0d9f7a","share":42,"share_label":"۴۲٪","amount_label":"۷۵۵٬۰۰۰"}],
              "budget":{"options":[{"scope":"total","label":"کل خرج‌های ماه","archived":false}],
                "rows":[{"scope":"total","label":"کل خرج‌های ماه","limit_label":"۱٬۰۰۰",
                  "spent_label":"۲٬۰۰۰","balance_label":"۱٬۰۰۰","over":true}]},
              "review":{"previous_title":"شهریور ۱۴۰۵","days":"۲۸",
                "total":{"current":"۲٬۰۰۰","previous":"۱٬۰۰۰","delta":"۱٬۰۰۰"},
                "within":"۰","over":"۱","unbudgeted":"۰",
                "categories":[{"id":3,"label":"خوراک","current":"۲٬۰۰۰","previous":"۱٬۰۰۰","delta":"۱٬۰۰۰",
                  "budget_status":"بیش از بودجه","has_spends":true}]},
              "category_label":"خوراک",
              "rest_count":1,
              "rest":[{"name":"رفت‌وآمد","color":"#5248af","share":6,"share_label":"۶٪","amount_label":"۱۰٬۰۰۰"}],
              "groups":[{"date":"2026-09-28","label":"امروز","total_label":"۱۲۵٬۰۰۰",
                "rows":[{"id":9,"jalali":[1405,7,6],"day_label":"امروز","category_id":3,"parent_id":1,
                  "parent_name":"خوراک","name":"نان","icon":"خ","color":"#0d9f7a",
                  "amount":"125000","amount_label":"۱۲۵٬۰۰۰","note":"نانوایی","from_sms":false,
                  "is_sms_bank":false,"category_source":null}]}],
              "count_label":"۱ از ۱ خرج","total_count":1,"page":1,"page_count":1,"has_more":false,
              "more_label":"","has_any":true,"today":[1405,7,6],"yesterday":[1405,7,5]
            }
            """.trimIndent(),
        )
        val m = SpendsModel.parseMonth(resp)!!
        assertEquals(1405, m.year)
        assertEquals(7, m.month)
        assertEquals(1, m.groups.size)
        assertEquals(9, m.groups[0].rows[0].id)
        assertEquals("125000", m.groups[0].rows[0].amount)
        assertEquals(1, m.top.size)
        assertEquals("خوراک", m.top[0].name)
        assertEquals(42, m.top[0].share)
        assertEquals("total", m.budget?.options?.single()?.scope)
        assertEquals("۱٬۰۰۰", m.budget?.rows?.single()?.balanceLabel)
        assertEquals(true, m.budget?.rows?.single()?.over)
        assertEquals("۲۸", m.review?.days)
        assertEquals("۱٬۰۰۰", m.review?.total?.delta)
        assertEquals(3, m.review?.categories?.single()?.id)
        assertEquals("خوراک", m.categoryLabel)
        assertEquals(1, m.restCount)
        assertEquals("رفت‌وآمد", m.rest.single().name)
        val olderServer = JSONObject(resp.toString()).apply { remove("rest"); remove("budget"); remove("review"); remove("category_label") }
        assertTrue(SpendsModel.parseMonth(olderServer)!!.rest.isEmpty())
        assertNull(SpendsModel.parseMonth(olderServer)!!.budget)
        assertNull(SpendsModel.parseMonth(olderServer)!!.review)
        assertEquals("نان · ۱۲۵٬۰۰۰ تومان · امروز", SpendsModel.deleteConfirmLine(m.groups[0].rows[0], "۱۲۵٬۰۰۰"))
        assertTrue(m.isCurrentMonth)
        assertNull(SpendsModel.parseMonth(JSONObject("""{"year":0,"month":1}""")))
    }

    @Test fun parsesCategories() {
        val cats = SpendsModel.parseCategories(JSONObject(
            """{"categories":[{"id":1,"name":"خوراک","slug":"food","icon":"خ","color":"#abc",
              "children":[{"id":3,"name":"نان","slug":"bread"}]}]}""",
        ))!!
        assertEquals(1, cats.size)
        assertEquals(3, cats[0].children[0].id)
        assertNull(SpendsModel.parseCategories(JSONObject("{}")))
    }

    @Test fun writeResultReadsFields() {
        val bad = SpendsModel.writeResult(422, JSONObject("""{"ok":false,"error":"مبلغ","fields":{"amount_toman":"مبلغ باید بیشتر از صفر باشد"}}"""))
        assertFalse(bad.ok)
        assertEquals("مبلغ باید بیشتر از صفر باشد", bad.fields["amount_toman"])
        val good = SpendsModel.writeResult(200, JSONObject("""{"ok":true,"title":"خرج روزانه ذخیره شد.","year":1405,"month":7}"""))
        assertTrue(good.ok)
        assertEquals(1405, good.year)
        assertEquals(7, good.month)
    }

    @Test fun dateChipAndPaths() {
        assertEquals("today", SpendsModel.dateChip(1405, 7, 6, listOf(1405, 7, 6), listOf(1405, 7, 5)))
        assertEquals("yesterday", SpendsModel.dateChip(1405, 7, 5, listOf(1405, 7, 6), listOf(1405, 7, 5)))
        assertEquals("other", SpendsModel.dateChip(1405, 7, 1, listOf(1405, 7, 6), listOf(1405, 7, 5)))
        assertTrue(SpendsModel.isDailyPath("/dashboard?tab=daily&src=notification"))
        assertTrue(SpendsModel.isDailyPath("/dashboard?tab=daily&add=1&src=notification"))
        assertTrue(SpendsModel.wantsAddForm("/dashboard?tab=daily&add=1&src=notification"))
        assertFalse(SpendsModel.wantsAddForm("/dashboard?tab=daily"))
        assertFalse(SpendsModel.isDailyPath("/assets"))
        assertEquals(0xFF0D9F7AL, SpendsModel.parseColor("#0d9f7a"))
    }
}
