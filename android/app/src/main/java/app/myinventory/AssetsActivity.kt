package app.myinventory

import android.content.Intent
import android.os.Bundle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import app.myinventory.assets.AssetDetailChartModel
import app.myinventory.assets.AssetRow
import app.myinventory.assets.AssetWriteResult
import app.myinventory.assets.AssetsModel
import app.myinventory.assets.AssetsPage
import app.myinventory.assets.CustomAsset
import app.myinventory.assets.CustomGroup
import app.myinventory.assets.assetIcon
import app.myinventory.ui.components.AlertBox
import app.myinventory.ui.components.AlertKind
import app.myinventory.ui.components.AmountField
import app.myinventory.ui.components.AppCard
import app.myinventory.ui.components.AppIcons
import app.myinventory.ui.components.BottomNav
import app.myinventory.ui.components.ButtonPair
import app.myinventory.ui.components.DangerButton
import app.myinventory.ui.components.LabeledField
import app.myinventory.ui.components.PrimaryButton
import app.myinventory.ui.components.SecondaryButton
import app.myinventory.ui.components.SkeletonBlock
import app.myinventory.ui.components.MobileWebHeader
import app.myinventory.ui.format.MASK
import app.myinventory.ui.format.faMoney
import app.myinventory.ui.theme.DaraiitoTheme
import app.myinventory.ui.theme.SheetScrim
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Native «دارایی‌ها» tab: list, qty edit, custom add/edit/delete (native confirms).
 * Uses GET/POST /api/assets + /api/custom-assets; tap priced rows for native chart when NATIVE_ASSET_DETAIL.
 */
class AssetsActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent { DaraiitoTheme { AssetsRoot() } }
    }

    private sealed interface Load {
        data object Loading : Load
        data object Error : Load
        data class Ready(val page: AssetsPage) : Load
    }

    private data class QtyForm(
        val field: String,
        val name: String,
        val unit: String,
        val quantity: String,
        val buy: String,
        val supportsBuy: Boolean,
    )

    private data class CustomForm(
        val id: Int? = null,
        val name: String = "",
        val groupKey: String = "",
        val value: String = "",
        val buy: String = "",
    )

    @OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
    @Composable
    private fun AssetsRoot() {
        var load by remember { mutableStateOf<Load>(Load.Loading) }
        var attempt by remember { mutableIntStateOf(0) }
        var showSkeleton by remember { mutableStateOf(false) }
        var qtyForm by remember { mutableStateOf<QtyForm?>(null) }
        var customForm by remember { mutableStateOf<CustomForm?>(null) }
        var deleteCustom by remember { mutableStateOf<CustomAsset?>(null) }
        var deleting by remember { mutableStateOf(false) }
        var flash by remember { mutableStateOf<String?>(null) }
        var openAdd by remember { mutableStateOf(intent.getBooleanExtra(EXTRA_OPEN_ADD, false)) }
        val scope = rememberCoroutineScope()
        val masked = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
            .getBoolean(HomeActivity.KEY_MASK, HomeActivity.MASK_DEFAULT)

        LaunchedEffect(attempt) {
            load = Load.Loading
            showSkeleton = false
            val job = launch { delay(1000); showSkeleton = true }
            val resp = withContext(Dispatchers.IO) {
                runCatching { NativeSession.request("GET", "/api/assets") }.getOrNull()
            }
            job.cancel()
            load = when {
                resp == null -> Load.Error
                resp.status == 401 -> { goToLogin(); Load.Error }
                resp.status != 200 -> Load.Error
                else -> {
                    val page = AssetsModel.parsePage(resp.json)
                    if (page == null) Load.Error else Load.Ready(page)
                }
            }
            if (openAdd && load is Load.Ready) {
                openAdd = false
                intent?.removeExtra(EXTRA_OPEN_ADD)
                val page = (load as Load.Ready).page
                customForm = CustomForm(groupKey = page.customGroups.firstOrNull()?.key.orEmpty())
            }
        }

        BackHandler(enabled = qtyForm != null || customForm != null || deleteCustom != null) {
            when {
                deleteCustom != null && !deleting -> deleteCustom = null
                qtyForm != null -> qtyForm = null
                customForm != null -> customForm = null
            }
        }

        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            Column(Modifier.fillMaxSize()) {
                Column(
                    Modifier.weight(1f).statusBarsPadding().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
                ) {
                    MobileWebHeader()
                    Text(
                        "دارایی‌ها",
                        style = MaterialTheme.typography.headlineSmall,
                        modifier = Modifier.padding(top = 12.dp).semantics { heading() },
                    )
                    Text(
                        "موجودی و بهای خرید دارایی‌هایتان را وارد کنید.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = DaraiitoTheme.extended.textMuted,
                        modifier = Modifier.padding(bottom = 12.dp),
                    )
                    flash?.let {
                        AlertBox(AlertKind.Success, it)
                        Spacer(Modifier.height(12.dp))
                    }
                    when (val state = load) {
                        Load.Loading -> if (showSkeleton) Skeleton()
                        Load.Error -> {
                            AlertBox(AlertKind.Error, "دارایی‌ها باز نشد.", "اتصال را بررسی کنید و دوباره امتحان کنید.")
                            Spacer(Modifier.height(12.dp))
                            PrimaryButton("دوباره", { attempt++ }, Modifier.fillMaxWidth(), icon = AppIcons.Refresh)
                        }
                        is Load.Ready -> PageBody(
                            state.page,
                            masked,
                            onEditQty = { row -> qtyForm = qtyFormFor(row) },
                            onAddCustom = {
                                customForm = CustomForm(groupKey = state.page.customGroups.firstOrNull()?.key.orEmpty())
                            },
                            onEditCustom = { c ->
                                customForm = CustomForm(c.id, c.name, c.groupKey, c.value, c.buyTotalToman.orEmpty())
                            },
                            onDeleteCustom = { deleteCustom = it },
                            onCarWeb = { openWeb("/assets") },
                            onQuick = { field ->
                                AssetsModel.rowForField(state.page, field)?.let { qtyForm = qtyFormFor(it) }
                            },
                        )
                    }
                    Spacer(Modifier.height(24.dp))
                }
                BottomNav("assets") { onNav(it) }
            }

            qtyForm?.let { f ->
                QtySheet(
                    form = f,
                    onDismiss = { qtyForm = null },
                    onChange = { qtyForm = it },
                    onSaved = { result ->
                        flash = result.title.ifEmpty { "ذخیره شد" }
                        qtyForm = null
                        attempt++
                    },
                )
            }

            customForm?.let { f ->
                val groups = (load as? Load.Ready)?.page?.customGroups.orEmpty()
                CustomSheet(
                    form = f,
                    groups = groups,
                    onDismiss = { customForm = null },
                    onChange = { customForm = it },
                    onSaved = { title ->
                        flash = title
                        customForm = null
                        attempt++
                    },
                )
            }

            deleteCustom?.let { asset ->
                val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
                ModalBottomSheet(
                    onDismissRequest = { if (!deleting) deleteCustom = null },
                    sheetState = sheet,
                    scrimColor = SheetScrim,
                    containerColor = MaterialTheme.colorScheme.surface,
                ) {
                    Column(Modifier.padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 16.dp)) {
                        Text("این دارایی حذف شود؟", style = MaterialTheme.typography.titleMedium)
                        Spacer(Modifier.height(10.dp))
                        Text(
                            AssetsModel.deleteConfirmLine(asset, if (masked) MASK else asset.valueLabel ?: asset.value),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Spacer(Modifier.height(20.dp))
                        ButtonPair({ mod -> SecondaryButton("انصراف", { deleteCustom = null }, mod, enabled = !deleting) }) { mod ->
                            DangerButton("حذف", {
                                deleting = true
                                scope.launch {
                                    val ok = withContext(Dispatchers.IO) {
                                        runCatching { NativeSession.delete("/api/custom-assets/${asset.id}") }.getOrNull()
                                    }
                                    deleting = false
                                    if (ok?.status == 401) { goToLogin(); return@launch }
                                    if (ok != null && ok.status in 200..299 && ok.json.optBoolean("ok")) {
                                        flash = "دارایی حذف شد."
                                        deleteCustom = null
                                        attempt++
                                    } else {
                                        deleteCustom = null
                                    }
                                }
                            }, mod, busy = deleting)
                        }
                    }
                }
            }
        }
    }

    @Composable
    private fun Skeleton() {
        AppCard {
            SkeletonBlock(Modifier.fillMaxWidth(.4f), 20.dp)
            Spacer(Modifier.height(12.dp))
            SkeletonBlock(Modifier.fillMaxWidth(), 56.dp, 16.dp)
        }
        Spacer(Modifier.height(12.dp))
        AppCard { repeat(4) { SkeletonBlock(Modifier.fillMaxWidth(), 48.dp, 12.dp); Spacer(Modifier.height(10.dp)) } }
    }

    @OptIn(ExperimentalLayoutApi::class)
    @Composable
    private fun PageBody(
        page: AssetsPage,
        masked: Boolean,
        onEditQty: (AssetRow) -> Unit,
        onAddCustom: () -> Unit,
        onEditCustom: (CustomAsset) -> Unit,
        onDeleteCustom: (CustomAsset) -> Unit,
        onCarWeb: () -> Unit,
        onQuick: (String) -> Unit,
    ) {
        if (!page.empty) {
            AppCard(padding = 12.dp) {
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        "جمع دارایی‌ها",
                        style = MaterialTheme.typography.titleSmall,
                        color = DaraiitoTheme.extended.textMuted,
                        modifier = Modifier.weight(1f).semantics { heading() },
                    )
                    Column(horizontalAlignment = Alignment.End) {
                        Text(
                            if (masked) MASK else (page.totalLabel ?: page.total),
                            style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Ltr),
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                        Text("تومان", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
            PrimaryButton("افزودن دارایی", onAddCustom, icon = AppIcons.Edit)
            Spacer(Modifier.height(12.dp))
        }

        if (page.empty) {
            AppCard {
                Text("اولین دارایی‌تان را اضافه کنید", style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
                Spacer(Modifier.height(8.dp))
                Text(
                    "هرچه دارید، از طلا و سکه تا دلار و رمزارز، با قیمت روز به تومان حساب می‌شود و در خانه جمع آن را می‌بینید.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = DaraiitoTheme.extended.textMuted,
                )
                Spacer(Modifier.height(14.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    AssetsModel.QUICK_ADDS.forEach { q ->
                        Text(
                            "${q.title}\n${q.unitHint}",
                            style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.onSurface,
                            modifier = Modifier
                                .clip(RoundedCornerShape(16.dp))
                                .background(MaterialTheme.colorScheme.surfaceContainerLow)
                                .border(1.dp, MaterialTheme.colorScheme.outline, RoundedCornerShape(16.dp))
                                .clickable { onQuick(q.field) }
                                .padding(horizontal = 14.dp, vertical = 12.dp)
                                .semantics { contentDescription = q.title },
                        )
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
            PrimaryButton("همهٔ دارایی‌ها", onAddCustom, Modifier.fillMaxWidth(), icon = AppIcons.Edit)
            return
        }

        page.groups.forEach { group ->
            val held = group.rows.filter { it.held }
            if (held.isEmpty()) return@forEach
            AppCard {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Text(group.title, style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
                    if (!group.subtotalLabel.isNullOrEmpty()) {
                        Text(
                            if (masked) "$MASK تومان" else "${group.subtotalLabel} تومان",
                            style = MaterialTheme.typography.bodySmall.copy(textDirection = TextDirection.Ltr),
                            color = DaraiitoTheme.extended.textMuted,
                        )
                    }
                }
                Spacer(Modifier.height(10.dp))
                held.forEach { row ->
                    HoldingItem(
                        row,
                        masked,
                        onEdit = { onEditQty(row) },
                        onChart = {
                            if (BuildConfig.NATIVE_ASSET_DETAIL &&
                                AssetDetailChartModel.isChartableKey(row.key, row.hasPrice)
                            ) {
                                startActivity(AssetDetailChartActivity.intent(this@AssetsActivity, row.key))
                            }
                        },
                    )
                    Spacer(Modifier.height(8.dp))
                }
            }
            Spacer(Modifier.height(12.dp))
        }

        if (AssetsModel.carShown(page.car)) {
            AppCard {
                Text("خودرو", style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
                Spacer(Modifier.height(8.dp))
                Text(
                    if (masked) MASK else (page.car.valueLabel ?: page.car.value ?: "—"),
                    style = MaterialTheme.typography.titleMedium.copy(textDirection = TextDirection.Ltr),
                )
                page.car.countLabel?.takeIf { it.isNotEmpty() }?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                }
                page.car.ago?.takeIf { it.isNotEmpty() }?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                }
                Spacer(Modifier.height(10.dp))
                SecondaryButton("مدیریت خودرو در وب", onCarWeb, Modifier.fillMaxWidth())
            }
            Spacer(Modifier.height(12.dp))
        }

        if (page.custom.isNotEmpty()) {
            AppCard {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("دارایی دیگر", style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
                    if (!page.customTotalLabel.isNullOrEmpty()) {
                        Text(
                            if (masked) "$MASK تومان" else "${page.customTotalLabel} تومان",
                            style = MaterialTheme.typography.bodySmall.copy(textDirection = TextDirection.Ltr),
                            color = DaraiitoTheme.extended.textMuted,
                        )
                    }
                }
                Spacer(Modifier.height(10.dp))
                page.custom.forEach { c ->
                    CustomItem(c, masked, onEdit = { onEditCustom(c) }, onDelete = { onDeleteCustom(c) })
                    Spacer(Modifier.height(8.dp))
                }
            }
            Spacer(Modifier.height(12.dp))
        }

        SecondaryButton("ویرایش موجودی قیمت‌دار", {
            val first = AssetsModel.heldRows(page).firstOrNull() ?: page.groups.flatMap { it.rows }.firstOrNull()
            if (first != null) onEditQty(first)
        }, Modifier.fillMaxWidth())
    }

    @Composable
    private fun HoldingItem(row: AssetRow, masked: Boolean, onEdit: () -> Unit, onChart: () -> Unit) {
        var menu by remember { mutableStateOf(false) }
        val chartable = BuildConfig.NATIVE_ASSET_DETAIL &&
            AssetDetailChartModel.isChartableKey(row.key, row.hasPrice)
        val colors = MaterialTheme.colorScheme
        val muted = DaraiitoTheme.extended.textMuted
        val shape = RoundedCornerShape(12.dp)
        Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Image(painterResource(assetIcon(row.key)), contentDescription = null, modifier = Modifier.size(36.dp))
                Column(Modifier.weight(1f)) {
                    Text(row.name, style = MaterialTheme.typography.titleSmall, color = colors.onSurface)
                    row.unitPrice?.toBigDecimalOrNull()?.takeIf { it.signum() > 0 && !row.manual }?.let {
                        val price = if (masked) MASK else faMoney(it.toLong())
                        Text("$price تومان / ${row.unit}", style = MaterialTheme.typography.bodySmall, color = muted)
                    }
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(
                        if (masked) MASK else (row.valueLabel ?: "—"),
                        style = MaterialTheme.typography.titleSmall.copy(textDirection = TextDirection.Ltr),
                        color = colors.onSurface,
                    )
                    Text("تومان", style = MaterialTheme.typography.bodySmall, color = muted)
                }
                Box {
                    IconButton(onClick = { menu = true }, modifier = Modifier.size(44.dp).semantics {
                        contentDescription = "منوی ${row.name}"
                    }) {
                        Icon(AppIcons.More, contentDescription = null, tint = muted)
                    }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text("ویرایش موجودی") }, onClick = { menu = false; onEdit() })
                    }
                }
            }
            Row(
                Modifier.fillMaxWidth().padding(top = 6.dp)
                    .clip(shape).background(colors.surfaceContainerLow).border(1.dp, colors.outlineVariant, shape)
                    .heightIn(min = 48.dp).clickable(onClick = onEdit)
                    .padding(horizontal = 10.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text("موجودی", style = MaterialTheme.typography.labelSmall, color = muted)
                    val qty = if (masked) MASK else row.quantityLabel.ifEmpty { row.quantity }
                    Text("$qty ${row.unit}", style = MaterialTheme.typography.bodySmall, color = colors.onSurface)
                }
                Column(Modifier.weight(1f)) {
                    Text("بهای خرید", style = MaterialTheme.typography.labelSmall, color = muted)
                    val buy = row.buyTotalTomanLabel?.let { if (masked) MASK else it }
                    Text(buy?.let { "$it تومان" } ?: "—", style = MaterialTheme.typography.bodySmall, color = colors.onSurface)
                }
                Icon(AppIcons.Edit, contentDescription = "ویرایش موجودی", tint = colors.primary, modifier = Modifier.size(18.dp))
            }
            if (chartable) {
                SecondaryButton("نمودار", onChart, accent = true, modifier = Modifier.padding(top = 4.dp))
            }
        }
    }

    @Composable
    private fun CustomItem(asset: CustomAsset, masked: Boolean, onEdit: () -> Unit, onDelete: () -> Unit) {
        var menu by remember { mutableStateOf(false) }
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow).padding(start = 12.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text(asset.name, style = MaterialTheme.typography.titleSmall)
                Text(asset.groupFa, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                if (asset.stale) {
                    Text("ارزش قدیمی است", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                }
            }
            Column(horizontalAlignment = Alignment.End) {
                Text(
                    if (masked) MASK else (asset.valueLabel ?: asset.value),
                    style = MaterialTheme.typography.titleSmall.copy(textDirection = TextDirection.Ltr),
                )
                Text("تومان", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
            }
            Box {
                IconButton(onClick = { menu = true }, modifier = Modifier.size(48.dp).semantics { contentDescription = "منوی ${asset.name}" }) {
                    Icon(AppIcons.More, contentDescription = null, tint = DaraiitoTheme.extended.textMuted)
                }
                DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                    DropdownMenuItem(text = { Text("ویرایش") }, onClick = { menu = false; onEdit() })
                    DropdownMenuItem(text = { Text("حذف", color = MaterialTheme.colorScheme.error) }, onClick = { menu = false; onDelete() })
                }
            }
        }
    }

    @OptIn(ExperimentalMaterial3Api::class)
    @Composable
    private fun QtySheet(
        form: QtyForm,
        onDismiss: () -> Unit,
        onChange: (QtyForm) -> Unit,
        onSaved: (AssetWriteResult) -> Unit,
    ) {
        val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        var busy by remember { mutableStateOf(false) }
        var fieldErrors by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
        var banner by remember { mutableStateOf<String?>(null) }
        val scope = rememberCoroutineScope()
        ModalBottomSheet(
            onDismissRequest = { if (!busy) onDismiss() },
            sheetState = sheet,
            scrimColor = SheetScrim,
            containerColor = MaterialTheme.colorScheme.surface,
        ) {
            Column(
                Modifier.padding(horizontal = 20.dp).navigationBarsPadding().imePadding().padding(bottom = 16.dp)
                    .verticalScroll(rememberScrollState()),
            ) {
                Text("ویرایش ${form.name}", style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
                Spacer(Modifier.height(14.dp))
                banner?.let { AlertBox(AlertKind.Error, it); Spacer(Modifier.height(12.dp)) }
                LabeledField(
                    "موجودی${if (form.unit.isNotEmpty()) " (${form.unit})" else ""}",
                    form.quantity,
                    { onChange(form.copy(quantity = it)); fieldErrors = fieldErrors - form.field },
                    error = fieldErrors[form.field],
                    ltr = true,
                    keyboardType = KeyboardType.Decimal,
                )
                if (form.supportsBuy) {
                    Spacer(Modifier.height(12.dp))
                    AmountField(
                        "قیمت خرید (تومان، اختیاری)",
                        form.buy,
                        { onChange(form.copy(buy = it)); fieldErrors = fieldErrors - "${form.field}_buy" },
                        error = fieldErrors["${form.field}_buy"],
                    )
                }
                Spacer(Modifier.height(20.dp))
                ButtonPair({ mod -> SecondaryButton("انصراف", onDismiss, mod, enabled = !busy) }) { mod ->
                    PrimaryButton("ذخیره", {
                        busy = true
                        banner = null
                        scope.launch {
                            val body = AssetsModel.saveBody(
                                mapOf(form.field to form.quantity),
                                if (form.supportsBuy) mapOf(form.field to form.buy) else emptyMap(),
                            )
                            val resp = withContext(Dispatchers.IO) {
                                runCatching { NativeSession.post("/api/assets", body) }.getOrNull()
                            }
                            busy = false
                            when {
                                resp == null -> banner = "ذخیره نشد. اتصال را بررسی کنید."
                                resp.status == 401 -> goToLogin()
                                else -> {
                                    val result = AssetsModel.writeResult(resp.status, resp.json)
                                    if (result.ok) onSaved(result)
                                    else {
                                        fieldErrors = result.fields
                                        banner = result.error.ifEmpty { "یکی از مقادیر وارد شده نامعتبر است" }
                                    }
                                }
                            }
                        }
                    }, mod, busy = busy)
                }
            }
        }
    }

    @OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
    @Composable
    private fun CustomSheet(
        form: CustomForm,
        groups: List<CustomGroup>,
        onDismiss: () -> Unit,
        onChange: (CustomForm) -> Unit,
        onSaved: (String) -> Unit,
    ) {
        val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        var busy by remember { mutableStateOf(false) }
        var fieldErrors by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
        var banner by remember { mutableStateOf<String?>(null) }
        val scope = rememberCoroutineScope()
        val editing = form.id != null
        ModalBottomSheet(
            onDismissRequest = { if (!busy) onDismiss() },
            sheetState = sheet,
            scrimColor = SheetScrim,
            containerColor = MaterialTheme.colorScheme.surface,
        ) {
            Column(
                Modifier.padding(horizontal = 20.dp).navigationBarsPadding().imePadding().padding(bottom = 16.dp)
                    .verticalScroll(rememberScrollState()),
            ) {
                Text(if (editing) "ویرایش دارایی" else "افزودن دارایی", style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
                Spacer(Modifier.height(14.dp))
                banner?.let { AlertBox(AlertKind.Error, it); Spacer(Modifier.height(12.dp)) }
                LabeledField(
                    "نام",
                    form.name,
                    { onChange(form.copy(name = it.take(40))); fieldErrors = fieldErrors - "name" },
                    error = fieldErrors["name"],
                )
                Spacer(Modifier.height(12.dp))
                Text("گروه", style = MaterialTheme.typography.labelLarge)
                Spacer(Modifier.height(8.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    groups.forEach { g ->
                        val selected = form.groupKey == g.key
                        val ext = DaraiitoTheme.extended
                        Text(
                            g.label,
                            style = MaterialTheme.typography.labelLarge,
                            color = if (selected) ext.onAccentFill else MaterialTheme.colorScheme.onSurface,
                            modifier = Modifier
                                .clip(RoundedCornerShape(999.dp))
                                .background(if (selected) ext.accentFill else MaterialTheme.colorScheme.surface)
                                .border(1.dp, if (selected) ext.accentFill else MaterialTheme.colorScheme.outline, RoundedCornerShape(999.dp))
                                .clickable { onChange(form.copy(groupKey = g.key)); fieldErrors = fieldErrors - "group_key" }
                                .padding(horizontal = 14.dp, vertical = 10.dp)
                                .semantics { contentDescription = g.label },
                        )
                    }
                }
                fieldErrors["group_key"]?.let {
                    Spacer(Modifier.height(6.dp))
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                }
                Spacer(Modifier.height(12.dp))
                AmountField(
                    "ارزش امروز (تومان)",
                    form.value,
                    { onChange(form.copy(value = it)); fieldErrors = fieldErrors - "value_toman" },
                    error = fieldErrors["value_toman"],
                )
                Spacer(Modifier.height(12.dp))
                AmountField(
                    "قیمت خرید (تومان، اختیاری)",
                    form.buy,
                    { onChange(form.copy(buy = it)); fieldErrors = fieldErrors - "buy_price" },
                    error = fieldErrors["buy_price"],
                )
                Spacer(Modifier.height(20.dp))
                ButtonPair({ mod -> SecondaryButton("انصراف", onDismiss, mod, enabled = !busy) }) { mod ->
                    PrimaryButton("ذخیره", {
                        busy = true
                        banner = null
                        scope.launch {
                            val body = AssetsModel.customBody(form.name, form.groupKey, form.value, form.buy)
                            val resp = withContext(Dispatchers.IO) {
                                runCatching {
                                    if (editing) NativeSession.patch("/api/custom-assets/${form.id}", body)
                                    else NativeSession.post("/api/custom-assets", body)
                                }.getOrNull()
                            }
                            busy = false
                            when {
                                resp == null -> banner = "ذخیره نشد. اتصال را بررسی کنید."
                                resp.status == 401 -> goToLogin()
                                resp.status in 200..299 && resp.json.optBoolean("ok") ->
                                    onSaved(if (editing) "دارایی ذخیره شد." else "دارایی اضافه شد.")
                                else -> {
                                    val fields = mutableMapOf<String, String>()
                                    resp.json.optJSONObject("fields")?.let { e -> e.keys().forEach { k -> fields[k] = e.optString(k) } }
                                    fieldErrors = fields
                                    banner = resp.json.optString("error").ifEmpty { resp.json.optString("message").ifEmpty { "ذخیره نشد" } }
                                }
                            }
                        }
                    }, mod, busy = busy)
                }
            }
        }
    }

    private fun qtyFormFor(row: AssetRow): QtyForm = QtyForm(
        field = row.field,
        name = row.name,
        unit = row.unit,
        quantity = row.quantity.takeIf { it != "0" }.orEmpty(),
        buy = row.buyTotalToman.orEmpty(),
        supportsBuy = row.field != "cash_toman",
    )

    private fun onNav(key: String) {
        when (key) {
            "assets" -> Unit
            "home" -> {
                startActivity(Intent(this, HomeActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
                finish()
            }
            "spending" -> if (BuildConfig.NATIVE_SPENDS) {
                startActivity(Intent(this, SpendsActivity::class.java))
                finish()
            } else openWeb(WebNav.ITEMS.first { it.key == "spending" }.href)
            "settings" -> if (BuildConfig.NATIVE_SETTINGS) {
                startActivity(Intent(this, SettingsActivity::class.java))
                finish()
            } else openWeb(WebNav.ITEMS.first { it.key == "settings" }.href)
            "debts" -> if (BuildConfig.NATIVE_DEBTS) {
                startActivity(Intent(this, DebtsActivity::class.java))
                finish()
            } else openWeb(WebNav.ITEMS.first { it.key == "debts" }.href)
            else -> WebNav.ITEMS.firstOrNull { it.key == key }?.let { openWeb(it.href); finish() }
        }
    }

    private fun openWeb(path: String) {
        startActivity(MainActivity.webIntent(this, path, forceWeb = true))
    }

    private fun goToLogin() {
        if (isFinishing) return
        startActivity(Intent(this, HomeActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK or Intent.FLAG_ACTIVITY_NEW_TASK))
        finish()
    }

    companion object {
        const val EXTRA_OPEN_ADD = "app.myinventory.ASSETS_OPEN_ADD"
    }
}
