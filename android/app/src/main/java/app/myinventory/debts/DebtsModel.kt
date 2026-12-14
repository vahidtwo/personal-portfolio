package app.myinventory.debts

import org.json.JSONArray
import org.json.JSONObject

data class DebtsSummary(
    val installmentsLabel: String,
    val installmentsOverdueLabel: String?,
    val monthInstallmentsLabel: String,
    val expensesLabel: String,
    val totalLabel: String,
)

data class NextStrip(
    val date: String,
    val dateLabel: String,
    val days: Int,
    val chip: String,
    val title: String,
    val amountLabel: String,
    val overdueCount: Int?,
    val overdueLabel: String?,
)

data class DebtRow(
    val id: Int,
    val title: String,
    val active: Boolean,
    val monthsLeft: Int,
    val monthsLabel: String,
    val monthly: String,
    val monthlyLabel: String,
    val remainingLabel: String,
    val due: List<Int>,
    val nextLabel: String,
    val nextShort: String,
    val days: Int,
    val endLabel: String,
    val overdue: Boolean,
    val overdueLabel: String?,
    val missed: Int,
    val badge: String?,
    val badgeLabel: String?,
    val reminderDaysBefore: Int,
)

data class ExpenseRow(
    val id: Int,
    val title: String,
    val amount: String,
    val amountLabel: String,
    val dueDay: Int,
    val dayLabel: String,
    val nextLabel: String,
    val paidThisMonth: Boolean,
    val overdue: Boolean,
)

data class ReminderOption(val value: String, val label: String)

data class DebtsPage(
    val summary: DebtsSummary,
    val unpaidThisMonthLabel: String?,
    val allExpensesPaid: Boolean,
    val next: NextStrip?,
    val activeCount: Int,
    val debts: List<DebtRow>,
    val expenses: List<ExpenseRow>,
    val empty: Boolean,
    val emptyDebts: Boolean,
    val emptyExpenses: Boolean,
    val reminderOptions: List<ReminderOption>,
)

data class DebtWriteResult(
    val ok: Boolean,
    val title: String,
    val error: String,
    val fields: Map<String, String>,
    val id: Int?,
)

/** Pure parsing for the native بدهی‌ها tab (unit tested). */
object DebtsModel {
    val REMINDER_OPTIONS = listOf(
        ReminderOption("-1", "خاموش"),
        ReminderOption("0", "همان روز"),
        ReminderOption("1", "۱ روز قبل"),
        ReminderOption("2", "۲ روز قبل"),
        ReminderOption("3", "۳ روز قبل"),
        ReminderOption("7", "۱ هفته قبل"),
    )

    fun isDebtsPath(path: String?): Boolean {
        val p = path?.trim() ?: return false
        if (!p.startsWith("/profile")) return false
        if (p.contains("tab=debts")) return true
        val hash = p.indexOf('#')
        if (hash >= 0) {
            val frag = p.substring(hash + 1)
            if (frag == "debts" || frag.startsWith("debts?") || frag.contains("tab=debts")) return true
        }
        return false
    }

    fun parsePage(json: JSONObject): DebtsPage? {
        val summaryObj = json.optJSONObject("summary") ?: return null
        val debtsArr = json.optJSONArray("debts") ?: return null
        val debts = parseDebts(debtsArr)
        val expenses = parseExpenses(json.optJSONArray("expenses"))
        val summary = DebtsSummary(
            installmentsLabel = summaryObj.optString("installments_label"),
            installmentsOverdueLabel = optionalString(summaryObj, "installments_overdue_label"),
            monthInstallmentsLabel = summaryObj.optString("month_installments_label"),
            expensesLabel = summaryObj.optString("expenses_label"),
            totalLabel = summaryObj.optString("total_label"),
        )
        val reminderOptions = parseReminderOptions(json.optJSONArray("reminder_options"))
        return DebtsPage(
            summary = summary,
            unpaidThisMonthLabel = optionalString(json, "unpaid_this_month_label"),
            allExpensesPaid = json.optBoolean("all_expenses_paid"),
            next = parseNext(json.optJSONObject("next")),
            activeCount = json.optInt("active_count"),
            debts = debts,
            expenses = expenses,
            empty = json.optBoolean("empty"),
            emptyDebts = json.optBoolean("empty_debts", debts.isEmpty()),
            emptyExpenses = json.optBoolean("empty_expenses", expenses.isEmpty()),
            reminderOptions = reminderOptions,
        )
    }

    fun writeResult(status: Int, json: JSONObject): DebtWriteResult {
        val fields = mutableMapOf<String, String>()
        json.optJSONObject("fields")?.let { e -> e.keys().forEach { k -> fields[k] = e.optString(k) } }
        val ok = status in 200..299 && json.optBoolean("ok")
        return DebtWriteResult(
            ok = ok,
            title = json.optString("title"),
            error = json.optString("error"),
            fields = fields,
            id = json.optInt("id").takeIf { it > 0 },
        )
    }

