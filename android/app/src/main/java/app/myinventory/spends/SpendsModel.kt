package app.myinventory.spends

import org.json.JSONArray
import org.json.JSONObject

data class SpendChild(val id: Int, val name: String, val slug: String)

data class SpendParent(
    val id: Int,
    val name: String,
    val slug: String,
    val icon: String,
    val color: String,
    val children: List<SpendChild>,
)

data class SpendRow(
    val id: Int,
    val jalali: List<Int>,
    val dayLabel: String,
    val categoryId: Int,
    val parentId: Int?,
    val parentName: String,
    val name: String,
    val icon: String,
    val color: String,
    val amount: String,
    val amountLabel: String,
    val note: String,
    val fromSms: Boolean,
)

data class SpendGroup(val date: String, val label: String, val totalLabel: String, val rows: List<SpendRow>)

data class SpendBar(
    val name: String,
    val color: String,
    val share: Int,
    val shareLabel: String,
    val amountLabel: String,
)

data class BudgetOption(val scope: String, val label: String, val archived: Boolean)

data class BudgetLimit(
    val scope: String,
    val label: String,
    val limitLabel: String,
    val spentLabel: String,
    val balanceLabel: String,
    val over: Boolean,
)

data class SpendBudget(val options: List<BudgetOption>, val rows: List<BudgetLimit>)

data class ReviewAmounts(val current: String, val previous: String, val delta: String)

data class ReviewCategory(
    val id: Int, val label: String, val amounts: ReviewAmounts, val budgetStatus: String, val hasSpends: Boolean,
)

data class SpendReview(
    val previousTitle: String, val days: String?, val total: ReviewAmounts,
    val within: String, val over: String, val unbudgeted: String, val categories: List<ReviewCategory>,
)

data class SpendMonth(
    val year: Int,
    val month: Int,
    val monthTitle: String,
    val monthName: String,
    val isCurrentMonth: Boolean,
    val isFutureMonth: Boolean,
    val prevYear: Int,
    val prevMonth: Int,
    val nextYear: Int,
    val nextMonth: Int,
    val budget: SpendBudget?,
    val review: SpendReview?,
    val categoryLabel: String?,
    val todayLabel: String,
    val monthLabel: String,
    val top: List<SpendBar>,
    val restCount: Int,
    val rest: List<SpendBar>,
    val groups: List<SpendGroup>,
    val countLabel: String,
    val totalCount: Int,
    val page: Int,
    val hasMore: Boolean,
    val moreLabel: String,
    val hasAny: Boolean,
    val today: List<Int>,
    val yesterday: List<Int>,
)

data class SpendWriteResult(
    val ok: Boolean,
    val title: String,
    val error: String,
    val fields: Map<String, String>,
    val year: Int?,
    val month: Int?,
)

/** Pure parsing for the native خرج‌ها tab (unit tested). */
object SpendsModel {
    fun monthQuery(year: Int, month: Int, page: Int = 1, category: Int? = null): String {
        val base = "/api/spends?month=$year-${month.toString().padStart(2, '0')}"
        return base + (if (page > 1) "&page=$page" else "") + (category?.let { "&category=$it" } ?: "")
    }

    fun parseMonth(json: JSONObject): SpendMonth? {
        val year = json.optInt("year", 0)
        val month = json.optInt("month", 0)
        if (year < 1000 || month !in 1..12) return null
        val prev = json.optJSONObject("prev") ?: return null
        val next = json.optJSONObject("next") ?: return null
        return SpendMonth(
            year = year,
            month = month,
            monthTitle = json.optString("month_title"),
            monthName = json.optString("month_name"),
            isCurrentMonth = json.optBoolean("is_current_month"),
            isFutureMonth = json.optBoolean("is_future_month"),
            prevYear = prev.optInt("year"),
            prevMonth = prev.optInt("month"),
            nextYear = next.optInt("year"),
            nextMonth = next.optInt("month"),
            budget = json.optJSONObject("budget")?.let(::parseBudget),
            review = json.optJSONObject("review")?.let(::parseReview),
            categoryLabel = json.optString("category_label").takeUnless { json.isNull("category_label") || it.isEmpty() },
            todayLabel = json.optString("today_label"),
            monthLabel = json.optString("month_label"),
            top = parseBars(json.optJSONArray("top")),
            restCount = json.optInt("rest_count"),
            rest = parseBars(json.optJSONArray("rest")),
            groups = parseGroups(json.optJSONArray("groups")),
            countLabel = json.optString("count_label"),
            totalCount = json.optInt("total_count"),
            page = json.optInt("page", 1),
            hasMore = json.optBoolean("has_more"),
            moreLabel = json.optString("more_label"),
            hasAny = json.optBoolean("has_any"),
            today = intList(json.optJSONArray("today")),
            yesterday = intList(json.optJSONArray("yesterday")),
        )
    }

    /** Delete confirm copy: category · amount تومان · date (danger only in the sheet). */
    fun deleteConfirmLine(row: SpendRow, amountShown: String): String =
        "${row.name} · $amountShown تومان · ${row.dayLabel}"

    fun parseCategories(json: JSONObject): List<SpendParent>? {
        val arr = json.optJSONArray("categories") ?: return null
        val out = mutableListOf<SpendParent>()
        for (i in 0 until arr.length()) {
            val p = arr.optJSONObject(i) ?: continue
            val id = p.optInt("id", 0)
            if (id <= 0) continue
            val kids = mutableListOf<SpendChild>()
            val children = p.optJSONArray("children") ?: JSONArray()
            for (j in 0 until children.length()) {
                val c = children.optJSONObject(j) ?: continue
                val cid = c.optInt("id", 0)
                if (cid > 0) kids += SpendChild(cid, c.optString("name"), c.optString("slug"))
            }
            out += SpendParent(
                id = id,
                name = p.optString("name"),
                slug = p.optString("slug"),
                icon = p.optString("icon"),
                color = p.optString("color"),
                children = kids,
            )
        }
        return out
    }

