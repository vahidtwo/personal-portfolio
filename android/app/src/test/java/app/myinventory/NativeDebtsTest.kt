package app.myinventory

import app.myinventory.debts.DebtRow
import app.myinventory.debts.DebtsModel
import app.myinventory.debts.ExpenseRow
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NativeDebtsTest {
    @Test fun parsesMergedDebtsPage() {
        val page = DebtsModel.parsePage(JSONObject(
            """
            {
              "summary":{
                "installments_label":"۲٬۳۵۷٬۰۰۰",
                "installments_overdue_label":"۱۰۰٬۰۰۰",
                "month_installments_label":"۲٬۳۵۷٬۰۰۰",
                "expenses_label":"۷٬۱۳۰٬۰۰۰",
                "total_label":"۲۸٬۲۸۴٬۰۰۰"
              },
              "unpaid_this_month_label":"۷٬۱۳۰٬۰۰۰",
              "all_expenses_paid":false,
              "next":{
                "date":"2026-10-05","date_label":"۱۴ مهر","days":3,"chip":"۳ روز",
                "title":"وام نمونه","amount_label":"۲٬۳۵۷٬۰۰۰","overdue_count":0
              },
              "active_count":1,
              "debts":[{
                "id":4,"title":"وام نمونه","active":true,"months_left":12,"months_label":"۱۲",
                "monthly":"2357000","monthly_label":"۲٬۳۵۷٬۰۰۰","remaining_label":"۲۸٬۲۸۴٬۰۰۰",
                "due":[1405,8,5],"next_label":"۱۴ مهر ۱۴۰۵","next_short":"۱۴ مهر","days":3,
                "end_label":"مرداد ۱۴۰۶","overdue":false,"missed":0,"reminder_days_before":1
              }],
              "expenses":[{
                "id":2,"title":"اجاره","amount":"7130000","amount_label":"۷٬۱۳۰٬۰۰۰",
                "due_day":1,"day_label":"اول هر ماه","next_label":"۱ آذر","paid_this_month":false,"overdue":false
              }],
              "empty":false,"empty_debts":false,"empty_expenses":false,
              "reminder_options":[["-1","خاموش"],["1","۱ روز قبل"]]
            }
            """.trimIndent(),
        ))!!
        assertEquals("۲٬۳۵۷٬۰۰۰", page.summary.installmentsLabel)
        assertEquals("۱۰۰٬۰۰۰", page.summary.installmentsOverdueLabel)
        assertEquals(1, page.debts.size)
        assertEquals(4, page.debts[0].id)
        assertEquals(listOf(1405, 8, 5), page.debts[0].due)
        assertEquals(1, page.expenses.size)
        assertEquals("اجاره", page.expenses[0].title)
        assertEquals("وام نمونه", page.next?.title)
        assertEquals(2, page.reminderOptions.size)
        assertFalse(page.empty)
        assertNull(DebtsModel.parsePage(JSONObject("""{"summary":{}}""")))
    }

    @Test fun debtsPathsAndReminderDefaults() {
        assertTrue(DebtsModel.isDebtsPath("/profile?tab=debts"))
        assertTrue(DebtsModel.isDebtsPath("/profile?tab=debts&edit=4"))
        assertTrue(DebtsModel.isDebtsPath("/profile#debts"))
        assertTrue(DebtsModel.isDebtsPath("/profile?x=1#debts"))
        assertFalse(DebtsModel.isDebtsPath("/profile?tab=assets"))
        assertFalse(DebtsModel.isDebtsPath("/dashboard?tab=daily"))
        assertEquals(6, DebtsModel.REMINDER_OPTIONS.size)
        assertEquals("-1", DebtsModel.REMINDER_OPTIONS[0].value)
        assertEquals("خاموش", DebtsModel.REMINDER_OPTIONS[0].label)
        assertEquals("7", DebtsModel.REMINDER_OPTIONS.last().value)
        val page = DebtsModel.parsePage(JSONObject(
            """{"summary":{"installments_label":"۰","month_installments_label":"۰","expenses_label":"۰","total_label":"۰"},"debts":[],"expenses":[]}""",
        ))!!
        assertEquals(6, page.reminderOptions.size)
    }

    @Test fun writeResultAndBodies() {
        val bad = DebtsModel.writeResult(422, JSONObject("""{"ok":false,"error":"بد","fields":{"monthly_toman":"نامعتبر"}}"""))
        assertFalse(bad.ok)
        assertEquals("نامعتبر", bad.fields["monthly_toman"])
        val good = DebtsModel.writeResult(200, JSONObject("""{"ok":true,"title":"قسط اضافه شد","id":9}"""))
        assertTrue(good.ok)
        assertEquals(9, good.id)
        val debt = DebtsModel.debtBody("وام", "100000", "12", "1405", "8", "5", "1")
        assertEquals("وام", debt.getString("title"))
        assertEquals("1", debt.getString("reminder_days_before"))
        assertFalse(DebtsModel.debtBody("وام", "1", "1", "1405", "8", "1").has("reminder_days_before"))
        val expense = DebtsModel.expenseBody("اجاره", "5000000", "1")
        assertEquals("5000000", expense.getString("amount_toman"))
    }

    @Test fun reportsPaymentConflictsAndUncertainOutcomes() {
        val conflict = "فقط آخرین پرداخت این ماه قابل برگرداندن است."
        assertEquals(conflict, DebtsModel.paymentFailureMessage(409, conflict))
        assertEquals("تغییر وضعیت پرداخت انجام نشد.", DebtsModel.paymentFailureMessage(403, null))
        val uncertain = "وضعیت پرداخت مشخص نیست. پیش از تلاش دوباره، آن را بررسی کنید."
        assertEquals(uncertain, DebtsModel.paymentFailureMessage(null, null))
        assertEquals(uncertain, DebtsModel.paymentFailureMessage(503, null))
        assertEquals(uncertain, DebtsModel.paymentFailureMessage(200, null))
    }

    @Test fun deleteConfirmLines() {
        val debt = DebtRow(
            id = 1, title = "وام نمونه", active = true, monthsLeft = 12, monthsLabel = "۱۲",
            monthly = "2357000", monthlyLabel = "۲٬۳۵۷٬۰۰۰", remainingLabel = "۲۸٬۲۸۴٬۰۰۰",
            due = listOf(1405, 8, 5), nextLabel = "۱۴ مهر", nextShort = "۱۴ مهر", days = 3,
            endLabel = "مرداد ۱۴۰۶", overdue = false, overdueLabel = null, missed = 0,
            badge = null, badgeLabel = null, reminderDaysBefore = 1,
        )
        assertEquals("وام نمونه · ۲٬۳۵۷٬۰۰۰ تومان در ماه · ۱۲ قسط مانده", DebtsModel.deleteConfirmLine(debt, "۲٬۳۵۷٬۰۰۰"))
        val settled = debt.copy(active = false)
        assertEquals("وام نمونه · تسویه شده", DebtsModel.deleteConfirmLine(settled, "۰"))
        val expense = ExpenseRow(
            id = 2, title = "اجاره", amount = "7130000", amountLabel = "۷٬۱۳۰٬۰۰۰",
            dueDay = 1, dayLabel = "اول هر ماه", nextLabel = "۱ آذر", paidThisMonth = false, overdue = false,
        )
        assertEquals("اجاره · ۷٬۱۳۰٬۰۰۰ تومان · اول هر ماه", DebtsModel.deleteConfirmLine(expense, "۷٬۱۳۰٬۰۰۰"))
    }
}