    fun paymentFailureMessage(status: Int?, error: String?): String =
        when {
            status == null || status >= 500 || status in 200..299 ->
                "وضعیت پرداخت مشخص نیست. پیش از تلاش دوباره، آن را بررسی کنید."
            !error.isNullOrBlank() -> error
            else -> "تغییر وضعیت پرداخت انجام نشد."
        }

    fun debtBody(
        title: String,
        monthlyToman: String,
        monthsLeft: String,
        dueYear: String,
        dueMonth: String,
        dueDay: String,
        reminderDaysBefore: String? = null,
    ): JSONObject {
        val body = JSONObject()
            .put("title", title)
            .put("monthly_toman", monthlyToman)
            .put("months_left", monthsLeft)
            .put("due_year", dueYear)
            .put("due_month", dueMonth)
            .put("due_day", dueDay)
        if (reminderDaysBefore != null) body.put("reminder_days_before", reminderDaysBefore)
        return body
    }

    fun expenseBody(title: String, amountToman: String, dueDay: String): JSONObject =
        JSONObject()
            .put("title", title)
            .put("amount_toman", amountToman)
            .put("due_day", dueDay)

    /** Delete confirm copy: title · amount · context (danger only in the sheet). */
    fun deleteConfirmLine(row: DebtRow, monthlyShown: String): String =
        if (row.active) {
            "${row.title} · $monthlyShown تومان در ماه · ${row.monthsLabel} قسط مانده"
        } else {
            "${row.title} · تسویه شده"
        }

    fun deleteConfirmLine(row: ExpenseRow, amountShown: String): String =
        "${row.title} · $amountShown تومان · ${row.dayLabel}"

    private fun parseDebts(arr: JSONArray): List<DebtRow> {
        val out = mutableListOf<DebtRow>()
        for (i in 0 until arr.length()) {
            val d = arr.optJSONObject(i) ?: continue
            val id = d.optInt("id", 0)
            if (id <= 0) continue
            out += DebtRow(
                id = id,
                title = d.optString("title"),
                active = d.optBoolean("active"),
                monthsLeft = d.optInt("months_left"),
                monthsLabel = d.optString("months_label"),
                monthly = d.optString("monthly"),
                monthlyLabel = d.optString("monthly_label"),
                remainingLabel = d.optString("remaining_label"),
                due = intList(d.optJSONArray("due")),
                nextLabel = d.optString("next_label"),
                nextShort = d.optString("next_short"),
                days = d.optInt("days"),
                endLabel = d.optString("end_label"),
                overdue = d.optBoolean("overdue"),
                overdueLabel = optionalString(d, "overdue_label"),
                missed = d.optInt("missed"),
                badge = optionalString(d, "badge"),
                badgeLabel = optionalString(d, "badge_label"),
                reminderDaysBefore = d.optInt("reminder_days_before", 1),
            )
        }
        return out
    }

    private fun parseExpenses(arr: JSONArray?): List<ExpenseRow> {
        if (arr == null) return emptyList()
        val out = mutableListOf<ExpenseRow>()
        for (i in 0 until arr.length()) {
            val e = arr.optJSONObject(i) ?: continue
            val id = e.optInt("id", 0)
            if (id <= 0) continue
            out += ExpenseRow(
                id = id,
                title = e.optString("title"),
                amount = e.optString("amount"),
                amountLabel = e.optString("amount_label"),
                dueDay = e.optInt("due_day"),
                dayLabel = e.optString("day_label"),
                nextLabel = e.optString("next_label"),
                paidThisMonth = e.optBoolean("paid_this_month"),
                overdue = e.optBoolean("overdue"),
            )
        }
        return out
    }

    private fun parseNext(obj: JSONObject?): NextStrip? {
        if (obj == null) return null
        val title = obj.optString("title")
        if (title.isEmpty()) return null
        return NextStrip(
            date = obj.optString("date"),
            dateLabel = obj.optString("date_label"),
            days = obj.optInt("days"),
            chip = obj.optString("chip"),
            title = title,
            amountLabel = obj.optString("amount_label"),
            overdueCount = obj.optInt("overdue_count").takeIf { obj.has("overdue_count") && !obj.isNull("overdue_count") },
            overdueLabel = optionalString(obj, "overdue_label"),
        )
    }

    private fun parseReminderOptions(arr: JSONArray?): List<ReminderOption> {
        if (arr == null || arr.length() == 0) return REMINDER_OPTIONS
        val out = mutableListOf<ReminderOption>()
        for (i in 0 until arr.length()) {
            val pair = arr.optJSONArray(i) ?: continue
            if (pair.length() < 2) continue
            val value = pair.optString(0)
            val label = pair.optString(1)
            if (value.isNotEmpty() && label.isNotEmpty()) out += ReminderOption(value, label)
        }
        return out.ifEmpty { REMINDER_OPTIONS }
    }

    private fun intList(arr: JSONArray?): List<Int> {
        if (arr == null) return emptyList()
        return (0 until arr.length()).map { arr.optInt(it) }
    }

    private fun optionalString(obj: JSONObject, key: String): String? {
        if (!obj.has(key) || obj.isNull(key)) return null
        val v = obj.optString(key)
        return v.takeIf { it.isNotEmpty() }
    }
}