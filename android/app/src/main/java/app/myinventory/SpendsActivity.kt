package app.myinventory

import android.content.Intent
import android.os.Bundle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.TextButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import app.myinventory.spends.BudgetOption
import app.myinventory.spends.SpendBudget
import app.myinventory.spends.SpendBar
import app.myinventory.spends.ReviewAmounts
import app.myinventory.spends.SpendReview
import app.myinventory.spends.SpendMonth
import app.myinventory.spends.SpendParent
import app.myinventory.spends.SpendRow
import app.myinventory.spends.SpendWriteResult
import app.myinventory.spends.SpendsModel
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
import app.myinventory.ui.format.faDigits
import app.myinventory.ui.theme.DaraiitoTheme
import app.myinventory.ui.theme.SheetScrim
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Native «خرج‌ها» tab: month list, add/edit sheet, native delete confirm.
 * Uses GET/POST /api/spends (+ categories); same session cookie as the WebView.
 */
class SpendsActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent { DaraiitoTheme { SpendsRoot() } }
    }

    private sealed interface Load {
        data object Loading : Load
        data object Error : Load
        data class Ready(val month: SpendMonth, val categories: List<SpendParent>) : Load
    }

    private data class FormState(
        val spendId: Int? = null,
        val amount: String = "",
        val note: String = "",
        val parentId: Int? = null,
        val categoryId: Int? = null,
        val year: String = "",
        val month: String = "",
        val day: String = "",
        val dateChip: String = "today",
    )

    @OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
    @Composable
    private fun SpendsRoot() {
        var year by rememberSaveable { mutableIntStateOf(0) }
        var month by rememberSaveable { mutableIntStateOf(0) }
        var page by rememberSaveable { mutableIntStateOf(1) }
        var reviewCategory by rememberSaveable { mutableStateOf<Int?>(null) }
        var load by remember { mutableStateOf<Load>(Load.Loading) }
        var attempt by remember { mutableIntStateOf(0) }
        var showSkeleton by remember { mutableStateOf(false) }
        var form by remember { mutableStateOf<FormState?>(null) }
        var budgetMonth by remember { mutableStateOf<SpendMonth?>(null) }
        var deleteRow by remember { mutableStateOf<SpendRow?>(null) }
        var deleting by remember { mutableStateOf(false) }
        var flash by remember { mutableStateOf<String?>(null) }
        var openAdd by rememberSaveable { mutableStateOf(intent.getBooleanExtra(EXTRA_OPEN_ADD, false)) }
        val scope = rememberCoroutineScope()
        val masked = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE).getBoolean(HomeActivity.KEY_MASK, HomeActivity.MASK_DEFAULT)

        LaunchedEffect(attempt, year, month, page, reviewCategory) {
            load = Load.Loading
            showSkeleton = false
            val job = launch { delay(1000); showSkeleton = true }
            val pair = withContext(Dispatchers.IO) {
                val path = if (year > 0) SpendsModel.monthQuery(year, month, page, reviewCategory) else "/api/spends"
                val spends = runCatching { NativeSession.request("GET", path) }.getOrNull()
                val cats = runCatching { NativeSession.request("GET", "/api/categories") }.getOrNull()
                spends to cats
            }
            job.cancel()
            val (spends, cats) = pair
            load = when {
                spends == null || cats == null -> Load.Error
                spends.status == 401 || cats.status == 401 -> { goToLogin(); Load.Error }
                spends.status != 200 || cats.status != 200 -> Load.Error
                else -> {
                    val m = SpendsModel.parseMonth(spends.json)
                    val c = SpendsModel.parseCategories(cats.json)
                    if (m == null || c == null) Load.Error
                    else {
                        if (year == 0) { year = m.year; month = m.month }
                        Load.Ready(m, c)
                    }
                }
            }
            if (openAdd && load is Load.Ready) {
                openAdd = false
                intent?.removeExtra(EXTRA_OPEN_ADD)
                val ready = load as Load.Ready
                if (!ready.month.isFutureMonth) form = blankForm(ready.month)
            }
        }

        BackHandler(enabled = form != null || deleteRow != null) {
            when {
                deleteRow != null && !deleting -> deleteRow = null
                form != null -> form = null
            }
        }

        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            Column(Modifier.fillMaxSize()) {
                Column(Modifier.statusBarsPadding().padding(horizontal = 16.dp)) { MobileWebHeader() }
                Column(
                    Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
                ) {
                    Spacer(Modifier.height(12.dp))
                    flash?.let {
                        AlertBox(AlertKind.Success, it)
                        Spacer(Modifier.height(12.dp))
                    }
                    when (val state = load) {
                        Load.Loading -> if (showSkeleton) Skeleton()
                        Load.Error -> {
                            AlertBox(AlertKind.Error, "خرج‌ها باز نشد.", "اتصال را بررسی کنید و دوباره امتحان کنید.")
                            Spacer(Modifier.height(12.dp))
                            PrimaryButton("دوباره", { attempt++ }, Modifier.fillMaxWidth(), icon = AppIcons.Refresh)
                        }
                        is Load.Ready -> MonthBody(
                            state.month, masked,
                            onPrev = { year = state.month.prevYear; month = state.month.prevMonth; reviewCategory = null; page = 1; attempt++ },
                            onNext = { year = state.month.nextYear; month = state.month.nextMonth; reviewCategory = null; page = 1; attempt++ },
                            onMore = { page = state.month.page + 1; attempt++ },
                            onBudget = { budgetMonth = state.month },
                            onCategory = { reviewCategory = it; page = 1 },
                            onAdd = { form = blankForm(state.month) },
                            onEdit = { row -> form = editForm(row, state.month) },
                            onDelete = { deleteRow = it },
                        )
                    }
                    Spacer(Modifier.height(24.dp))
                }
                val readyMonth = (load as? Load.Ready)?.month
                if (readyMonth != null && (readyMonth.hasAny || readyMonth.isFutureMonth)) {
                    PrimaryButton(
                        "ثبت خرج",
                        onClick = { form = blankForm(readyMonth) },
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
                        enabled = !readyMonth.isFutureMonth,
                        icon = AppIcons.Plus,
                    )
                }
                BottomNav("spending") { onNav(it) }
            }

            form?.let { f ->
                val cats = (load as? Load.Ready)?.categories.orEmpty()
                val m = (load as? Load.Ready)?.month
                FormSheet(
                    form = f,
                    categories = cats,
                    month = m,
                    onDismiss = { form = null },
                    onChange = { form = it },
                    onSaved = { result ->
                        flash = result.title.ifEmpty { "ذخیره شد" }
                        form = null
                        result.year?.let { year = it }
                        result.month?.let { month = it }
                        page = 1
                        attempt++
                    },
                )
            }

            budgetMonth?.let { selected ->
                BudgetSheet(selected, onDismiss = { budgetMonth = null }) { removed ->
                    budgetMonth = null
                    flash = if (removed) "سقف بودجه برداشته شد." else "سقف بودجه ذخیره شد."
                    attempt++
                }
            }

            deleteRow?.let { row ->
                val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
                ModalBottomSheet(
                    onDismissRequest = { if (!deleting) deleteRow = null },
                    sheetState = sheet,
                    scrimColor = SheetScrim,
                    containerColor = MaterialTheme.colorScheme.surface,
                ) {
                    Column(Modifier.padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 16.dp)) {
                        Text("این خرج حذف شود؟", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurface)
                        Spacer(Modifier.height(10.dp))
                        Text(
                            SpendsModel.deleteConfirmLine(row, if (masked) MASK else row.amountLabel),
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Spacer(Modifier.height(20.dp))
                        ButtonPair({ mod -> SecondaryButton("انصراف", { deleteRow = null }, mod, enabled = !deleting) }) { mod ->
                            DangerButton("حذف", {
                                deleting = true
                                scope.launch {
                                    val ok = withContext(Dispatchers.IO) {
                                        runCatching { NativeSession.post("/api/spends/${row.id}/delete", JSONObject()) }.getOrNull()
                                    }
                                    deleting = false
                                    if (ok?.status == 401) { goToLogin(); return@launch }
                                    if (ok?.status == 200 && ok.json.optBoolean("ok")) {
                                        flash = "خرج روزانه حذف شد."
                                        deleteRow = null
                                        attempt++
                                    } else {
                                        flash = null
                                        deleteRow = null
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
            SkeletonBlock(Modifier.fillMaxWidth(.5f), 20.dp)
            Spacer(Modifier.height(12.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                SkeletonBlock(Modifier.weight(1f), 64.dp, 16.dp)
                SkeletonBlock(Modifier.weight(1f), 64.dp, 16.dp)
            }
        }
        Spacer(Modifier.height(12.dp))
        AppCard { repeat(4) { SkeletonBlock(Modifier.fillMaxWidth(), 48.dp, 12.dp); Spacer(Modifier.height(10.dp)) } }
    }

    @OptIn(ExperimentalFoundationApi::class)
    @Composable
    private fun MonthBody(
        data: SpendMonth,
        masked: Boolean,
        onPrev: () -> Unit,
        onNext: () -> Unit,
        onMore: () -> Unit,
        onBudget: () -> Unit,
        onCategory: (Int?) -> Unit,
        onAdd: () -> Unit,
        onEdit: (SpendRow) -> Unit,
        onDelete: (SpendRow) -> Unit,
    ) {
        AppCard {
            Text(
                "خرج‌ها",
                style = MaterialTheme.typography.headlineSmall,
                color = MaterialTheme.colorScheme.onSurface,
                modifier = Modifier.semantics { heading() },
            )
            Row(
                Modifier.fillMaxWidth().padding(vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                MonthArrow("ماه قبل", 180f, onPrev)
                Text(
                    data.monthTitle,
                    style = MaterialTheme.typography.titleMedium,
                    textAlign = TextAlign.Center,
                    color = MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.weight(1f).semantics { heading() },
                )
                MonthArrow("ماه بعد", 0f, onNext)
            }
            if (data.hasAny) {
                if (data.isCurrentMonth) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Box(Modifier.weight(1f)) { SummaryTile("امروز", if (masked) MASK else data.todayLabel) }
                        Box(Modifier.weight(1f)) { SummaryTile("این ماه", if (masked) MASK else data.monthLabel) }
                    }
                } else {
                    SummaryTile("جمع ${data.monthName}", if (masked) MASK else data.monthLabel)
                }
                if (data.top.isNotEmpty()) {
                    Spacer(Modifier.height(12.dp))
                    var showRest by rememberSaveable(data.year, data.month) { mutableStateOf(false) }
                    CategoryBars(if (showRest) data.top + data.rest else data.top, masked)
                    if (data.rest.isNotEmpty()) {
                        val count = faDigits(data.rest.size.toString())
                        TextButton(onClick = { showRest = !showRest }, modifier = Modifier.heightIn(min = 48.dp)) {
                            Text(if (showRest) "نمایش کمتر" else "$count دستهٔ دیگر")
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
            }
            Text(
                "جدا از هزینهٔ ماهانه حساب می‌شود و روی مانده و ارزش دارایی‌ها اثری ندارد.",
                style = MaterialTheme.typography.bodySmall,
                color = DaraiitoTheme.extended.textMuted,
            )
        }
        data.budget?.takeIf { it.options.isNotEmpty() }?.let {
            Spacer(Modifier.height(12.dp))
            BudgetCard(it, masked, onBudget)
        }
        data.review?.let {
            Spacer(Modifier.height(12.dp))
            ReviewCard(it, masked, onCategory)
        }
        val listHeading = remember { BringIntoViewRequester() }
        LaunchedEffect(data.categoryLabel) {
            if (data.categoryLabel != null) {
                androidx.compose.runtime.withFrameNanos { }
                listHeading.bringIntoView()
            }
        }
        Spacer(Modifier.height(12.dp))
        AppCard {
            Text("فهرست خرج‌ها", style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurface,
                modifier = Modifier.bringIntoViewRequester(listHeading).semantics { heading() })
            data.categoryLabel?.let { label ->
                Text(label, style = MaterialTheme.typography.titleSmall)
                SecondaryButton("همهٔ دسته‌ها", { onCategory(null) }, accent = true)
            }
            when {
                data.groups.isNotEmpty() -> {
                    Spacer(Modifier.height(6.dp))
                    Text(data.countLabel, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                    Spacer(Modifier.height(10.dp))
                    data.groups.forEach { g ->
                        Row(
                            Modifier.fillMaxWidth().padding(vertical = 6.dp),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                g.label,
                                style = MaterialTheme.typography.labelLarge,
                                color = MaterialTheme.colorScheme.onSurface,
                                modifier = Modifier.weight(1f).semantics { heading() },
                            )
                            Text(
                                if (masked) "$MASK تومان" else "${g.totalLabel} تومان",
                                style = MaterialTheme.typography.bodySmall.copy(textDirection = TextDirection.Ltr),
                                color = DaraiitoTheme.extended.textMuted,
                            )
                        }
                        g.rows.forEach { row ->
                            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                            key(row.id) {
                                SpendItem(row, masked, onEdit = { onEdit(row) }, onDelete = { onDelete(row) })
                            }
                        }
                        Spacer(Modifier.height(10.dp))
                    }
                    if (data.hasMore) {
                        SecondaryButton(data.moreLabel.ifEmpty { "نمایش خرج بیشتر" }, onMore, Modifier.fillMaxWidth())
                    }
                }
                data.categoryLabel != null -> {
                    Text("در این ماه برای این دسته خرجی ثبت نشده است.", color = DaraiitoTheme.extended.textMuted)
                }
                data.isFutureMonth -> {
                    Spacer(Modifier.height(12.dp))
                    Text("در ${data.monthName} خرجی ثبت نشده است", style = MaterialTheme.typography.titleSmall)
                    Spacer(Modifier.height(8.dp))
                    Text("خرج آینده ثبت نمی‌شود", style = MaterialTheme.typography.bodyMedium, color = DaraiitoTheme.extended.textMuted)
                }
                !data.hasAny -> {
                    Spacer(Modifier.height(12.dp))
                    Text("اولین خرجتان را ثبت کنید", style = MaterialTheme.typography.titleSmall)
                    Spacer(Modifier.height(8.dp))
                    Text(
                        "هر خرج روزانه را با مبلغ و دسته ثبت کنید تا ببینید پولتان بیشتر کجا می‌رود.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = DaraiitoTheme.extended.textMuted,
                    )
                    Spacer(Modifier.height(12.dp))
                    EmptyStep("۱", "مبلغ و دسته را بزنید", "تاریخ امروز از قبل انتخاب شده است")
                    Spacer(Modifier.height(8.dp))
                    EmptyStep("۲", "در اپ اندروید، خودکار از پیامک", "پیامک‌های «برداشت» بانک خودکار ثبت می‌شوند")
                    Spacer(Modifier.height(14.dp))
                    PrimaryButton("ثبت اولین خرج", onAdd, Modifier.fillMaxWidth())
                }
                else -> {
                    Spacer(Modifier.height(12.dp))
                    Text("در ${data.monthName} خرجی ثبت نشده است", style = MaterialTheme.typography.titleSmall)
                    Spacer(Modifier.height(8.dp))
                    Text(
                        "اگر خرجی جا مانده، همین حالا ثبتش کنید؛ تاریخ را می‌توانید عوض کنید.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = DaraiitoTheme.extended.textMuted,
                    )
                    Spacer(Modifier.height(14.dp))
                    SecondaryButton("ثبت خرج در ${data.monthName}", onAdd, Modifier.fillMaxWidth(), icon = AppIcons.Edit)
                }
            }
        }
    }

    @Composable
    private fun ReviewCard(review: SpendReview, masked: Boolean, onCategory: (Int?) -> Unit) {
        var expanded by rememberSaveable { mutableStateOf(false) }
        AppCard {
            Text("مرور ماه", style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
            Spacer(Modifier.height(6.dp))
            Text(
                "مقایسه با ${review.previousTitle}" + (review.days?.let { " · $it روز اول هر ماه" } ?: ""),
                style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted,
            )
            Spacer(Modifier.height(8.dp))
            ReviewComparison(review.total, masked)
            BudgetAmount("خرج در دسته‌های بدون سقف", review.unbudgeted, masked)
            Text(
                "${review.within} دسته در بودجه · ${review.over} دسته بیش از بودجه",
                style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted,
            )
            if (review.categories.isNotEmpty()) {
                Spacer(Modifier.height(8.dp))
                SecondaryButton(
                    if (expanded) "نمایش کمتر" else "تغییر خرج به تفکیک دسته",
                    { expanded = !expanded }, accent = true,
                )
            }
            if (expanded) {
                review.categories.forEach { row ->
                    Spacer(Modifier.height(8.dp))
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    if (row.hasSpends) {
                        TextButton(onClick = { onCategory(row.id) }, modifier = Modifier.heightIn(min = 48.dp)) {
                            Text(row.label)
                        }
                    } else {
                        Text(row.label, modifier = Modifier.padding(vertical = 8.dp), style = MaterialTheme.typography.titleSmall)
                    }
                    ReviewComparison(row.amounts, masked)
                    Text(row.budgetStatus, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                }
            }
        }
    }

    @Composable
    private fun ReviewComparison(values: ReviewAmounts, masked: Boolean) {
        BudgetAmount("ماه انتخاب‌شده", values.current, masked)
        BudgetAmount("ماه قبل", values.previous, masked)
        BudgetAmount("تفاوت", values.delta, masked)
    }

    @Composable
    private fun BudgetCard(budget: SpendBudget, masked: Boolean, onEdit: () -> Unit) {
        val colors = MaterialTheme.colorScheme
        AppCard {
            Text("بودجهٔ ماه", style = MaterialTheme.typography.titleSmall, color = colors.onSurface,
                modifier = Modifier.semantics { heading() })
            if (budget.rows.isEmpty()) {
                Spacer(Modifier.height(6.dp))
                Text(
                    "برای کل خرج‌های این ماه یا یک دسته سقف بگذارید.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = DaraiitoTheme.extended.textMuted,
                )
            }
            budget.rows.forEach { row ->
                Spacer(Modifier.height(10.dp))
                val shape = RoundedCornerShape(12.dp)
                Column(Modifier.fillMaxWidth().border(1.dp, colors.outlineVariant, shape).padding(10.dp)) {
                    Text(row.label, style = MaterialTheme.typography.titleSmall, color = colors.onSurface)
                    BudgetAmount("سقف", row.limitLabel, masked)
                    BudgetAmount("خرج‌شده", row.spentLabel, masked)
                    BudgetAmount(if (row.over) "بیش از بودجه" else "مانده", row.balanceLabel, masked, row.over)
                }
            }
            Spacer(Modifier.height(10.dp))
            SecondaryButton(if (budget.rows.isEmpty()) "تعیین بودجه" else "ویرایش بودجه", onEdit, accent = true)
        }
    }

    @Composable
    private fun BudgetAmount(label: String, amount: String, masked: Boolean, over: Boolean = false) {
        val colors = MaterialTheme.colorScheme
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                label, style = MaterialTheme.typography.bodySmall,
                color = if (over) colors.error else DaraiitoTheme.extended.textMuted,
                modifier = Modifier.weight(1f),
            )
            Text(
                if (masked) "$MASK تومان" else "$amount تومان",
                style = MaterialTheme.typography.bodySmall, color = colors.onSurface,
            )
        }
    }

    @OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
    @Composable
    private fun BudgetSheet(month: SpendMonth, onDismiss: () -> Unit, onSaved: (Boolean) -> Unit) {
        val budget = month.budget ?: return
        val first = budget.options.firstOrNull() ?: return
        var selected by remember { mutableStateOf(first) }
        var amount by remember { mutableStateOf("") }
        var busy by remember { mutableStateOf(false) }
        var error by remember { mutableStateOf("") }
        val scope = rememberCoroutineScope()

        fun choose(option: BudgetOption) {
            selected = option
            amount = ""
            error = ""
        }

        fun submit(remove: Boolean) {
            if (busy) return
            busy = true
            error = ""
            val body = JSONObject().put("year", month.year).put("month", month.month)
                .put("scope", selected.scope).put("amount_toman", amount).put("action", if (remove) "remove" else "save")
            scope.launch {
                val response = withContext(Dispatchers.IO) {
                    runCatching { NativeSession.post("/api/spends/budget", body) }.getOrNull()
                }
                busy = false
                when {
                    response?.status == 401 -> goToLogin()
                    response?.status == 200 && response.json.optBoolean("ok") -> onSaved(remove)
                    else -> error = response?.json?.optString("error").orEmpty().ifEmpty {
                        "بودجه تغییر نکرد. اتصال را بررسی کنید و دوباره امتحان کنید."
                    }
                }
            }
        }

        ModalBottomSheet(
            onDismissRequest = { if (!busy) onDismiss() },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
            scrimColor = SheetScrim,
            containerColor = MaterialTheme.colorScheme.surface,
        ) {
            Column(
                Modifier.fillMaxWidth().navigationBarsPadding().imePadding().verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp).padding(bottom = 20.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(
                    "بودجهٔ ${month.monthTitle}",
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.semantics { heading() },
                )
                Text("بودجه برای", style = MaterialTheme.typography.labelLarge)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    budget.options.forEach { option ->
                        Chip(option.label, selected.scope == option.scope) { if (!busy) choose(option) }
                    }
                }
                if (!selected.archived) {
                    AmountField("سقف بودجه", amount, { amount = it; error = "" })
                }
                if (error.isNotEmpty()) AlertBox(AlertKind.Error, error)
                ButtonPair({ modifier -> SecondaryButton("بستن", onDismiss, modifier, enabled = !busy) }) { modifier ->
                    PrimaryButton("ذخیرهٔ سقف", { submit(false) }, modifier, enabled = !selected.archived && amount.isNotBlank(), busy = busy)
                }
                if (budget.rows.any { it.scope == selected.scope }) {
                    SecondaryButton("برداشتن سقف انتخاب‌شده", { submit(true) }, enabled = !busy)
                }
            }
        }
    }

    @Composable
    private fun MonthArrow(label: String, rotation: Float, onClick: () -> Unit) {
        val shape = RoundedCornerShape(12.dp)
        IconButton(
            onClick = onClick,
            modifier = Modifier.size(48.dp).border(1.dp, MaterialTheme.colorScheme.outlineVariant, shape),
        ) {
            Icon(
                AppIcons.Chevron,
                contentDescription = label,
                tint = MaterialTheme.colorScheme.onSurface,
                modifier = Modifier.rotate(rotation),
            )
        }
    }

    @Composable
    private fun EmptyStep(n: String, title: String, sub: String) {
        Row(verticalAlignment = Alignment.Top) {
            Box(
                Modifier.size(28.dp).clip(CircleShape).background(MaterialTheme.colorScheme.primaryContainer),
                contentAlignment = Alignment.Center,
            ) {
                Text(faDigits(n), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onPrimaryContainer)
            }
            Spacer(Modifier.width(10.dp))
            Column {
                Text(title, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurface)
                Text(sub, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
            }
        }
    }

    @Composable
    private fun CategoryBars(bars: List<SpendBar>, masked: Boolean) {
        bars.forEach { bar ->
            val color = Color(SpendsModel.parseColor(bar.color))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(bar.name, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurface, modifier = Modifier.weight(1f))
                Text(
                    if (masked) "$MASK تومان، $MASK" else "${bar.amountLabel} تومان، ${bar.shareLabel}",
                    style = MaterialTheme.typography.bodySmall.copy(textDirection = TextDirection.Ltr),
                    color = DaraiitoTheme.extended.textMuted,
                )
            }
            Spacer(Modifier.height(6.dp))
            Box(Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)) {
                Box(
                    Modifier.fillMaxWidth((bar.share.coerceIn(2, 100)) / 100f)
                        .height(6.dp)
                        .clip(RoundedCornerShape(999.dp))
                        .background(color),
                )
            }
            Spacer(Modifier.height(10.dp))
        }
    }

    @Composable
    private fun SummaryTile(label: String, amount: String) {
        AppCard(padding = 12.dp) {
            Text(label, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
            Spacer(Modifier.height(4.dp))
            Text(
                amount,
                style = DaraiitoTheme.amount.large.copy(fontSize = 18.sp, textDirection = TextDirection.Ltr),
                color = MaterialTheme.colorScheme.onSurface,
            )
            Text("تومان", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
        }
    }

    @Composable
    private fun SpendItem(row: SpendRow, masked: Boolean, onEdit: () -> Unit, onDelete: () -> Unit) {
        val color = Color(SpendsModel.parseColor(row.color))
        var menuOpen by remember { mutableStateOf(false) }
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            val stacked = maxWidth < 365.dp * LocalDensity.current.fontScale
            Row(
                Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(vertical = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    Modifier.size(36.dp).clip(CircleShape).background(color.copy(alpha = 0.18f)),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        row.icon.ifEmpty { row.parentName.take(1) },
                        color = MaterialTheme.colorScheme.onSurface,
                        style = MaterialTheme.typography.titleSmall,
                    )
                }
                Column(Modifier.weight(1f)) {
                    Text(row.name, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurface)
                    val sub = buildString {
                        if (row.fromSms) append("از پیامک · ")
                        append(row.parentName.ifEmpty { row.dayLabel })
                        if (row.note.isNotBlank()) append("، ").append(row.note)
                    }
                    Text(sub, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                    if (stacked) SpendAmount(row, masked, Alignment.Start)
                }
                if (!stacked) SpendAmount(row, masked, Alignment.End)
                Box {
                    IconButton(
                        onClick = { menuOpen = true },
                        modifier = Modifier.size(48.dp).semantics {
                            contentDescription = "گزینه‌های خرج ${row.name}، ${row.dayLabel}"
                        },
                    ) {
                        Icon(AppIcons.More, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                        DropdownMenuItem(
                            text = { Text("ویرایش") },
                            onClick = { menuOpen = false; onEdit() },
                        )
                        DropdownMenuItem(
                            text = { Text("حذف…", color = MaterialTheme.colorScheme.error) },
                            onClick = { menuOpen = false; onDelete() },
                        )
                    }
                }
            }
        }
    }

    @Composable
    private fun SpendAmount(row: SpendRow, masked: Boolean, alignment: Alignment.Horizontal) {
        Column(horizontalAlignment = alignment) {
            Text(
                if (masked) MASK else row.amountLabel,
                style = DaraiitoTheme.amount.large.copy(fontSize = 16.sp, textDirection = TextDirection.Ltr),
                color = MaterialTheme.colorScheme.onSurface,
            )
            Text("تومان", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
        }
    }

    @OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
    @Composable
    private fun FormSheet(
        form: FormState,
        categories: List<SpendParent>,
        month: SpendMonth?,
        onDismiss: () -> Unit,
        onChange: (FormState) -> Unit,
        onSaved: (SpendWriteResult) -> Unit,
    ) {
        var busy by remember { mutableStateOf(false) }
        var offline by remember { mutableStateOf(false) }
        var result by remember { mutableStateOf<SpendWriteResult?>(null) }
        val scope = rememberCoroutineScope()
        val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        val parent = categories.firstOrNull { it.id == form.parentId }
        val children = parent?.children.orEmpty()
        val errors = result?.fields.orEmpty()

        ModalBottomSheet(
            onDismissRequest = { if (!busy) onDismiss() },
            sheetState = sheet,
            scrimColor = SheetScrim,
            containerColor = MaterialTheme.colorScheme.surface,
        ) {
            Column(
                Modifier.fillMaxWidth().navigationBarsPadding().imePadding()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp).padding(bottom = 20.dp),
            ) {
                Text(
                    if (form.spendId == null) "ثبت خرج" else "ویرایش خرج",
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.semantics { heading() },
                )
                Spacer(Modifier.height(14.dp))
                if (result?.ok == false) {
                    AlertBox(
                        AlertKind.Error,
                        if (errors.size == 1) errors.values.first() else result?.error?.ifEmpty { "خرج ذخیره نشد" } ?: "خرج ذخیره نشد",
                        if (errors.size > 1) errors.values.first() else null,
                    )
                    Spacer(Modifier.height(12.dp))
                }
                if (offline) {
                    AlertBox(AlertKind.Error, "ذخیره نشد", "اتصال را بررسی کنید و دوباره بزنید.")
                    Spacer(Modifier.height(12.dp))
                }
                AmountField("مبلغ", form.amount, { onChange(form.copy(amount = it)); result = null }, error = errors["amount_toman"])
                Spacer(Modifier.height(14.dp))
                Text("دسته", style = MaterialTheme.typography.labelLarge)
                Spacer(Modifier.height(8.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    categories.forEach { p ->
                        Chip(p.name, form.parentId == p.id, Color(SpendsModel.parseColor(p.color))) {
                            onChange(form.copy(parentId = p.id, categoryId = null)); result = null
                        }
                    }
                }
                if (errors["category_id"] != null && form.parentId == null) {
                    Text(errors.getValue("category_id"), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error,
                        modifier = Modifier.padding(top = 6.dp))
                }
                if (form.parentId != null) {
                    Spacer(Modifier.height(12.dp))
                    Text("زیردسته", style = MaterialTheme.typography.labelLarge)
                    Spacer(Modifier.height(8.dp))
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        children.forEach { c ->
                            Chip(c.name, form.categoryId == c.id, Color(SpendsModel.parseColor(parent?.color.orEmpty()))) {
                                onChange(form.copy(categoryId = c.id)); result = null
                            }
                        }
                    }
                    errors["category_id"]?.let {
                        Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error,
                            modifier = Modifier.padding(top = 6.dp))
                    }
                }
                Spacer(Modifier.height(14.dp))
                LabeledField("یادداشت", form.note, { onChange(form.copy(note = it.take(120))) }, hint = "اختیاری، مثلاً نان و شیر")
                Spacer(Modifier.height(14.dp))
                Text("تاریخ", style = MaterialTheme.typography.labelLarge)
                Spacer(Modifier.height(8.dp))
                if (month != null) {
                    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Chip(todayChipLabel(month), form.dateChip == "today") {
                            val t = month.today
                            onChange(form.copy(dateChip = "today", year = "${t[0]}", month = "${t[1]}", day = "${t[2]}")); result = null
                        }
                        Chip("دیروز", form.dateChip == "yesterday") {
                            val y = month.yesterday
                            onChange(form.copy(dateChip = "yesterday", year = "${y[0]}", month = "${y[1]}", day = "${y[2]}")); result = null
                        }
                        Chip("تاریخ دیگر", form.dateChip == "other") {
                            onChange(form.copy(dateChip = "other")); result = null
                        }
                    }
                }
                if (form.dateChip == "other" || month == null) {
                    Spacer(Modifier.height(10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Box(Modifier.weight(1f)) {
                            LabeledField("سال", form.year, { onChange(form.copy(year = digitsOnly(it).take(4), dateChip = "other")); result = null },
                                error = errors["year"], ltr = true)
                        }
                        Box(Modifier.weight(1f)) {
                            LabeledField("ماه", form.month, { onChange(form.copy(month = digitsOnly(it).take(2), dateChip = "other")); result = null },
                                error = errors["month"], ltr = true)
                        }
                        Box(Modifier.weight(1f)) {
                            LabeledField("روز", form.day, { onChange(form.copy(day = digitsOnly(it).take(2), dateChip = "other")); result = null },
                                error = errors["day"], ltr = true)
                        }
                    }
                } else {
                    listOf("year" to errors["year"], "month" to errors["month"], "day" to errors["day"])
                        .firstOrNull { it.second != null }?.second?.let {
                            Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error,
                                modifier = Modifier.padding(top = 6.dp))
                        }
                }
                Spacer(Modifier.height(20.dp))
                ButtonPair({ mod -> SecondaryButton("انصراف", onDismiss, mod, enabled = !busy) }) { mod ->
                    PrimaryButton(
                        if (form.spendId == null) "ثبت خرج" else "ذخیرهٔ تغییرات",
                        {
                            busy = true; offline = false; result = null
                            scope.launch {
                                val body = JSONObject()
                                    .put("amount_toman", form.amount)
                                    .put("year", form.year)
                                    .put("month", form.month)
                                    .put("day", form.day)
                                    .put("parent_id", form.parentId?.toString().orEmpty())
                                    .put("category_id", form.categoryId?.toString().orEmpty())
                                    .put("note", form.note)
                                val path = if (form.spendId == null) "/api/spends" else "/api/spends/${form.spendId}"
                                val r = withContext(Dispatchers.IO) {
                                    runCatching { NativeSession.post(path, body) }.getOrNull()
                                }
                                busy = false
                                when {
                                    r == null -> offline = true
                                    r.status == 401 -> goToLogin()
                                    else -> {
                                        val wr = SpendsModel.writeResult(r.status, r.json)
                                        result = wr
                                        if (wr.ok) onSaved(wr)
                                    }
                                }
                            }
                        },
                        mod,
                        busy = busy,
                    )
                }
            }
        }
    }

    @Composable
    private fun Chip(label: String, selected: Boolean, accent: Color? = null, onClick: () -> Unit) {
        val cs = MaterialTheme.colorScheme
        val tone = accent ?: cs.primary
        val bg = if (selected) tone.copy(alpha = 0.16f) else cs.surfaceContainerLowest
        val border = if (selected) tone else cs.outline
        Text(
            label,
            style = MaterialTheme.typography.labelLarge,
            color = if (selected) tone else cs.onSurface,
            modifier = Modifier
                .heightIn(min = 44.dp)
                .clip(RoundedCornerShape(999.dp))
                .background(bg)
                .border(1.dp, border, RoundedCornerShape(999.dp))
                .clickable(onClick = onClick)
                .padding(horizontal = 14.dp, vertical = 10.dp),
        )
    }

    private fun blankForm(m: SpendMonth): FormState {
        val t = m.today
        return FormState(
            year = "${t.getOrElse(0) { m.year }}",
            month = "${t.getOrElse(1) { m.month }}",
            day = "${t.getOrElse(2) { 1 }}",
            dateChip = "today",
        )
    }

    private fun editForm(row: SpendRow, m: SpendMonth): FormState {
        val y = row.jalali.getOrElse(0) { m.year }
        val mo = row.jalali.getOrElse(1) { m.month }
        val d = row.jalali.getOrElse(2) { 1 }
        return FormState(
            spendId = row.id,
            amount = row.amount,
            note = row.note,
            parentId = row.parentId,
            categoryId = row.categoryId,
            year = "$y",
            month = "$mo",
            day = "$d",
            dateChip = SpendsModel.dateChip(y, mo, d, m.today, m.yesterday),
        )
    }

    private fun todayChipLabel(m: SpendMonth): String {
        val day = m.today.getOrNull(2) ?: return "امروز"
        return "امروز، ${faDigits("$day")}"
    }

    private fun digitsOnly(raw: String): String = raw.mapNotNull { c ->
        when (c) {
            in '0'..'9' -> c
            in '۰'..'۹' -> '0' + (c - '۰')
            in '٠'..'٩' -> '0' + (c - '٠')
            else -> null
        }
    }.joinToString("")

    private fun onNav(key: String) {
        when (key) {
            "spending" -> Unit
            "home" -> {
                startActivity(Intent(this, HomeActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
                finish()
            }
            "settings" -> if (BuildConfig.NATIVE_SETTINGS) {
                startActivity(Intent(this, SettingsActivity::class.java))
                finish()
            } else openWeb(WebNav.ITEMS.first { it.key == "settings" }.href)
            "assets" -> if (BuildConfig.NATIVE_ASSETS) {
                startActivity(Intent(this, AssetsActivity::class.java))
                finish()
            } else openWeb(WebNav.ITEMS.first { it.key == "assets" }.href)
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
        const val EXTRA_OPEN_ADD = "app.myinventory.SPENDS_OPEN_ADD"
    }
}
