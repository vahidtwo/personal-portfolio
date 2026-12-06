package app.myinventory.assets

import org.json.JSONArray
import org.json.JSONObject

data class AssetRow(
    val key: String,
    val field: String,
    val name: String,
    val symbol: String,
    val unit: String,
    val held: Boolean,
    val quantity: String,
    val quantityLabel: String,
    val unitPrice: String?,
    val hasPrice: Boolean,
    val value: String,
    val valueLabel: String?,
    val manual: Boolean,
    val buyTotalToman: String?,
    val buyTotalTomanLabel: String?,
    val gainToman: String?,
    val gainTomanLabel: String?,
    val gainSign: String?,
)

data class AssetGroup(
    val key: String,
    val title: String,
    val count: Int,
    val subtotal: String,
    val subtotalLabel: String?,
    val rows: List<AssetRow>,
)

data class CustomAsset(
    val id: Int,
    val key: String,
    val name: String,
    val groupKey: String,
    val groupFa: String,
    val value: String,
    val valueLabel: String?,
    val meta: String,
    val stale: Boolean,
    val buyTotalToman: String?,
    val gainTomanLabel: String?,
    val gainSign: String?,
)

data class CustomGroup(val key: String, val label: String)

data class CarAsset(
    val state: String,
    val value: String?,
    val valueLabel: String?,
    val countLabel: String?,
    val ago: String?,
    val meta: String?,
    val stale: Boolean,
    val source: String?,
    val buyTotalToman: String?,
    val gainToman: String?,
    val gainSign: String?,
)

data class AssetsPage(
    val total: String,
    val totalLabel: String?,
    val groups: List<AssetGroup>,
    val custom: List<CustomAsset>,
    val customTotal: String,
    val customTotalLabel: String?,
    val customGroups: List<CustomGroup>,
    val car: CarAsset,
    val missing: List<String>,
    val empty: Boolean,
)

data class AssetWriteResult(
    val ok: Boolean,
    val title: String,
    val error: String,
    val fields: Map<String, String>,
)

data class QuickAdd(val field: String, val title: String, val unitHint: String)

/** Pure parsing for the native دارایی‌ها tab (unit tested). */
object AssetsModel {
    /** Same five quick-adds as live `/assets` welcome (data-v2-quick). */
    val QUICK_ADDS = listOf(
        QuickAdd("gold_grams", "طلا ۱۸ عیار", "به گرم"),
        QuickAdd("coin_emami", "سکه امامی", "به عدد"),
        QuickAdd("usd", "دلار آمریکا", "به دلار"),
        QuickAdd("eur", "یورو", "به یورو"),
        QuickAdd("cash_toman", "نقد", "به تومان"),
    )

    fun rowForField(page: AssetsPage, field: String): AssetRow? =
        page.groups.asSequence().flatMap { it.rows.asSequence() }.firstOrNull { it.field == field }
            ?: QUICK_ADDS.firstOrNull { it.field == field }?.let { q ->
                AssetRow(
                    key = q.field, field = q.field, name = q.title, symbol = "", unit = q.unitHint.removePrefix("به ").trim(),
                    held = false, quantity = "0", quantityLabel = "۰", unitPrice = null, hasPrice = false,
                    value = "0", valueLabel = null, manual = q.field == "cash_toman",
                    buyTotalToman = null, buyTotalTomanLabel = null, gainToman = null, gainTomanLabel = null, gainSign = null,
                )
            }

    fun isAssetsPath(path: String?): Boolean {
        val p = path?.trim() ?: return false
        if (p == "/assets" || p.startsWith("/assets?")) return true
        return p.startsWith("/profile") && p.contains("tab=assets")
    }

