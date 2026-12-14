package app.myinventory

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.appcompat.app.AppCompatActivity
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
import androidx.compose.foundation.layout.width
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
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import app.myinventory.debts.DebtRow
import app.myinventory.debts.DebtWriteResult
import app.myinventory.debts.DebtsModel
import app.myinventory.debts.DebtsPage
import app.myinventory.debts.ExpenseRow
import app.myinventory.debts.NextStrip
import app.myinventory.debts.ReminderOption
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
import app.myinventory.ui.components.TopBar
import app.myinventory.ui.format.MASK
import app.myinventory.ui.theme.DaraiitoTheme
import app.myinventory.ui.theme.SheetScrim
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/**
 * Native «بدهی‌ها» tab: loans, monthly expenses, salary «مانده» on tap only.
 * Uses GET/POST /api/debts and /api/expenses; GET /api/salary for the left tile.
 */
class DebtsActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent { DaraiitoTheme { DebtsRoot() } }
    }

    private sealed interface Load {
        data object Loading : Load
        data object Error : Load
        data class Ready(val page: DebtsPage) : Load
    }

    private sealed interface DeleteTarget {
        data class Debt(val row: DebtRow) : DeleteTarget
        data class Expense(val row: ExpenseRow) : DeleteTarget
    }

    private data class DebtForm(
        val id: Int? = null,
        val title: String = "",
        val monthly: String = "",
        val months: String = "",
        val dueYear: String = "",
        val dueMonth: String = "",
        val dueDay: String = "",
        val reminder: String = "1",
    )

    private data class ExpenseForm(
        val id: Int? = null,
        val title: String = "",
        val amount: String = "",
        val dueDay: String = "",
    )

    private data class SalaryShown(val left: String, val salary: String?)

    private data class PaymentItem(
        val id: Int,
        val periodLabel: String,
        val amountLabel: String,
        val paidOnJalali: String,
        val canUndo: Boolean,
    )

    private sealed interface PaymentHistory {
        data object Loading : PaymentHistory
        data object Failed : PaymentHistory
        data class Ready(val payments: List<PaymentItem>) : PaymentHistory
    }

    @OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
    @Composable
    private fun DebtsRoot() {
        var load by remember { mutableStateOf<Load>(Load.Loading) }
        var attempt by remember { mutableIntStateOf(0) }
        var showSkeleton by remember { mutableStateOf(false) }
        var debtForm by remember { mutableStateOf<DebtForm?>(null) }
        var expenseForm by remember { mutableStateOf<ExpenseForm?>(null) }
        var deleteTarget by remember { mutableStateOf<DeleteTarget?>(null) }
        var deleting by remember { mutableStateOf(false) }
        var flash by remember { mutableStateOf<String?>(null) }
        var openAddDebt by remember { mutableStateOf(intent.getBooleanExtra(EXTRA_OPEN_ADD_DEBT, false)) }
        var openAddExpense by remember { mutableStateOf(intent.getBooleanExtra(EXTRA_OPEN_ADD_EXPENSE, false)) }
        val scope = rememberCoroutineScope()
        val masked = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE)
            .getBoolean(HomeActivity.KEY_MASK, HomeActivity.MASK_DEFAULT)

        LaunchedEffect(attempt) {
            load = Load.Loading
            showSkeleton = false
            val job = launch { delay(1000); showSkeleton = true }
            val resp = withContext(Dispatchers.IO) {
                runCatching { NativeSession.request("GET", "/api/debts") }.getOrNull()
            }
            job.cancel()
            load = when {
                resp == null -> Load.Error
                resp.status == 401 -> { goToLogin(); Load.Error }
                resp.status != 200 -> Load.Error
                else -> {
                    val page = DebtsModel.parsePage(resp.json)
                    if (page == null) Load.Error else Load.Ready(page)
                }
            }
            if (load is Load.Ready) {
                if (openAddDebt) {
                    openAddDebt = false
                    intent?.removeExtra(EXTRA_OPEN_ADD_DEBT)
                    debtForm = DebtForm()
                }
                if (openAddExpense) {
                    openAddExpense = false
                    intent?.removeExtra(EXTRA_OPEN_ADD_EXPENSE)
                    expenseForm = ExpenseForm()
                }
            }
        }

        BackHandler(enabled = debtForm != null || expenseForm != null || deleteTarget != null) {
            when {
                deleteTarget != null && !deleting -> deleteTarget = null
                debtForm != null -> debtForm = null
                expenseForm != null -> expenseForm = null
            }
        }

        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            Column(Modifier.fillMaxSize()) {
                Column(
                    Modifier.weight(1f).statusBarsPadding().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
                ) {
                    TopBar("بدهی‌ها")
                    Text(
                        "وام‌ها و قسط‌ها، و پرداخت‌های ثابت هر ماه مثل اجاره و قبض.",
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
                            AlertBox(AlertKind.Error, "بدهی‌ها باز نشد.", "اتصال را بررسی کنید و دوباره امتحان کنید.")
                            Spacer(Modifier.height(12.dp))
                            PrimaryButton("دوباره", { attempt++ }, Modifier.fillMaxWidth(), icon = AppIcons.Refresh)
                        }
                        is Load.Ready -> PageBody(
                            state.page,
                            masked,
                            onReload = { attempt++ },
                            onAddDebt = { debtForm = DebtForm() },
                            onEditDebt = { debtForm = debtFormFor(it) },
                            onAddExpense = { expenseForm = ExpenseForm() },
                            onEditExpense = { expenseForm = expenseFormFor(it) },
                            onDeleteDebt = { deleteTarget = DeleteTarget.Debt(it) },
                            onDeleteExpense = { deleteTarget = DeleteTarget.Expense(it) },
                            onFlash = { flash = it },
                        )
                    }
                    Spacer(Modifier.height(24.dp))
                }
                BottomNav("debts") { onNav(it) }
            }

            debtForm?.let { f ->
                val options = (load as? Load.Ready)?.page?.reminderOptions.orEmpty().ifEmpty { DebtsModel.REMINDER_OPTIONS }
                DebtSheet(
                    form = f,
                    reminderOptions = options,
                    onDismiss = { debtForm = null },
                    onChange = { debtForm = it },
                    onSaved = { result ->
                        flash = result.title.ifEmpty { "ذخیره شد" }
                        debtForm = null
                        attempt++
                    },
                )
            }

            expenseForm?.let { f ->
                ExpenseSheet(
                    form = f,
                    onDismiss = { expenseForm = null },
                    onChange = { expenseForm = it },
                    onSaved = { result ->
                        flash = result.title.ifEmpty { "ذخیره شد" }
                        expenseForm = null
                        attempt++
                    },
                )
            }

            deleteTarget?.let { target ->
                val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
                val line = when (target) {
                    is DeleteTarget.Debt -> DebtsModel.deleteConfirmLine(
                        target.row,
                        if (masked) MASK else target.row.monthlyLabel,
                    )
                    is DeleteTarget.Expense -> DebtsModel.deleteConfirmLine(
                        target.row,
                        if (masked) MASK else target.row.amountLabel,
                    )
                }
                val title = when (target) {
                    is DeleteTarget.Debt -> "این قسط حذف شود؟"
                    is DeleteTarget.Expense -> "این هزینهٔ ماهانه حذف شود؟"
                }
                ModalBottomSheet(
                    onDismissRequest = { if (!deleting) deleteTarget = null },
                    sheetState = sheet,
                    scrimColor = SheetScrim,
                    containerColor = MaterialTheme.colorScheme.surface,
                ) {
                    Column(Modifier.padding(horizontal = 20.dp).navigationBarsPadding().padding(bottom = 16.dp)) {
                        Text(title, style = MaterialTheme.typography.titleMedium)
                        Spacer(Modifier.height(10.dp))
                        Text(line, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Spacer(Modifier.height(20.dp))
                        ButtonPair({ mod -> SecondaryButton("انصراف", { deleteTarget = null }, mod, enabled = !deleting) }) { mod ->
                            DangerButton("حذف", {
                                deleting = true
                                scope.launch {
                                    val path = when (target) {
                                        is DeleteTarget.Debt -> "/api/debts/${target.row.id}/delete"
                                        is DeleteTarget.Expense -> "/api/expenses/${target.row.id}/delete"
                                    }
                                    val ok = withContext(Dispatchers.IO) {
                                        runCatching { NativeSession.post(path, JSONObject()) }.getOrNull()
                                    }
                                    deleting = false
                                    if (ok?.status == 401) { goToLogin(); return@launch }
                                    if (ok != null && ok.status in 200..299 && ok.json.optBoolean("ok")) {
                                        flash = ok.json.optString("title").ifEmpty { "حذف شد." }
                                        deleteTarget = null
                                        attempt++
                                    } else {
                                        deleteTarget = null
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
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                repeat(2) { SkeletonBlock(Modifier.weight(1f), 64.dp, 16.dp) }
            }
        }
        Spacer(Modifier.height(12.dp))
        AppCard { repeat(3) { SkeletonBlock(Modifier.fillMaxWidth(), 48.dp, 12.dp); Spacer(Modifier.height(10.dp)) } }
    }

    @OptIn(ExperimentalLayoutApi::class)
    @Composable
    private fun PageBody(
        page: DebtsPage,
        masked: Boolean,
        onReload: () -> Unit,
        onAddDebt: () -> Unit,
        onEditDebt: (DebtRow) -> Unit,
        onAddExpense: () -> Unit,
        onEditExpense: (ExpenseRow) -> Unit,
        onDeleteDebt: (DebtRow) -> Unit,
        onDeleteExpense: (ExpenseRow) -> Unit,
        onFlash: (String) -> Unit,
    ) {
        val scope = rememberCoroutineScope()
        var salaryShown by remember { mutableStateOf<SalaryShown?>(null) }
        var salaryBusy by remember { mutableStateOf(false) }
        val histOpen = remember { mutableStateMapOf<Int, Boolean>() }
        val histData = remember { mutableStateMapOf<Int, PaymentHistory>() }
        var paymentBusy by remember { mutableStateOf(false) }

        fun submitPayment(path: String, body: JSONObject = JSONObject()) {
            if (paymentBusy) return
            paymentBusy = true
            scope.launch {
                try {
                    val response = withContext(Dispatchers.IO) {
                        runCatching { NativeSession.post(path, body) }.getOrNull()
                    }
                    if (response?.status == 401) {
                        goToLogin()
                        return@launch
                    }
                    val result = response?.let { DebtsModel.writeResult(it.status, it.json) }
                    if (result?.ok == true) {
                        onFlash(result.title.ifBlank { "وضعیت پرداخت به‌روز شد." })
                        onReload()
                    } else {
                        val message = DebtsModel.paymentFailureMessage(response?.status, result?.error)
                        Toast.makeText(this@DebtsActivity, message, Toast.LENGTH_LONG).show()
                        if (response?.status == 409 || response?.status == 404) onReload()
                    }
                } finally {
                    paymentBusy = false
                }
            }
        }

        fun loadPaymentHistory(debtId: Int) {
            if (histData[debtId] == PaymentHistory.Loading) return
            histData[debtId] = PaymentHistory.Loading
            scope.launch {
                val response = withContext(Dispatchers.IO) {
                    runCatching { NativeSession.request("GET", "/api/debts/$debtId/payments") }.getOrNull()
                }
                if (response?.status == 401) {
                    goToLogin()
                    return@launch
                }
                val rows = response?.takeIf { it.status == 200 }?.json?.optJSONArray("payments")
                histData[debtId] = if (rows == null) PaymentHistory.Failed else PaymentHistory.Ready(parsePayments(rows))
            }
        }

        LifecycleEventEffect(Lifecycle.Event.ON_PAUSE) { salaryShown = null; salaryBusy = false }
        LifecycleEventEffect(Lifecycle.Event.ON_STOP) { salaryShown = null; salaryBusy = false }
        DisposableEffect(salaryShown != null) {
            if (Build.VERSION.SDK_INT >= 33) setRecentsScreenshotEnabled(salaryShown == null)
            onDispose { if (Build.VERSION.SDK_INT >= 33) setRecentsScreenshotEnabled(true) }
        }

        fun revealSalary() {
            salaryBusy = true
            scope.launch {
                val r = withContext(Dispatchers.IO) { runCatching { NativeSession.request("GET", "/api/salary") }.getOrNull() }
                salaryBusy = false
                if (r?.status == 401) { goToLogin(); return@launch }
                if (r?.status == 200) {
                    val left = r.json.optString("left")
                    val sal = r.json.optString("salary").takeIf { it.isNotEmpty() }
                    salaryShown = SalaryShown(left, sal)
                }
            }
        }

        fun maskLabel(label: String): String = if (masked) MASK else label

        if (page.empty) {
            AppCard {
                Text("از کجا شروع کنم؟", style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
                Spacer(Modifier.height(8.dp))
                Text(
                    "وام یا قسطی که دارید را با مبلغ هر قسط و تاریخ قسط بعدی اضافه کنید، و پرداخت‌های ثابت هر ماه را در «هزینهٔ ماهانه».",
                    style = MaterialTheme.typography.bodyMedium,
                    color = DaraiitoTheme.extended.textMuted,
                )
                Spacer(Modifier.height(14.dp))
                PrimaryButton("افزودن وام یا قسط", onAddDebt, Modifier.fillMaxWidth(), icon = AppIcons.Edit)
                Spacer(Modifier.height(8.dp))
                SecondaryButton("افزودن هزینهٔ ماهانه", onAddExpense, Modifier.fillMaxWidth())
            }
            return
        }

        AppCard {
            Text("این ماه", style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
            Spacer(Modifier.height(10.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(Modifier.weight(1f)) {
                    SummaryTile(
                        "اقساط باقی‌مانده",
                        maskLabel(page.summary.installmentsLabel),
                        page.summary.installmentsOverdueLabel?.let { "شامل عقب‌افتاده: ${maskLabel(it)}" },
                    )
                }
                Box(Modifier.weight(1f)) {
                    SummaryTile("هزینهٔ ماهانه", maskLabel(page.summary.expensesLabel), null)
                }
            }
            Spacer(Modifier.height(10.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(Modifier.weight(1f)) {
                    SummaryTile("جمع بدهی مانده", maskLabel(page.summary.totalLabel), null)
                }
                Box(Modifier.weight(1f)) {
                    LeftSalaryTile(
                        salaryShown,
                        salaryBusy,
                        onReveal = {
                            if (salaryShown != null) salaryShown = null else revealSalary()
                        },
                    )
                }
            }
            if (page.expenses.isNotEmpty()) {
                Spacer(Modifier.height(10.dp))
                if (page.allExpensesPaid) {
                    Text(
                        "همهٔ هزینه‌های این ماه پرداخت شد ✓",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.primary,
                    )
                } else {
                    val unpaid = maskLabel(page.unpaidThisMonthLabel.orEmpty())
                    Text(
                        buildString {
                            append("هنوز پرداخت‌نشده این ماه: ")
                            append(unpaid)
                            append(" تومان")
                        },
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
            page.next?.let { next ->
                Spacer(Modifier.height(10.dp))
                NextStripRow(next, masked)
            }
            Spacer(Modifier.height(8.dp))
            Text(
                "مانده = حقوق − قسط‌ها − هزینهٔ ماهانه. حقوق فقط با دکمهٔ چشم نشان داده می‌شود.",
                style = MaterialTheme.typography.bodySmall,
                color = DaraiitoTheme.extended.textMuted,
            )
        }
        Spacer(Modifier.height(12.dp))

        DebtsSection(
            page,
            masked,
            histOpen,
            histData,
            paymentBusy,
            onAdd = onAddDebt,
            onEdit = onEditDebt,
            onDelete = onDeleteDebt,
            onPaid = { row ->
                submitPayment("/api/debts/${row.id}/paid", JSONObject().put("expect", "${row.monthsLeft}"))
            },
            onHistLoad = ::loadPaymentHistory,
            onUndoPay = { debtId, paymentId ->
                submitPayment("/api/debts/$debtId/unpaid", JSONObject().put("payment_id", "$paymentId"))
            },
        )
        Spacer(Modifier.height(12.dp))
        ExpensesSection(
            page,
            masked,
            paymentBusy,
            onAdd = onAddExpense,
            onEdit = onEditExpense,
            onDelete = onDeleteExpense,
            onPaid = { row -> submitPayment("/api/expenses/${row.id}/paid") },
            onUnpaid = { row -> submitPayment("/api/expenses/${row.id}/unpaid") },
        )
    }

    @Composable
    private fun SummaryTile(label: String, amount: String, sub: String?) {
        AppCard(padding = 12.dp) {
            Text(label, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
            Spacer(Modifier.height(4.dp))
            Text(
                amount,
                style = DaraiitoTheme.amount.large.copy(fontSize = 18.sp, textDirection = TextDirection.Ltr),
                color = MaterialTheme.colorScheme.onSurface,
            )
            Text("تومان", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
            sub?.let {
                Spacer(Modifier.height(4.dp))
                Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            }
        }
    }

    @Composable
    private fun LeftSalaryTile(shown: SalaryShown?, busy: Boolean, onReveal: () -> Unit) {
        AppCard(padding = 12.dp) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.Top) {
                Text("مانده از حقوق", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                IconButton(
                    onClick = onReveal,
                    modifier = Modifier.size(40.dp).semantics {
                        contentDescription = if (shown != null) "پنهان کردن مانده از حقوق" else "نمایش مانده از حقوق"
                    },
                ) {
                    Icon(
                        if (shown != null) AppIcons.EyeOff else AppIcons.Eye,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(22.dp),
                    )
                }
            }
            Text(
                shown?.left ?: MASK,
                style = DaraiitoTheme.amount.large.copy(fontSize = 18.sp, textDirection = TextDirection.Ltr),
            )
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("تومان", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                shown?.salary?.let { sal ->
                    Spacer(Modifier.width(6.dp))
                    Text("· حقوق $sal", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                }
            }
            if (busy) {
                Spacer(Modifier.height(4.dp))
                Text("…", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
            }
        }
    }

    @Composable
    private fun NextStripRow(next: NextStrip, masked: Boolean) {
        val amt = if (masked) MASK else next.amountLabel
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
                .background(MaterialTheme.colorScheme.surfaceContainerLow)
                .padding(horizontal = 12.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                "قسط بعدی: ${next.title}، ${next.dateLabel}، $amt تومان",
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.weight(1f),
            )
            Text(
                next.chip,
                style = MaterialTheme.typography.labelLarge,
                color = if (next.days < 0) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary,
            )
        }
        next.overdueLabel?.let {
            Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 4.dp))
        }
    }

    @Composable
    private fun DebtsSection(
        page: DebtsPage,
        masked: Boolean,
        histOpen: androidx.compose.runtime.snapshots.SnapshotStateMap<Int, Boolean>,
        histData: androidx.compose.runtime.snapshots.SnapshotStateMap<Int, PaymentHistory>,
        paymentBusy: Boolean,
        onAdd: () -> Unit,
        onEdit: (DebtRow) -> Unit,
        onDelete: (DebtRow) -> Unit,
        onPaid: (DebtRow) -> Unit,
        onHistLoad: (Int) -> Unit,
        onUndoPay: (Int, Int) -> Unit,
    ) {
        val active = page.debts.filter { it.active }
        val settled = page.debts.filter { !it.active }
        AppCard {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("وام و قسط", style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
                if (!page.emptyDebts) {
                    TextButton(onClick = onAdd, modifier = Modifier.heightIn(min = 44.dp)) {
                        Text("افزودن", style = MaterialTheme.typography.labelLarge)
                    }
                }
            }
            if (page.emptyDebts) {
                Spacer(Modifier.height(8.dp))
                Text("وام یا قسطی ثبت نشده است", style = MaterialTheme.typography.titleSmall)
                Spacer(Modifier.height(8.dp))
                Text(
                    "با ثبت مبلغ هر قسط و تاریخ قسط بعدی، جمع بدهی و قسط بعدی اینجا نشان داده می‌شود.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = DaraiitoTheme.extended.textMuted,
                )
                Spacer(Modifier.height(12.dp))
                PrimaryButton("افزودن وام یا قسط", onAdd, Modifier.fillMaxWidth(), icon = AppIcons.Edit)
            } else {
                Spacer(Modifier.height(6.dp))
                Text("به ترتیب نزدیک‌ترین قسط.", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                Spacer(Modifier.height(8.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("جمع اقساط این ماه", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        if (masked) "$MASK تومان" else "${page.summary.monthInstallmentsLabel} تومان",
                        style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Ltr),
                    )
                }
                Spacer(Modifier.height(10.dp))
                active.forEach { row ->
                    DebtItem(
                        row, masked, histOpen, histData, paymentBusy, onEdit, onDelete, onPaid, onHistLoad, onUndoPay,
                    )
                    Spacer(Modifier.height(8.dp))
                }
                if (settled.isNotEmpty()) {
                    Spacer(Modifier.height(8.dp))
                    Text("تسویه‌شده", style = MaterialTheme.typography.labelLarge, color = DaraiitoTheme.extended.textMuted)
                    Spacer(Modifier.height(8.dp))
                    settled.forEach { row ->
                        DebtItem(
                            row, masked, histOpen, histData, paymentBusy, onEdit, onDelete, onPaid, onHistLoad, onUndoPay,
                        )
                        Spacer(Modifier.height(8.dp))
                    }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("جمع بدهی مانده", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        if (masked) "$MASK تومان" else "${page.summary.totalLabel} تومان",
                        style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Ltr),
                    )
                }
            }
        }
    }

    @OptIn(ExperimentalLayoutApi::class)
    @Composable
    private fun DebtItem(
        row: DebtRow,
        masked: Boolean,
        histOpen: androidx.compose.runtime.snapshots.SnapshotStateMap<Int, Boolean>,
        histData: androidx.compose.runtime.snapshots.SnapshotStateMap<Int, PaymentHistory>,
        paymentBusy: Boolean,
        onEdit: (DebtRow) -> Unit,
        onDelete: (DebtRow) -> Unit,
        onPaid: (DebtRow) -> Unit,
        onHistLoad: (Int) -> Unit,
        onUndoPay: (Int, Int) -> Unit,
    ) {
        var menu by remember { mutableStateOf(false) }
        val expanded = histOpen[row.id] == true
        val history = histData[row.id]
        Column(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp))
                .background(MaterialTheme.colorScheme.surfaceContainerLow)
                .padding(12.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(row.title, style = MaterialTheme.typography.titleSmall)
                    Text(
                        if (row.active) "${row.monthsLabel} قسط مانده، تا ${row.endLabel}"
                        else "همهٔ قسط‌ها پرداخت شده",
                        style = MaterialTheme.typography.bodySmall,
                        color = DaraiitoTheme.extended.textMuted,
                    )
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(
                        if (masked) MASK else row.monthlyLabel,
                        style = MaterialTheme.typography.titleSmall.copy(textDirection = TextDirection.Ltr),
                    )
                    Text("تومان در ماه", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                }
                Box {
                    IconButton(onClick = { menu = true }, enabled = !paymentBusy, modifier = Modifier.size(48.dp)) {
                        Icon(AppIcons.More, contentDescription = "گزینه‌های ${row.title}", tint = DaraiitoTheme.extended.textMuted)
                    }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text("ویرایش") }, onClick = { menu = false; onEdit(row) })
                        if (row.active) {
                            DropdownMenuItem(
                                text = { Text("پرداخت شد، یک قسط کم کن") },
                                onClick = { menu = false; onPaid(row) },
                            )
                        }
                        DropdownMenuItem(
                            text = { Text("حذف", color = MaterialTheme.colorScheme.error) },
                            onClick = { menu = false; onDelete(row) },
                        )
                    }
                }
            }
            Spacer(Modifier.height(6.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                if (row.overdue && row.overdueLabel != null) {
                    Badge(row.overdueLabel, MaterialTheme.colorScheme.errorContainer, MaterialTheme.colorScheme.error)
                }
                row.badgeLabel?.let { Badge(it, MaterialTheme.colorScheme.secondaryContainer, MaterialTheme.colorScheme.onSecondaryContainer) }
                if (row.active) {
                    Text("قسط بعدی: ${row.nextShort}", style = MaterialTheme.typography.bodySmall)
                    Text(
                        "جمع مانده: ${if (masked) MASK else row.remainingLabel} تومان",
                        style = MaterialTheme.typography.bodySmall.copy(textDirection = TextDirection.Ltr),
                    )
                } else {
                    Badge("تسویه شد", MaterialTheme.colorScheme.primaryContainer, MaterialTheme.colorScheme.onPrimaryContainer)
                    Text("از جمع‌ها بیرون است", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                }
            }
            TextButton(
                onClick = {
                    val open = !(histOpen[row.id] == true)
                    histOpen[row.id] = open
                    if (open && (history == null || history == PaymentHistory.Failed)) onHistLoad(row.id)
                },
                modifier = Modifier.heightIn(min = 40.dp),
            ) {
                Text(if (expanded) "بستن سابقهٔ پرداخت" else "سابقهٔ پرداخت")
            }
            if (expanded) {
                when (history) {
                    null, PaymentHistory.Loading ->
                        Text("…", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                    PaymentHistory.Failed -> {
                        AlertBox(AlertKind.Error, "سابقهٔ پرداخت باز نشد.")
                        TextButton(onClick = { onHistLoad(row.id) }, modifier = Modifier.heightIn(min = 44.dp)) {
                            Text("تلاش دوباره")
                        }
                    }
                    is PaymentHistory.Ready -> if (history.payments.isEmpty()) {
                        Text("هنوز پرداختی ثبت نشده.", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                    } else history.payments.forEach { p ->
                        Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                            Column(Modifier.weight(1f)) {
                                Text(p.periodLabel, style = MaterialTheme.typography.bodyMedium)
                                Text(p.paidOnJalali, style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                            }
                            Text(
                                if (masked) MASK else p.amountLabel,
                                style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Ltr),
                            )
                            if (p.canUndo) {
                                TextButton(onClick = { onUndoPay(row.id, p.id) }, enabled = !paymentBusy, modifier = Modifier.heightIn(min = 44.dp)) {
                                    Text("بازگرداندن", style = MaterialTheme.typography.labelMedium)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    @Composable
    private fun ExpensesSection(
        page: DebtsPage,
        masked: Boolean,
        paymentBusy: Boolean,
        onAdd: () -> Unit,
        onEdit: (ExpenseRow) -> Unit,
        onDelete: (ExpenseRow) -> Unit,
        onPaid: (ExpenseRow) -> Unit,
        onUnpaid: (ExpenseRow) -> Unit,
    ) {
        AppCard {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("هزینهٔ ماهانه", style = MaterialTheme.typography.titleSmall, modifier = Modifier.semantics { heading() })
                if (!page.emptyExpenses) {
                    TextButton(onClick = onAdd, modifier = Modifier.heightIn(min = 44.dp)) {
                        Text("افزودن", style = MaterialTheme.typography.labelLarge)
                    }
                }
            }
            if (page.emptyExpenses) {
                Spacer(Modifier.height(8.dp))
                Text("هزینهٔ ماهانه‌ای ثبت نشده است", style = MaterialTheme.typography.titleSmall)
                Spacer(Modifier.height(8.dp))
                Text(
                    "اجاره، قبض یا هر پرداخت ثابت ماهانه را اضافه کنید تا «مانده از حقوق» درست حساب شود.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = DaraiitoTheme.extended.textMuted,
                )
                Spacer(Modifier.height(12.dp))
                PrimaryButton("افزودن هزینهٔ ماهانه", onAdd, Modifier.fillMaxWidth(), icon = AppIcons.Edit)
            } else {
                Spacer(Modifier.height(6.dp))
                Text(
                    "اجاره، قبض و پرداخت‌های تکراری؛ از مانده کم می‌شود، نه از دارایی.",
                    style = MaterialTheme.typography.bodySmall,
                    color = DaraiitoTheme.extended.textMuted,
                )
                Spacer(Modifier.height(10.dp))
                page.expenses.forEach { row ->
                    ExpenseItem(row, masked, paymentBusy, onEdit, onDelete, onPaid, onUnpaid)
                    Spacer(Modifier.height(8.dp))
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("جمع هزینهٔ ماهانه", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        if (masked) "$MASK تومان" else "${page.summary.expensesLabel} تومان",
                        style = MaterialTheme.typography.bodyMedium.copy(textDirection = TextDirection.Ltr),
                    )
                }
            }
        }
    }

    @Composable
    private fun ExpenseItem(
        row: ExpenseRow,
        masked: Boolean,
        paymentBusy: Boolean,
        onEdit: (ExpenseRow) -> Unit,
        onDelete: (ExpenseRow) -> Unit,
        onPaid: (ExpenseRow) -> Unit,
        onUnpaid: (ExpenseRow) -> Unit,
    ) {
        var menu by remember { mutableStateOf(false) }
        Column(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp))
                .background(MaterialTheme.colorScheme.surfaceContainerLow)
                .padding(start = 12.dp, top = 10.dp, bottom = 10.dp, end = 4.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(row.title, style = MaterialTheme.typography.titleSmall)
                    Text("روز ${row.dayLabel} هر ماه", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(
                        if (masked) MASK else row.amountLabel,
                        style = MaterialTheme.typography.titleSmall.copy(textDirection = TextDirection.Ltr),
                    )
                    Text("تومان", style = MaterialTheme.typography.bodySmall, color = DaraiitoTheme.extended.textMuted)
                }
                Box {
                    IconButton(onClick = { menu = true }, enabled = !paymentBusy, modifier = Modifier.size(48.dp)) {
                        Icon(AppIcons.More, contentDescription = "گزینه‌های ${row.title}", tint = DaraiitoTheme.extended.textMuted)
                    }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text("ویرایش") }, onClick = { menu = false; onEdit(row) })
                        if (row.paidThisMonth) {
                            DropdownMenuItem(text = { Text("پرداخت نشده") }, onClick = { menu = false; onUnpaid(row) })
                        }
                        DropdownMenuItem(
                            text = { Text("حذف", color = MaterialTheme.colorScheme.error) },
                            onClick = { menu = false; onDelete(row) },
                        )
                    }
                }
            }
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (row.paidThisMonth) {
                    Badge("این ماه پرداخت شد ✓", MaterialTheme.colorScheme.primaryContainer, MaterialTheme.colorScheme.onPrimaryContainer)
                    Text("نوبت بعدی: ${row.nextLabel}", style = MaterialTheme.typography.bodySmall)
                } else {
                    if (row.overdue) {
                        Badge("عقب‌افتاده", MaterialTheme.colorScheme.errorContainer, MaterialTheme.colorScheme.error)
                    } else {
                        Badge("پرداخت‌نشده", MaterialTheme.colorScheme.surfaceContainerHighest, MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Text("نوبت بعدی: ${row.nextLabel}", style = MaterialTheme.typography.bodySmall)
                    SecondaryButton("پرداخت شد", { onPaid(row) }, Modifier.heightIn(min = 44.dp), enabled = !paymentBusy)
                }
            }
        }
    }

    @Composable
    private fun Badge(text: String, bg: androidx.compose.ui.graphics.Color, fg: androidx.compose.ui.graphics.Color) {
        Text(
            text,
            style = MaterialTheme.typography.labelMedium,
            color = fg,
            modifier = Modifier.clip(RoundedCornerShape(999.dp)).background(bg).padding(horizontal = 10.dp, vertical = 4.dp),
        )
    }

    @OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
    @Composable
    private fun DebtSheet(
        form: DebtForm,
        reminderOptions: List<ReminderOption>,
        onDismiss: () -> Unit,
        onChange: (DebtForm) -> Unit,
        onSaved: (DebtWriteResult) -> Unit,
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
                Text(
                    if (editing) "ویرایش قسط" else "افزودن وام یا قسط",
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.semantics { heading() },
                )
                Spacer(Modifier.height(14.dp))
                banner?.let { AlertBox(AlertKind.Error, it); Spacer(Modifier.height(12.dp)) }
                LabeledField("عنوان", form.title, { onChange(form.copy(title = it.take(64))); fieldErrors = fieldErrors - "title" }, error = fieldErrors["title"])
                Spacer(Modifier.height(12.dp))
                AmountField(
                    "مبلغ هر قسط (تومان)",
                    form.monthly,
                    { onChange(form.copy(monthly = it)); fieldErrors = fieldErrors - "monthly_toman" },
                    error = fieldErrors["monthly_toman"],
                )
                Spacer(Modifier.height(12.dp))
                LabeledField(
                    "تعداد قسط مانده",
                    form.months,
                    { onChange(form.copy(months = it)); fieldErrors = fieldErrors - "months_left" },
                    error = fieldErrors["months_left"],
                    ltr = true,
                    keyboardType = KeyboardType.Number,
                )
                Spacer(Modifier.height(12.dp))
                Text("تاریخ قسط بعدی", style = MaterialTheme.typography.labelLarge)
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.weight(1f)) {
                        LabeledField("روز", form.dueDay, { onChange(form.copy(dueDay = it)); fieldErrors = fieldErrors - "due_day" }, error = fieldErrors["due_day"], ltr = true)
                    }
                    Box(Modifier.weight(1f)) {
                        LabeledField("ماه", form.dueMonth, { onChange(form.copy(dueMonth = it)); fieldErrors = fieldErrors - "due_month" }, error = fieldErrors["due_month"], ltr = true)
                    }
                    Box(Modifier.weight(1f)) {
                        LabeledField("سال", form.dueYear, { onChange(form.copy(dueYear = it)); fieldErrors = fieldErrors - "due_year" }, error = fieldErrors["due_year"], ltr = true)
                    }
                }
                Text(
                    "روزِ این تاریخ، روز قسط در هر ماه است.",
                    style = MaterialTheme.typography.bodySmall,
                    color = DaraiitoTheme.extended.textMuted,
                    modifier = Modifier.padding(top = 6.dp),
                )
                Spacer(Modifier.height(12.dp))
                Text("یادآوری قسط", style = MaterialTheme.typography.labelLarge)
                Spacer(Modifier.height(8.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    reminderOptions.forEach { opt ->
                        ReminderChip(opt, form.reminder == opt.value) { onChange(form.copy(reminder = opt.value)) }
                    }
                }
                fieldErrors["reminder_days_before"]?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 6.dp))
                }
                Spacer(Modifier.height(20.dp))
                ButtonPair({ mod -> SecondaryButton("انصراف", onDismiss, mod, enabled = !busy) }) { mod ->
                    PrimaryButton(
                        if (editing) "ذخیرهٔ تغییرات" else "افزودن قسط",
                        {
                            busy = true
                            banner = null
                            scope.launch {
                                val body = DebtsModel.debtBody(
                                    form.title, form.monthly, form.months,
                                    form.dueYear, form.dueMonth, form.dueDay, form.reminder,
                                )
                                val path = if (editing) "/api/debts/${form.id}" else "/api/debts"
                                val resp = withContext(Dispatchers.IO) { runCatching { NativeSession.post(path, body) }.getOrNull() }
                                busy = false
                                when {
                                    resp == null -> banner = "ذخیره نشد. اتصال را بررسی کنید."
                                    resp.status == 401 -> goToLogin()
                                    else -> {
                                        val result = DebtsModel.writeResult(resp.status, resp.json)
                                        if (result.ok) onSaved(result)
                                        else {
                                            fieldErrors = result.fields
                                            banner = result.error.ifEmpty { "ذخیره نشد" }
                                        }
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

    @OptIn(ExperimentalMaterial3Api::class)
    @Composable
    private fun ExpenseSheet(
        form: ExpenseForm,
        onDismiss: () -> Unit,
        onChange: (ExpenseForm) -> Unit,
        onSaved: (DebtWriteResult) -> Unit,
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
                Text(
                    if (editing) "ویرایش هزینهٔ ماهانه" else "افزودن هزینهٔ ماهانه",
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.semantics { heading() },
                )
                Spacer(Modifier.height(14.dp))
                banner?.let { AlertBox(AlertKind.Error, it); Spacer(Modifier.height(12.dp)) }
                LabeledField("عنوان", form.title, { onChange(form.copy(title = it.take(64))); fieldErrors = fieldErrors - "title" }, error = fieldErrors["title"])
                Spacer(Modifier.height(12.dp))
                AmountField(
                    "مبلغ (تومان)",
                    form.amount,
                    { onChange(form.copy(amount = it)); fieldErrors = fieldErrors - "amount_toman" },
                    error = fieldErrors["amount_toman"],
                )
                Spacer(Modifier.height(12.dp))
                LabeledField(
                    "روز پرداخت هر ماه",
                    form.dueDay,
                    { onChange(form.copy(dueDay = it)); fieldErrors = fieldErrors - "due_day" },
                    error = fieldErrors["due_day"],
                    ltr = true,
                    keyboardType = KeyboardType.Number,
                    hint = "مثلاً ۱ برای اول هر ماه",
                )
                Spacer(Modifier.height(20.dp))
                ButtonPair({ mod -> SecondaryButton("انصراف", onDismiss, mod, enabled = !busy) }) { mod ->
                    PrimaryButton(
                        if (editing) "ذخیرهٔ تغییرات" else "افزودن هزینه",
                        {
                            busy = true
                            banner = null
                            scope.launch {
                                val body = DebtsModel.expenseBody(form.title, form.amount, form.dueDay)
                                val path = if (editing) "/api/expenses/${form.id}" else "/api/expenses"
                                val resp = withContext(Dispatchers.IO) { runCatching { NativeSession.post(path, body) }.getOrNull() }
                                busy = false
                                when {
                                    resp == null -> banner = "ذخیره نشد. اتصال را بررسی کنید."
                                    resp.status == 401 -> goToLogin()
                                    else -> {
                                        val result = DebtsModel.writeResult(resp.status, resp.json)
                                        if (result.ok) onSaved(result)
                                        else {
                                            fieldErrors = result.fields
                                            banner = result.error.ifEmpty { "ذخیره نشد" }
                                        }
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
    private fun ReminderChip(opt: ReminderOption, selected: Boolean, onClick: () -> Unit) {
        val ext = DaraiitoTheme.extended
        Text(
            opt.label,
            style = MaterialTheme.typography.labelLarge,
            color = if (selected) ext.onAccentFill else MaterialTheme.colorScheme.onSurface,
            modifier = Modifier
                .clip(RoundedCornerShape(999.dp))
                .background(if (selected) ext.accentFill else MaterialTheme.colorScheme.surface)
                .border(1.dp, if (selected) ext.accentFill else MaterialTheme.colorScheme.outline, RoundedCornerShape(999.dp))
                .clickable(onClick = onClick)
                .padding(horizontal = 14.dp, vertical = 10.dp),
        )
    }

    private fun debtFormFor(row: DebtRow): DebtForm = DebtForm(
        id = row.id,
        title = row.title,
        monthly = row.monthly,
        months = "${row.monthsLeft}",
        dueYear = row.due.getOrElse(0) { 0 }.let { if (it > 0) "$it" else "" },
        dueMonth = row.due.getOrElse(1) { 0 }.let { if (it > 0) "$it" else "" },
        dueDay = row.due.getOrElse(2) { 0 }.let { if (it > 0) "$it" else "" },
        reminder = "${row.reminderDaysBefore}",
    )

    private fun expenseFormFor(row: ExpenseRow): ExpenseForm = ExpenseForm(
        id = row.id,
        title = row.title,
        amount = row.amount,
        dueDay = "${row.dueDay}",
    )

    private fun parsePayments(arr: JSONArray): List<PaymentItem> {
        return (0 until arr.length()).mapNotNull { i ->
            val o = arr.optJSONObject(i) ?: return@mapNotNull null
            PaymentItem(
                id = o.optInt("id"),
                periodLabel = o.optString("period_label"),
                amountLabel = o.optString("amount_label"),
                paidOnJalali = o.optString("paid_on_jalali"),
                canUndo = o.optBoolean("can_undo"),
            )
        }
    }

    private fun onNav(key: String) {
        when (key) {
            "debts" -> Unit
            "home" -> {
                startActivity(Intent(this, HomeActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
                finish()
            }
            "spending" -> if (BuildConfig.NATIVE_SPENDS) {
                startActivity(Intent(this, SpendsActivity::class.java))
                finish()
            } else openWeb(WebNav.ITEMS.first { it.key == "spending" }.href)
            "assets" -> if (BuildConfig.NATIVE_ASSETS) {
                startActivity(Intent(this, AssetsActivity::class.java))
                finish()
            } else openWeb(WebNav.ITEMS.first { it.key == "assets" }.href)
            "settings" -> if (BuildConfig.NATIVE_SETTINGS) {
                startActivity(Intent(this, SettingsActivity::class.java))
                finish()
            } else openWeb(WebNav.ITEMS.first { it.key == "settings" }.href)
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
        const val EXTRA_OPEN_ADD_DEBT = "app.myinventory.DEBTS_OPEN_ADD_DEBT"
        const val EXTRA_OPEN_ADD_EXPENSE = "app.myinventory.DEBTS_OPEN_ADD_EXPENSE"
    }
}