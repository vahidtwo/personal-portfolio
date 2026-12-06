package app.myinventory.assets

import app.myinventory.Fa
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale
import kotlin.math.abs
import kotlin.math.round

/** Pure rules for the native asset detail chart (mirror of app/static/asset-detail-chart.js). */
object AssetDetailChartModel {
    val RANGE_LABEL = mapOf(
        "7" to "این هفته",
        "30" to "این ماه",
        "90" to "۳ ماه",
        "365" to "این سال",
        "all" to "کل دوره",
    )

    data class Bar(
        val t: Long,
        val o: Double,
        val h: Double,
        val l: Double,
        val c: Double,
        val label: String,
    )

    data class AssetSeries(
        val key: String,
        val name: String,
        val price: Double,
        val daily: List<Bar>,
        val weekly: List<Bar>,
    )

    data class ChartPayload(
        val nowMs: Long,
        val assets: Map<String, AssetSeries>,
    )

    data class Chip(val kind: String, val label: String, val pct: Double?)

    fun isChartableKey(key: String, hasPrice: Boolean): Boolean =
        hasPrice && key.isNotEmpty() && key != "cash"

    fun chipFrom(first: Double, last: Double): Chip {
        if (!(first > 0) || !last.isFinite()) return Chip("flat", "—", null)
        val pct = ((last - first) / abs(first)) * 100.0
        val rounded = round(pct * 100.0) / 100.0
        if (abs(rounded) < 0.005) return Chip("flat", "۰٪", 0.0)
        val label = fmtPct(abs(rounded))
        return when {
            rounded > 0 -> Chip("up", "▲ $label", rounded)
            else -> Chip("down", "▼ $label", rounded)
        }
    }

    /**
     * Client range filter (same as web):
     * - 7/30/90 → daily bars inside the last N days
     * - 365 (سال) → weekly when ≥2 bars, else daily; cutoff ≈ last 365 days
     * - all (همه) → full weekly when ≥2 bars, else full daily
     */
    fun seriesFor(asset: AssetSeries, range: String, nowMs: Long): List<Bar> {
        val useWeekly = range == "365" || range == "all"
        val src = if (useWeekly && asset.weekly.size >= 2) asset.weekly else asset.daily
        if (src.isEmpty()) return emptyList()
        if (range == "all") return src.toList()
        val days = range.toLongOrNull() ?: return src.toList()
        if (days <= 0) return src.toList()
        val cutoff = nowMs - days * 86_400_000L
        var start = src.indexOfFirst { it.t >= cutoff }
        if (start < 0) start = maxOf(0, src.size - 2)
        start = minOf(start, maxOf(0, src.size - 2))
        return src.drop(start)
    }

    fun scrubChip(bars: List<Bar>, hoverIndex: Int?): Chip {
        if (bars.size < 2) return chipFrom(Double.NaN, Double.NaN)
        val first = bars[0].c
        val end = if (hoverIndex != null && hoverIndex in bars.indices) bars[hoverIndex].c else bars.last().c
        return chipFrom(first, end)
    }

    fun formatPrice(n: Double): String {
        if (!n.isFinite()) return "—"
        val rounded = round(n).toLong()
        val grouped = "%,d".format(Locale.US, rounded).replace(',', '٬')
        return Fa.digits(grouped)
    }

    fun parsePayload(json: JSONObject): ChartPayload? {
        if (!json.has("assets")) return null
        val assetsObj = json.optJSONObject("assets") ?: return null
        val nowMs = json.optLong("now", System.currentTimeMillis())
        val out = linkedMapOf<String, AssetSeries>()
        val keys = assetsObj.keys()
        while (keys.hasNext()) {
            val key = keys.next()
            val a = assetsObj.optJSONObject(key) ?: continue
            out[key] = AssetSeries(
                key = key,
                name = a.optString("name"),
                price = a.optDouble("price", Double.NaN),
                daily = parseBars(a.optJSONArray("daily")),
                weekly = parseBars(a.optJSONArray("weekly")),
            )
        }
        return ChartPayload(nowMs = nowMs, assets = out)
    }

    private fun parseBars(arr: JSONArray?): List<Bar> {
        if (arr == null) return emptyList()
        val out = ArrayList<Bar>(arr.length())
        for (i in 0 until arr.length()) {
            val b = arr.optJSONObject(i) ?: continue
            out.add(
                Bar(
                    t = b.optLong("t"),
                    o = b.optDouble("o"),
                    h = b.optDouble("h"),
                    l = b.optDouble("l"),
                    c = b.optDouble("c"),
                    label = b.optString("label"),
                ),
            )
        }
        return out
    }

    private fun fmtPct(a: Double): String {
        val r = round(a * 10.0) / 10.0
        val text = if (r == r.toLong().toDouble()) r.toLong().toString() else r.toString()
        return Fa.digits(text) + "٪"
    }
}