    fun writeResult(status: Int, json: JSONObject): SpendWriteResult {
        val fields = mutableMapOf<String, String>()
        json.optJSONObject("fields")?.let { e -> e.keys().forEach { k -> fields[k] = e.optString(k) } }
        val ok = status == 200 && json.optBoolean("ok")
        return SpendWriteResult(
            ok = ok,
            title = json.optString("title"),
            error = json.optString("error"),
            fields = fields,
            year = json.optInt("year").takeIf { it > 0 },
            month = json.optInt("month").takeIf { it in 1..12 },
        )
    }

    /** Which date chip matches the form's Jalali Y/M/D. */
    fun dateChip(year: Int, month: Int, day: Int, today: List<Int>, yesterday: List<Int>): String {
        val parts = listOf(year, month, day)
        return when (parts) {
            today -> "today"
            yesterday -> "yesterday"
            else -> "other"
        }
    }

    fun parseColor(hex: String): Long {
        val t = hex.trim().removePrefix("#")
        return when (t.length) {
            6 -> ("FF$t").toLongOrNull(16) ?: 0xFF888888
            8 -> t.toLongOrNull(16) ?: 0xFF888888
            else -> 0xFF888888
        }
    }

    fun isDailyPath(path: String?): Boolean {
        val p = path?.trim() ?: return false
        if (p.startsWith("/spends")) return true
        if (!p.startsWith("/dashboard")) return false
        return p.contains("tab=daily") || p.contains("add=1")
    }

    fun wantsAddForm(path: String?): Boolean =
        path?.contains("add=1") == true

    private fun parseReview(json: JSONObject): SpendReview? {
        fun amounts(obj: JSONObject) = ReviewAmounts(obj.optString("current"), obj.optString("previous"), obj.optString("delta"))

        val total = json.optJSONObject("total") ?: return null
        val rows = json.optJSONArray("categories") ?: JSONArray()
        return SpendReview(
            previousTitle = json.optString("previous_title"),
            days = json.optString("days").takeUnless { json.isNull("days") || it.isEmpty() },
            total = amounts(total),
            within = json.optString("within"),
            over = json.optString("over"),
            unbudgeted = json.optString("unbudgeted"),
            categories = (0 until rows.length()).mapNotNull { i ->
                rows.optJSONObject(i)?.let {
                    ReviewCategory(it.optInt("id"), it.optString("label"), amounts(it),
                        it.optString("budget_status"), it.optBoolean("has_spends"))
                }
            },
        )
    }

    private fun parseBudget(json: JSONObject): SpendBudget {
        val options = json.optJSONArray("options") ?: JSONArray()
        val rows = json.optJSONArray("rows") ?: JSONArray()
        return SpendBudget(
            options = (0 until options.length()).mapNotNull { i ->
                options.optJSONObject(i)?.let { option ->
                    BudgetOption(option.optString("scope"), option.optString("label"), option.optBoolean("archived"))
                }
            },
            rows = (0 until rows.length()).mapNotNull { i ->
                rows.optJSONObject(i)?.let { row ->
                    BudgetLimit(
                        row.optString("scope"), row.optString("label"), row.optString("limit_label"),
                        row.optString("spent_label"), row.optString("balance_label"), row.optBoolean("over"),
                    )
                }
            },
        )
    }

    private fun parseBars(arr: JSONArray?): List<SpendBar> {
        if (arr == null) return emptyList()
        val out = mutableListOf<SpendBar>()
        for (i in 0 until arr.length()) {
            val b = arr.optJSONObject(i) ?: continue
            val name = b.optString("name")
            if (name.isEmpty()) continue
            out += SpendBar(
                name = name,
                color = b.optString("color"),
                share = b.optInt("share"),
                shareLabel = b.optString("share_label"),
                amountLabel = b.optString("amount_label"),
            )
        }
        return out
    }

    private fun parseGroups(arr: JSONArray?): List<SpendGroup> {
        if (arr == null) return emptyList()
        val out = mutableListOf<SpendGroup>()
        for (i in 0 until arr.length()) {
            val g = arr.optJSONObject(i) ?: continue
            val rows = mutableListOf<SpendRow>()
            val rawRows = g.optJSONArray("rows") ?: JSONArray()
            for (j in 0 until rawRows.length()) {
                val r = rawRows.optJSONObject(j) ?: continue
                val id = r.optInt("id", 0)
                if (id <= 0) continue
                rows += SpendRow(
                    id = id,
                    jalali = intList(r.optJSONArray("jalali")),
                    dayLabel = r.optString("day_label"),
                    categoryId = r.optInt("category_id"),
                    parentId = r.optInt("parent_id").takeIf { it > 0 },
                    parentName = r.optString("parent_name"),
                    name = r.optString("name"),
                    icon = r.optString("icon"),
                    color = r.optString("color"),
                    amount = r.optString("amount"),
                    amountLabel = r.optString("amount_label"),
                    note = r.optString("note"),
                    fromSms = r.optBoolean("from_sms"),
                )
            }
            out += SpendGroup(g.optString("date"), g.optString("label"), g.optString("total_label"), rows)
        }
        return out
    }

    private fun intList(arr: JSONArray?): List<Int> {
        if (arr == null) return emptyList()
        return (0 until arr.length()).map { arr.optInt(it) }
    }
}
