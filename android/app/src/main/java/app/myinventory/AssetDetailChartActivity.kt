package app.myinventory

import androidx.compose.foundation.layout.heightIn
import android.content.Intent
import android.os.Bundle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import app.myinventory.assets.AssetDetailChartModel
import app.myinventory.assets.AssetDetailChartModel.AssetSeries
import app.myinventory.assets.AssetDetailChartModel.Bar
import app.myinventory.assets.AssetDetailChartModel.ChartPayload
import app.myinventory.assets.AssetDetailChartModel.Chip
import app.myinventory.ui.components.AppIcons
import app.myinventory.ui.components.SkeletonBlock
import app.myinventory.ui.theme.DaraiitoTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.max
import kotlin.math.min

/**
 * Native asset unit-price detail chart (A5).
 * Matches the web `#asset-chart-sheet`: ranges, line/candle, scrub hero %.
 */
class AssetDetailChartActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        val key = intent.getStringExtra(EXTRA_KEY).orEmpty()
        setContent {
            DaraiitoTheme {
                ChartRoot(assetKey = key, onClose = { finish() })
            }
        }
    }

    private sealed interface Load {
        data object Loading : Load
        data object Error : Load
        data class Ready(val payload: ChartPayload) : Load
    }

    @OptIn(ExperimentalLayoutApi::class)
    @Composable
    private fun ChartRoot(assetKey: String, onClose: () -> Unit) {
        var load by remember { mutableStateOf<Load>(Load.Loading) }
        var range by remember { mutableStateOf("30") }
        var mode by remember { mutableStateOf("line") }
        var hover by remember { mutableStateOf<Int?>(null) }
        var scrubbing by remember { mutableStateOf(false) }

        BackHandler(onBack = onClose)

        LaunchedEffect(Unit) {
            val resp = withContext(Dispatchers.IO) {
                runCatching { NativeSession.request("GET", "/api/assets/chart") }.getOrNull()
            }
            val payload = resp?.takeIf { it.status == 200 }?.json?.let { AssetDetailChartModel.parsePayload(it) }
            load = if (payload != null) Load.Ready(payload) else Load.Error
        }

        Column(
            Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
                .statusBarsPadding()
                .navigationBarsPadding(),
        ) {
            when (val state = load) {
                Load.Loading -> {
                    TopBar("…", onClose)
                    Column(Modifier.padding(16.dp)) {
                        SkeletonBlock(Modifier.fillMaxWidth(), height = 48.dp)
                        Spacer(Modifier.height(12.dp))
                        SkeletonBlock(Modifier.fillMaxWidth(), height = 260.dp)
                    }
                }
                Load.Error -> {
                    TopBar("نمودار", onClose)
                    Text(
                        "نمودار باز نشد. اینترنت را بررسی کنید و دوباره امتحان کنید.",
                        Modifier.padding(16.dp),
                        color = DaraiitoTheme.extended.textMuted,
                    )
                }
                is Load.Ready -> {
                    val asset = state.payload.assets[assetKey]
                    if (asset == null) {
                        TopBar("نمودار", onClose)
                        Text(
                            "تاریخچهٔ کافی برای نمودار نیست.",
                            Modifier.padding(16.dp),
                            color = DaraiitoTheme.extended.textMuted,
                        )
                    } else {
                        val bars = AssetDetailChartModel.seriesFor(asset, range, state.payload.nowMs)
                        val chip = if (scrubbing && hover != null) {
                            AssetDetailChartModel.scrubChip(bars, hover)
                        } else if (bars.size >= 2) {
                            AssetDetailChartModel.chipFrom(bars.first().c, bars.last().c)
                        } else {
                            Chip("flat", "—", null)
                        }
                        TopBar(asset.name.ifEmpty { assetKey }, onClose)
                        Column(
                            Modifier
                                .weight(1f)
                                .verticalScroll(rememberScrollState())
                                .padding(bottom = 16.dp),
                        ) {
                            Hero(asset, chip, range)
                            Toolbar(
                                range = range,
                                mode = mode,
                                onRange = { range = it; hover = null; scrubbing = false },
                                onMode = { mode = it },
                            )
                            if (bars.size < 2) {
                                Text(
                                    "تاریخچهٔ کافی برای نمودار نیست.",
                                    Modifier.padding(24.dp),
                                    color = DaraiitoTheme.extended.textMuted,
                                )
                            } else {
                                ChartPlot(
                                    bars = bars,
                                    mode = mode,
                                    chipKind = chip.kind,
                                    hover = hover,
                                    onHover = { hover = it },
                                    onScrubbing = { scrubbing = it },
                                )
                                Foot(bars, chip)
                            }
                        }
                    }
                }
            }
        }
    }

    @Composable
    private fun TopBar(title: String, onClose: () -> Unit) {
        Row(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onClose, modifier = Modifier.semantics { contentDescription = "بستن" }) {
                Icon(AppIcons.Back, contentDescription = null, tint = DaraiitoTheme.extended.textMuted)
            }
            Column(Modifier.weight(1f)) {
                Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
                Text("قیمت واحد · تومان", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
            }
        }
    }

    @Composable
    private fun Hero(asset: AssetSeries, chip: Chip, range: String) {
        val chipColor = when (chip.kind) {
            "up" -> DaraiitoTheme.extended.up
            "down" -> DaraiitoTheme.extended.down
            else -> DaraiitoTheme.extended.textMuted
        }
        Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
            Row(verticalAlignment = Alignment.Bottom) {
                Text(
                    AssetDetailChartModel.formatPrice(asset.price),
                    color = MaterialTheme.colorScheme.onSurface,
                    style = MaterialTheme.typography.headlineMedium.copy(textDirection = TextDirection.Ltr),
                )
                Text(
                    " تومان",
                    style = MaterialTheme.typography.bodyMedium,
                    color = DaraiitoTheme.extended.textMuted,
                    modifier = Modifier.padding(bottom = 4.dp),
                )
            }
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(chip.label, style = MaterialTheme.typography.titleSmall, color = chipColor)
                Text(
                    AssetDetailChartModel.RANGE_LABEL[range] ?: "",
                    style = MaterialTheme.typography.bodySmall,
                    color = DaraiitoTheme.extended.textMuted,
                )
            }
        }
    }

    @OptIn(ExperimentalLayoutApi::class)
    @Composable
    private fun Toolbar(
        range: String,
        mode: String,
        onRange: (String) -> Unit,
        onMode: (String) -> Unit,
    ) {
        Column(Modifier.padding(horizontal = 16.dp, vertical = 4.dp)) {
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
                modifier = Modifier
                    .fillMaxWidth()
                    .semantics { contentDescription = "بازهٔ زمانی" },
            ) {
                listOf(
                    "7" to "هفته",
                    "30" to "ماه",
                    "90" to "۳ ماه",
                    "365" to "سال",
                    "all" to "همه",
                ).forEach { (key, label) ->
                    ChipButton(label, selected = range == key) { onRange(key) }
                }
            }
            Spacer(Modifier.height(8.dp))
            Row(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                modifier = Modifier.semantics { contentDescription = "نوع نمودار" },
            ) {
                ChipButton("خط", selected = mode == "line") { onMode("line") }
                ChipButton("شمع", selected = mode == "candle") { onMode("candle") }
            }
        }
    }

    @Composable
    private fun ChipButton(label: String, selected: Boolean, onClick: () -> Unit) {
        val shape = RoundedCornerShape(999.dp)
        val bg = if (selected) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surface
        val fg = if (selected) MaterialTheme.colorScheme.onSecondaryContainer else DaraiitoTheme.extended.textMuted
        val border = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant
        Text(
            label,
            modifier = Modifier
                .heightIn(min = 48.dp)
                .clip(shape)
                .background(bg)
                .border(if (selected) 2.dp else 1.dp, border, shape)
                .clickable(onClick = onClick)
                .padding(horizontal = 12.dp, vertical = 8.dp),
            color = fg,
            style = MaterialTheme.typography.labelLarge,
        )
    }

    @Composable
    private fun ChartPlot(
        bars: List<Bar>,
        mode: String,
        chipKind: String,
        hover: Int?,
        onHover: (Int?) -> Unit,
        onScrubbing: (Boolean) -> Unit,
    ) {
        val dark = isSystemInDarkTheme()
        val up = DaraiitoTheme.extended.up
        val down = DaraiitoTheme.extended.down
        val flat = DaraiitoTheme.extended.textMuted
        val stroke = when (chipKind) {
            "up" -> up
            "down" -> down
            else -> flat
        }
        val grid = MaterialTheme.colorScheme.outlineVariant
        val plotBg = if (dark) Color(0x0FFFFFFF) else Color(0x080F1219)
        val measurer = rememberTextMeasurer()
        val labelStyle = MaterialTheme.typography.labelSmall.copy(color = flat)

        Box(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 4.dp)
                .height(280.dp)
                .clip(RoundedCornerShape(16.dp))
                .background(plotBg),
        ) {
            Canvas(
                Modifier
                    .fillMaxSize()
                    .pointerInput(bars, mode) {
                        detectTapGestures { offset ->
                            onHover(indexAt(offset.x, size.width.toFloat(), bars.size))
                            onScrubbing(false)
                        }
                    }
                    .pointerInput(bars, mode) {
                        detectDragGestures(
                            onDragStart = { offset ->
                                onScrubbing(true)
                                onHover(indexAt(offset.x, size.width.toFloat(), bars.size))
                            },
                            onDragEnd = { onScrubbing(false) },
                            onDragCancel = { onScrubbing(false) },
                            onDrag = { change, _ ->
                                change.consume()
                                onHover(indexAt(change.position.x, size.width.toFloat(), bars.size))
                            },
                        )
                    }
                    .semantics { contentDescription = "نمودار قیمت واحد" },
            ) {
                val padL = 12.dp.toPx()
                val padR = 12.dp.toPx()
                val padT = 16.dp.toPx()
                val padB = 28.dp.toPx()
                val plotW = size.width - padL - padR
                val plotH = size.height - padT - padB
                var mn = bars.minOf { it.l }
                var mx = bars.maxOf { it.h }
                if (mn == mx) {
                    mn *= 0.99
                    mx *= 1.01
                }
                val span = (mx - mn).takeIf { it != 0.0 } ?: 1.0
                mn -= span * 0.06
                mx += span * 0.06
                val n = bars.size
                fun xAt(i: Int): Float =
                    padL + if (n <= 1) plotW / 2f else (i.toFloat() / (n - 1)) * plotW
                fun yAt(v: Double): Float =
                    padT + ((1.0 - (v - mn) / (mx - mn)) * plotH).toFloat()

                for (g in 0..3) {
                    val y = padT + (g / 3f) * plotH
                    drawLine(grid, Offset(padL, y), Offset(padL + plotW, y), strokeWidth = 1f)
                }

                if (mode != "candle") {
                    val fill = Path().apply {
                        bars.forEachIndexed { i, b ->
                            val x = xAt(i)
                            val y = yAt(b.c)
                            if (i == 0) moveTo(x, y) else lineTo(x, y)
                        }
                        lineTo(xAt(n - 1), padT + plotH)
                        lineTo(xAt(0), padT + plotH)
                        close()
                    }
                    val fillColor = when (chipKind) {
                        "up" -> if (dark) Color(0x1F3EE0B8) else Color(0x1A0D9F7A)
                        "down" -> if (dark) Color(0x1AFF8A80) else Color(0x14B42318)
                        else -> if (dark) Color(0x1A9AA3B2) else Color(0x145B6475)
                    }
                    drawPath(fill, fillColor)
                    val line = Path().apply {
                        bars.forEachIndexed { i, b ->
                            val x = xAt(i)
                            val y = yAt(b.c)
                            if (i == 0) moveTo(x, y) else lineTo(x, y)
                        }
                    }
                    drawPath(
                        line,
                        stroke,
                        style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round),
                    )
                    val last = bars.last()
                    drawCircle(stroke, radius = 3.2.dp.toPx(), center = Offset(xAt(n - 1), yAt(last.c)))
                } else {
                    val bw = max(3f, (plotW / n) * 0.55f)
                    bars.forEachIndexed { i, b ->
                        val x = xAt(i)
                        val col = if (b.c >= b.o) up else down
                        drawLine(col, Offset(x, yAt(b.h)), Offset(x, yAt(b.l)), strokeWidth = 1.25.dp.toPx())
                        val y1 = yAt(max(b.o, b.c))
                        val y2 = yAt(min(b.o, b.c))
                        drawRect(col, Offset(x - bw / 2f, y1), Size(bw, max(1f, y2 - y1)))
                    }
                }

                listOf(0, (n - 1) / 2, n - 1).distinct().forEach { i ->
                    if (i !in bars.indices) return@forEach
                    val label = bars[i].label
                    val layout = measurer.measure(label, labelStyle)
                    drawText(
                        layout,
                        topLeft = Offset(xAt(i) - layout.size.width / 2f, size.height - layout.size.height - 4.dp.toPx()),
                    )
                }

                if (hover != null && hover in bars.indices) {
                    val i = hover
                    val b = bars[i]
                    val x = xAt(i)
                    val y = yAt(if (mode == "line") b.c else (b.h + b.l) / 2.0)
                    drawLine(flat, Offset(x, padT), Offset(x, padT + plotH), strokeWidth = 1f)
                    drawLine(flat, Offset(padL, y), Offset(padL + plotW, y), strokeWidth = 1f)
                }
            }

            if (hover != null && hover in bars.indices) {
                val b = bars[hover]
                val text = if (mode == "line") {
                    "${b.label}\n${AssetDetailChartModel.formatPrice(b.c)} تومان"
                } else {
                    "${b.label}\nO ${AssetDetailChartModel.formatPrice(b.o)} · H ${AssetDetailChartModel.formatPrice(b.h)}\nL ${AssetDetailChartModel.formatPrice(b.l)} · C ${AssetDetailChartModel.formatPrice(b.c)}"
                }
                Text(
                    text,
                    modifier = Modifier
                        .align(Alignment.TopStart)
                        .padding(12.dp)
                        .clip(RoundedCornerShape(10.dp))
                        .background(MaterialTheme.colorScheme.surface.copy(alpha = 0.92f))
                        .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(10.dp))
                        .padding(horizontal = 10.dp, vertical = 8.dp),
                    style = MaterialTheme.typography.bodySmall.copy(textDirection = TextDirection.Ltr),
                    color = MaterialTheme.colorScheme.onSurface,
                )
            }
        }
    }

    @Composable
    private fun Foot(bars: List<Bar>, chip: Chip) {
        val closes = bars.map { it.c }
        val chipColor = when (chip.kind) {
            "up" -> DaraiitoTheme.extended.up
            "down" -> DaraiitoTheme.extended.down
            else -> DaraiitoTheme.extended.textMuted
        }
        Row(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            FootStat("بیشترین", AssetDetailChartModel.formatPrice(closes.maxOrNull() ?: 0.0))
            FootStat("کمترین", AssetDetailChartModel.formatPrice(closes.minOrNull() ?: 0.0))
            Column(horizontalAlignment = Alignment.Start) {
                Text("تغییر", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                Text(chip.label, style = MaterialTheme.typography.titleSmall, color = chipColor)
            }
        }
    }

    @Composable
    private fun FootStat(label: String, value: String) {
        Column {
            Text(label, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
            Text(value, style = MaterialTheme.typography.titleSmall.copy(textDirection = TextDirection.Ltr))
        }
    }

    companion object {
        const val EXTRA_KEY = "asset_key"

        fun intent(from: android.content.Context, key: String): Intent =
            Intent(from, AssetDetailChartActivity::class.java).putExtra(EXTRA_KEY, key)

        private fun indexAt(x: Float, width: Float, n: Int): Int {
            if (n <= 1) return 0
            val pad = width * 0.04f
            val plotW = (width - 2 * pad).coerceAtLeast(1f)
            val t = ((x - pad) / plotW).coerceIn(0f, 1f)
            return (t * (n - 1)).toInt().coerceIn(0, n - 1)
        }
    }
}