    fun parsePage(json: JSONObject): AssetsPage? {
        val groupsArr = json.optJSONArray("groups") ?: return null
        val groups = mutableListOf<AssetGroup>()
        for (i in 0 until groupsArr.length()) {
            val g = groupsArr.optJSONObject(i) ?: continue
            val rows = mutableListOf<AssetRow>()
            val rawRows = g.optJSONArray("rows") ?: JSONArray()
            for (j in 0 until rawRows.length()) {
                val r = rawRows.optJSONObject(j) ?: continue
                val field = r.optString("field")
                if (field.isEmpty()) continue
                rows += AssetRow(
                    key = r.optString("key"),
                    field = field,
                    name = r.optString("name"),
                    symbol = r.optString("symbol"),
                    unit = r.optString("unit"),
                    held = r.optBoolean("held"),
                    quantity = r.optString("quantity"),
                    quantityLabel = r.optString("quantity_label"),
                    unitPrice = r.optString("unit_price").takeIf { it.isNotEmpty() && r.has("unit_price") && !r.isNull("unit_price") },
                    hasPrice = r.optBoolean("has_price"),
                    value = r.optString("value"),
                    valueLabel = r.optString("value_label").takeIf { it.isNotEmpty() && !r.isNull("value_label") },
                    manual = r.optBoolean("manual"),
                    buyTotalToman = optionalString(r, "buy_total_toman"),
                    buyTotalTomanLabel = optionalString(r, "buy_total_toman_label"),
                    gainToman = optionalString(r, "gain_toman"),
                    gainTomanLabel = optionalString(r, "gain_toman_label"),
                    gainSign = optionalString(r, "gain_sign"),
                )
            }
            groups += AssetGroup(
                key = g.optString("key"),
                title = g.optString("title"),
                count = g.optInt("count"),
                subtotal = g.optString("subtotal"),
                subtotalLabel = optionalString(g, "subtotal_label"),
                rows = rows,
            )
        }
        val custom = mutableListOf<CustomAsset>()
        val customArr = json.optJSONArray("custom") ?: JSONArray()
        for (i in 0 until customArr.length()) {
            val c = customArr.optJSONObject(i) ?: continue
            val id = c.optInt("id", 0)
            if (id <= 0) continue
            custom += CustomAsset(
                id = id,
                key = c.optString("key"),
                name = c.optString("name"),
                groupKey = c.optString("group_key"),
                groupFa = c.optString("group_fa"),
                value = c.optString("value"),
                valueLabel = optionalString(c, "value_label"),
                meta = c.optString("meta"),
                stale = c.optBoolean("stale"),
                buyTotalToman = optionalString(c, "buy_total_toman"),
                gainTomanLabel = optionalString(c, "gain_toman_label"),
                gainSign = optionalString(c, "gain_sign"),
            )
        }
        val customGroups = mutableListOf<CustomGroup>()
        val cg = json.optJSONArray("custom_groups") ?: JSONArray()
        for (i in 0 until cg.length()) {
            val g = cg.optJSONObject(i) ?: continue
            val key = g.optString("key")
            if (key.isNotEmpty()) customGroups += CustomGroup(key, g.optString("label"))
        }
        val carObj = json.optJSONObject("car") ?: JSONObject()
        val missing = mutableListOf<String>()
        val miss = json.optJSONArray("missing") ?: JSONArray()
        for (i in 0 until miss.length()) missing += miss.optString(i)
        return AssetsPage(
            total = json.optString("total"),
            totalLabel = optionalString(json, "total_label"),
            groups = groups,
            custom = custom,
            customTotal = json.optString("custom_total"),
            customTotalLabel = optionalString(json, "custom_total_label"),
            customGroups = customGroups,
            car = CarAsset(
                state = carObj.optString("state"),
                value = optionalString(carObj, "value"),
                valueLabel = optionalString(carObj, "value_label"),
                countLabel = optionalString(carObj, "count_label"),
                ago = optionalString(carObj, "ago"),
                meta = optionalString(carObj, "meta"),
                stale = carObj.optBoolean("stale"),
                source = optionalString(carObj, "source"),
                buyTotalToman = optionalString(carObj, "buy_total_toman"),
                gainToman = optionalString(carObj, "gain_toman"),
                gainSign = optionalString(carObj, "gain_sign"),
            ),
            missing = missing,
            empty = json.optBoolean("empty"),
        )
    }

    fun writeResult(status: Int, json: JSONObject): AssetWriteResult {
        val fields = mutableMapOf<String, String>()
        json.optJSONObject("fields")?.let { e -> e.keys().forEach { k -> fields[k] = e.optString(k) } }
        return AssetWriteResult(
            ok = status in 200..299 && json.optBoolean("ok"),
            title = json.optString("title"),
            error = json.optString("error"),
            fields = fields,
        )
    }

    fun saveBody(quantities: Map<String, String>, buy: Map<String, String>): JSONObject {
        val q = JSONObject()
        quantities.forEach { (k, v) -> q.put(k, v) }
        val b = JSONObject()
        buy.forEach { (k, v) -> b.put(k, v) }
        return JSONObject().put("quantities", q).put("buy", b)
    }

    fun customBody(name: String, groupKey: String, valueToman: String, buyPrice: String): JSONObject =
        JSONObject()
            .put("name", name)
            .put("group_key", groupKey)
            .put("value_toman", valueToman)
            .put("buy_price", buyPrice)

    fun deleteConfirmLine(asset: CustomAsset, valueShown: String): String =
        "${asset.name} · $valueShown تومان · ${asset.groupFa}"

    fun heldRows(page: AssetsPage): List<AssetRow> =
        page.groups.flatMap { g -> g.rows.filter { it.held } }

    fun carShown(car: CarAsset): Boolean =
        car.state == "manual" || car.state == "connected" || !car.value.isNullOrEmpty()

    private fun optionalString(obj: JSONObject, key: String): String? {
        if (!obj.has(key) || obj.isNull(key)) return null
        val v = obj.optString(key)
        return v.takeIf { it.isNotEmpty() }
    }
}
