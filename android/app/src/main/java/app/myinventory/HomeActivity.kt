package app.myinventory

import android.content.Intent
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.CountDownTimer
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.util.Log
import android.util.TypedValue
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.addCallback
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.edit
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import app.myinventory.assets.assetIcon
import app.myinventory.assets.AssetDetailChartModel
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import kotlin.concurrent.thread

/**
 * Phase 4 launcher: native login (step a/b) and native home with a 5-item bottom nav. The other tabs open
 * MainActivity (WebView) on the same cookie session. Screenshots are allowed (no FLAG_SECURE since 12.0.1).
 */
class HomeActivity : AppCompatActivity() {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var root: FrameLayout
    private lateinit var scroll: ScrollView
    private lateinit var content: LinearLayout
    private lateinit var nav: LinearLayout
    private lateinit var c: Palette
    private lateinit var cache: HomeCache
    private var regular: Typeface? = null
    private var bold: Typeface? = null
    private var medium: Typeface? = null
    private var createdAt = 0L
    private var screen = Screen.LOGIN
    private var step = "a"
    private var typedUsername = ""
    private var lock: CountDownTimer? = null
    private var lockEndAt = 0L
    private var submitView: View? = null
    private var imeOpen = false

    /** With the keyboard open on login, keep «ادامه» plus 16dp in view above it. */
    private fun keepSubmitVisible() {
        val sub = submitView ?: return
        if (screen != Screen.LOGIN || !imeOpen || !sub.isAttachedToWindow) return
        val y = KeyboardScroll.target(scroll.paddingTop + sub.bottom, dp(16), scroll.height, scroll.paddingBottom)
        if (y > scroll.scrollY) scroll.smoothScrollTo(0, y)
    }
    private var busy = false
    private var lastHome: JSONObject? = null
    private var lastSavedAt = 0L
    private var homeLoadedOnline = false
    private var refreshHomeOnResume = false
    private var homeRequestId = 0
    private var resumed = false
    private val updateNotifier by lazy { UpdateNotifier(this) }
    private var refreshing = false
    /** Page a notification tap asked for; opened once signed in (now or after login). */
    private var pendingTarget: String? = null

    enum class Screen { LOGIN, HOME }


    data class Palette(
        val bg: Int, val surface: Int, val surface2: Int, val text: Int, val muted: Int,
        val accent: Int, val onAccent: Int, val danger: Int, val warn: Int, val dark: Boolean,
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        createdAt = SystemClock.uptimeMillis()
        installSplashScreen()
        super.onCreate(savedInstanceState)
        savedInstanceState?.let {
            typedUsername = it.getString("typed_username", "")
            step = it.getString("step", "a")
            lockEndAt = it.getLong("lock_end_at", 0L)
            pendingTarget = it.getString("pending_target")
        }
        if (savedInstanceState == null) pendingTarget = NotificationTarget.safePath(intent?.getStringExtra(NotificationTarget.EXTRA))
        WindowCompat.setDecorFitsSystemWindows(window, false)
        window.statusBarColor = Color.TRANSPARENT
        window.navigationBarColor = Color.TRANSPARENT
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        val dark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !dark
            isAppearanceLightNavigationBars = !dark
        }
        c = if (dark) Palette(0xFF050608.toInt(), 0xFF11131A.toInt(), 0xFF191B22.toInt(), 0xFFF4F6FB.toInt(),
            0xFFA7AEC0.toInt(), 0xFF3EE0B8.toInt(), 0xFF04120E.toInt(), 0xFFFF8A7A.toInt(), 0xFFF5B942.toInt(), true)
        else Palette(0xFFEEF1F8.toInt(), 0xFFFFFFFF.toInt(), 0xFFF5F6F9.toInt(), 0xFF0F1219.toInt(),
            0xFF4B5468.toInt(), 0xFF08735A.toInt(), 0xFFFFFFFF.toInt(), 0xFFB42318.toInt(), 0xFF8A4A05.toInt(), false)
        regular = runCatching { resources.getFont(R.font.vazirmatn) }.getOrNull()
        bold = runCatching { resources.getFont(R.font.vazirmatn_bold) }.getOrNull()
        medium = runCatching { resources.getFont(R.font.vazirmatn_medium) }.getOrNull()
        cache = HomeCache(this)
        getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE).edit { putString(MainActivity.KEY_URL, NativeSession.BASE) }

        root = FrameLayout(this).apply { setBackgroundColor(c.bg); layoutDirection = View.LAYOUT_DIRECTION_RTL }
        scroll = ScrollView(this).apply { isFillViewport = true }
        content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(8), dp(16), dp(24)) }
        scroll.addView(content)
        nav = buildNav()
        root.addView(scroll, FrameLayout.LayoutParams(-1, -1))
        root.addView(nav, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM))
        setContentView(root)
        ViewCompat.setOnApplyWindowInsetsListener(root) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
            nav.setPadding(maxOf(dp(4), bars.left), 0, maxOf(dp(4), bars.right), bars.bottom)
            val bottom = if (screen == Screen.HOME) dp(WebNav.HEIGHT_DP) + bars.bottom else maxOf(ime.bottom, bars.bottom)
            scroll.setPadding(0, bars.top, 0, bottom)
            imeOpen = ime.bottom > 0
            scroll.post { keepSubmitVisible() }
            scroll.postDelayed({ keepSubmitVisible() }, 250)
            insets
        }

        // The padding change above re-lays out the scroll view; scroll after that layout, not before it.
        scroll.addOnLayoutChangeListener { _, _, t, _, b, _, ot, _, ob -> if (b - t != ob - ot) keepSubmitVisible() }

        onBackPressedDispatcher.addCallback(this) {
            if (screen == Screen.LOGIN && step == "b") {
                step = "a"; showLogin()
            } else {
                isEnabled = false; onBackPressedDispatcher.onBackPressed()
            }
        }

        if (NativeSession.signedIn()) showHome() else showLogin()
        openPendingTarget()
        Log.i(StartupGate.TAG, "native ${screen.name.lowercase()} +${SystemClock.uptimeMillis() - createdAt}ms")
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        // A web logout (settings tab) clears the shared cookies: drop the native copy too.
        if (screen == Screen.HOME && !NativeSession.signedIn()) signOutLocal()
        else if (NativeSession.signedIn()) {
            SmsReceiver.flushQueued(this)
            PushRegistrar.registerFcmToken(this)
            if (refreshHomeOnResume && screen == Screen.HOME) {
                lastHome?.let { renderHome(it, lastSavedAt, fromCache = !homeLoadedOnline) }
                fetchHome()
            }
            updateNotifier.onHomeVisible()
        }
        refreshHomeOnResume = false
    }

    override fun onPause() {
        refreshHomeOnResume = screen == Screen.HOME
        resumed = false
        updateNotifier.hide()
        super.onPause()
    }

    fun canShowUpdateSheet(): Boolean =
        resumed && !isFinishing && !isDestroyed && screen == Screen.HOME && homeLoadedOnline && NativeSession.signedIn()

    fun setPageHiddenFromAccessibility(hidden: Boolean) {
        root.importantForAccessibility = if (hidden) {
            View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
        } else {
            View.IMPORTANT_FOR_ACCESSIBILITY_AUTO
        }
    }

    override fun onDestroy() {
        lock?.cancel()
        super.onDestroy()
    }

    // ---------- small view helpers ----------
    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun text(s: String, size: Float = 15f, color: Int = c.text, isBold: Boolean = false): TextView =
        TextView(this).apply {
            text = s; setTextColor(color); setTextSize(TypedValue.COMPLEX_UNIT_SP, size)
            typeface = if (isBold) bold else regular
            textDirection = View.TEXT_DIRECTION_ANY_RTL
        }

    private fun bg(color: Int, radius: Int = 16, stroke: Int = 0): GradientDrawable = GradientDrawable().apply {
        setColor(color); cornerRadius = dp(radius).toFloat(); if (stroke != 0) setStroke(dp(1), stroke)
    }

    private fun lp(top: Int = 0): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(top) }

    private fun card(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = bg(c.surface, 20, if (c.dark) 0xFF282B33.toInt() else 0xFFE4E6ED.toInt())
        setPadding(dp(16), dp(16), dp(16), dp(16))
    }

    private fun primary(label: String): Button = Button(this).apply {
        text = label; isAllCaps = false; setTextColor(c.onAccent); typeface = bold
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f); background = bg(c.accent, 12); minHeight = dp(52)
        stateListAnimator = null
    }

    private fun ghost(label: String): Button = Button(this).apply {
        text = label; isAllCaps = false; setTextColor(c.accent); typeface = bold
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f); background = bg(Color.TRANSPARENT, 12, c.accent); minHeight = dp(48)
        stateListAnimator = null
    }

    private fun alert(title: String, sub: String, kind: String): LinearLayout {
        val col = if (kind == "warn") c.warn else c.danger
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = bg(c.surface, 12, col); setPadding(dp(14), dp(12), dp(14), dp(12))
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_ASSERTIVE
            isFocusable = true
            defaultFocusHighlightEnabled = false
            addView(text(title, 15f, col, true))
            if (sub.isNotEmpty()) addView(text(sub, 14f, c.text), lp(4))
        }
    }

    private fun field(label: String, hint: String, password: Boolean, autofill: String): Pair<LinearLayout, EditText> {
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        box.addView(text(label, 14f, c.text, true))
        val row = FrameLayout(this)
        val edit = EditText(this).apply {
            setTextColor(c.text); setHintTextColor(c.muted); typeface = regular
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f); background = bg(c.surface, 12, c.muted)
            setPadding(if (password) dp(56) else dp(14), 0, dp(14), 0); minHeight = dp(52)
            textDirection = View.TEXT_DIRECTION_LTR; layoutDirection = View.LAYOUT_DIRECTION_LTR
            gravity = Gravity.CENTER_VERTICAL or Gravity.START
            inputType = if (password) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            else InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            setAutofillHints(autofill)
            importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_YES
            contentDescription = label
        }
        row.addView(edit, FrameLayout.LayoutParams(-1, dp(52)))
        if (password) {
            val toggle = text("نمایش", 13f, c.accent, true).apply {
                gravity = Gravity.CENTER; minWidth = dp(48); minHeight = dp(48)
                contentDescription = "نمایش رمز"
                setOnClickListener {
                    val hidden = edit.inputType and InputType.TYPE_TEXT_VARIATION_PASSWORD == InputType.TYPE_TEXT_VARIATION_PASSWORD
                    edit.inputType = InputType.TYPE_CLASS_TEXT or
                        if (hidden) InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD else InputType.TYPE_TEXT_VARIATION_PASSWORD
                    edit.typeface = regular; edit.setSelection(edit.text.length)
                    text = if (hidden) "پنهان" else "نمایش"
                    contentDescription = if (hidden) "پنهان کردن رمز" else "نمایش رمز"
                }
            }
            row.addView(toggle, FrameLayout.LayoutParams(dp(56), dp(52), Gravity.END or Gravity.CENTER_VERTICAL))
        }
        box.addView(row, lp(6))
        val help = text(hint, 13f, c.muted)
        help.tag = "help"
        box.addView(help, lp(4))
        return box to edit
    }

    private fun logo(): ImageView = ImageView(this).apply {
        setImageResource(R.drawable.ic_launcher_foreground)
        contentDescription = "دارایی‌تو"
        background = bg(c.accent, 10)
    }

    // ---------- login ----------
    private fun showLogin(error: JSONObject? = null, offline: Boolean = false) {
        screen = Screen.LOGIN
        nav.visibility = View.GONE
        content.removeAllViews()
        lock?.cancel()
        val top = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        top.addView(logo(), LinearLayout.LayoutParams(dp(28), dp(28)))
        top.addView(text("دارایی‌تو", 17f, c.text, true).apply { setPadding(dp(8), 0, dp(8), 0) })
        content.addView(top, lp(8))
        if (offline) { showOffline(); return }
        if (step == "b") { showStepB(error); return }

        content.addView(text("ورود یا ساخت حساب", 24f, c.text, true).apply { isFocusable = true }, lp(28))
        content.addView(text("اگر حساب دارید وارد می‌شوید. اگر ندارید، در قدم بعد یکی می‌سازیم.", 15f, c.muted), lp(6))
        val result = error?.optString("result").orEmpty()
        var alertView: View? = null
        if (result == "wrong" || result == "locked" || result == "expired" || result == "taken") {
            alertView = alert(error!!.optString("message"), error.optString("sub"), if (result == "locked") "warn" else "danger")
            content.addView(alertView, lp(16))
        }
        val (uBox, user) = field("نام کاربری", "۳ تا ۳۲ حرف انگلیسی یا عدد، بدون فاصله", false, View.AUTOFILL_HINT_USERNAME)
        val (pBox, pass) = field("رمز", "دست‌کم ۸ حرف", true, View.AUTOFILL_HINT_PASSWORD)
        user.setText(typedUsername)
        user.imeOptions = EditorInfo.IME_ACTION_NEXT
        pass.imeOptions = EditorInfo.IME_ACTION_DONE
        content.addView(uBox, lp(18))
        content.addView(pBox, lp(14))
        val uHelp = uBox.findViewWithTag<TextView>("help")
        val pHelp = pBox.findViewWithTag<TextView>("help")
        when (result) {
            "badname" -> { uHelp.text = error!!.optString("message"); uHelp.setTextColor(c.danger); user.background = bg(c.surface, 12, c.danger) }
            "shortpw" -> { pHelp.text = error!!.optString("message"); pHelp.setTextColor(c.danger); pass.background = bg(c.surface, 12, c.danger) }
            "wrong" -> pass.background = bg(c.surface, 12, c.danger)
        }
        val warn = text("صفحه‌کلید فارسی است. رمز را با صفحه‌کلید انگلیسی بنویسید.", 13f, c.warn).apply { visibility = View.GONE }
        content.addView(warn, lp(4))
        pass.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, d: Int) = Unit
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, d: Int) = Unit
            override fun afterTextChanged(s: Editable?) {
                warn.visibility = if (Fa.hasPersianLetter(s?.toString().orEmpty())) View.VISIBLE else View.GONE
            }
        })
        val submit = primary("ادامه")
        submitView = submit
        content.addView(submit, lp(20))
        val spinner = ProgressBar(this).apply { visibility = View.GONE }
        content.addView(spinner, LinearLayout.LayoutParams(dp(28), dp(28)).apply { gravity = Gravity.CENTER_HORIZONTAL; topMargin = dp(8) })
        content.addView(text("رمزتان را فراموش کردید؟ مدیر سایت می‌تواند آن را بازنشانی کند.", 13f, c.muted), lp(18))

        val go = {
            if (!busy && submit.isEnabled) {
                typedUsername = user.text.toString()
                busy = true
                submit.text = "در حال بررسی…"; submit.isEnabled = false
                user.isEnabled = false; pass.isEnabled = false; spinner.visibility = View.VISIBLE
                ViewCompat.setStateDescription(submit, "در حال بررسی")
                val body = JSONObject().put("username", typedUsername).put("password", pass.text.toString())
                thread { val r = call { NativeSession.post("/api/auth/continue", body) }; main.post { busy = false; onAuth(r) } }
            }
        }
        submit.setOnClickListener { go() }
        // One Enter on the username can reach the password field as a second action (key UP or
        // an IME action); ignore password actions for a moment after moving focus there.
        var movedAt = 0L
        val next = { movedAt = SystemClock.uptimeMillis(); pass.requestFocus() }
        user.setOnEditorActionListener { _, id, ev ->
            when {
                ev != null && ev.keyCode == KeyEvent.KEYCODE_ENTER -> { if (ev.action == KeyEvent.ACTION_DOWN) next(); true }
                id == EditorInfo.IME_ACTION_NEXT -> { next(); true }
                else -> false
            }
        }
        pass.setOnEditorActionListener { _, id, ev ->
            val fresh = SystemClock.uptimeMillis() - movedAt < 400
            when {
                ev != null && ev.keyCode == KeyEvent.KEYCODE_ENTER -> { if (ev.action == KeyEvent.ACTION_DOWN && !fresh) go(); true }
                id == EditorInfo.IME_ACTION_DONE -> { if (!fresh) go(); true }
                else -> false
            }
        }
        val lockLeft = ((lockEndAt - SystemClock.elapsedRealtime()) / 1000).toInt()
        if (result == "locked") startLock(submit, error!!.optInt("retry_after"))
        else if (lockLeft > 0) startLock(submit, lockLeft)
        when {
            result == "wrong" && alertView != null -> {
                // Announce the alert first, then put focus in the cleared password field.
                alertView.announceForAccessibility(error!!.optString("message") + " " + error.optString("sub"))
                pass.post { pass.requestFocus() }
            }
            alertView != null -> alertView.post { alertView.requestFocus(); alertView.sendAccessibilityEvent(android.view.accessibility.AccessibilityEvent.TYPE_VIEW_FOCUSED) }
            result == "badname" || typedUsername.isEmpty() -> user.requestFocus()
            else -> pass.requestFocus()
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("typed_username", typedUsername)
        outState.putString("step", step)
        outState.putLong("lock_end_at", lockEndAt)
        outState.putString("pending_target", pendingTarget)
    }

    /** A notification tap while the app is open (singleTop + clearTop): the WebView pages above were closed. */
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val path = NotificationTarget.safePath(intent.getStringExtra(NotificationTarget.EXTRA)) ?: return
        pendingTarget = path
        if (!NativeSession.signedIn() && screen == Screen.HOME) signOutLocal()
        openPendingTarget()
    }

    private fun openPendingTarget() {
        val path = pendingTarget
        when (NotificationTarget.action(path, NativeSession.signedIn())) {
            NotificationTarget.Action.OPEN -> {
                pendingTarget = null
                intent?.removeExtra(NotificationTarget.EXTRA)
                openPath(path!!)
            }
            NotificationTarget.Action.AFTER_LOGIN, NotificationTarget.Action.NONE -> Unit
        }
    }

    private fun startLock(button: Button, seconds: Int) {
        lockEndAt = SystemClock.elapsedRealtime() + seconds * 1000L
        val label = if (button.isEnabled) button.text.toString() else "ادامه"
        button.isEnabled = false
        // Disabled look without alpha: muted text on surface2 keeps the countdown at 4.5:1 or better.
        button.background = bg(c.surface2, 12); button.setTextColor(c.muted)
        button.text = Fa.lockedButton(seconds)
        lock = object : CountDownTimer(seconds * 1000L, 1000L) {
            override fun onTick(left: Long) { button.text = Fa.lockedButton((left / 1000).toInt()) }
            override fun onFinish() {
                button.isEnabled = true; button.background = bg(c.accent, 12); button.setTextColor(c.onAccent); button.text = label
            }
        }.start()
    }

    private fun showStepB(error: JSONObject?) {
        content.addView(text("حساب تازه بسازیم؟", 24f, c.text, true), lp(28))
        content.addView(text("حسابی با نام $typedUsername نداریم. اگر اشتباه تایپی است، «تغییر» را بزنید. اگر نه، رمز را یک بار دیگر بنویسید.", 15f, c.muted), lp(6))
        val result = error?.optString("result").orEmpty()
        if (result == "mismatch" || result == "signuplimit") {
            content.addView(alert(error!!.optString("message"), error.optString("sub"), if (result == "signuplimit") "warn" else "danger"), lp(16))
        }
        val (cBox, confirm) = field("تکرار رمز عبور", "همان رمزی که در قدم قبل نوشتید", true, View.AUTOFILL_HINT_PASSWORD)
        confirm.setAutofillHints("newPassword")
        confirm.imeOptions = EditorInfo.IME_ACTION_DONE
        content.addView(cBox, lp(18))
        val create = primary("ساخت حساب")
        content.addView(create, lp(20))
        val back = ghost("برگشت")
        content.addView(back, lp(10))
        back.setOnClickListener { step = "a"; showLogin() }
        val go = {
            if (!busy) {
                busy = true; create.isEnabled = false; create.text = "در حال بررسی…"
                val body = JSONObject().put("password_confirm", confirm.text.toString())
                thread { val r = call { NativeSession.post("/api/auth/create", body) }; main.post { busy = false; onAuth(r) } }
            }
        }
        create.setOnClickListener { go() }
        confirm.setOnEditorActionListener { _, id, _ -> if (id == EditorInfo.IME_ACTION_DONE) { go(); true } else false }
        if (result == "signuplimit") startLock(create, error!!.optInt("retry_after"))
        confirm.requestFocus()
    }

    private fun showOffline() {
        content.addView(text("اتصال برقرار نشد", 24f, c.text, true), lp(28))
        val a = alert("اتصال به سرور برقرار نشد.", "اینترنت گوشی را بررسی کنید.", "danger")
        content.addView(a, lp(16))
        content.addView(text("نشانی سرور: daraiito.ir", 13f, c.muted).apply { textDirection = View.TEXT_DIRECTION_RTL }, lp(10))
        val retry = primary("تلاش دوباره")
        content.addView(retry, lp(20))
        content.addView(text("چیزی که نوشته بودید سر جایش می‌ماند.", 13f, c.muted), lp(10))
        retry.setOnClickListener {
            retry.isEnabled = false
            thread {
                val ok = call { NativeSession.request("GET", "/health") }?.status == 200
                main.post { if (ok) showLogin() else { retry.isEnabled = true } }
            }
        }
        a.post { a.requestFocus() }
    }

    private fun <T> call(block: () -> T): T? = try { block() } catch (e: IOException) { null }

    private fun onAuth(r: NativeSession.Response?) {
        if (r == null) { showLogin(offline = true); return }
        val res = r.json
        when (res.optString("result")) {
            "ok" -> {
                step = "a"
                getSystemService(android.view.autofill.AutofillManager::class.java)?.commit()
                SmsReceiver.rememberUser(this, res.optString("username"))
                showHome()
                SmsReceiver.flushQueued(this)
                openPendingTarget()
            }
            "stepb" -> { step = "b"; showLogin() }
            "expired", "taken" -> { step = "a"; typedUsername = res.optString("username", typedUsername); showLogin(res) }
            "" -> showLogin(offline = true)
            else -> showLogin(res)
        }
    }

    // ---------- home ----------
    private fun cacheKey(): String? = HomeCache.key(BuildConfig.VERSION_CODE, NativeSession.cookie(NativeSession.PAGE_KEY))

    private fun showHome() {
        screen = Screen.HOME
        nav.visibility = View.VISIBLE
        root.requestApplyInsets()
        val cached = cache.read(cacheKey())
        if (cached != null) {
            lastHome = cached.first; lastSavedAt = cached.second
            renderHome(cached.first, cached.second, fromCache = true)
        } else {
            // No cache: show skeleton immediately (avoid a blank home for up to 1s).
            renderSkeleton()
        }
        fetchHome()
        // A6: no general WebView shell — skip prewarm (admin/force-web is rare).
        if (!BuildConfig.WEBVIEW_ADMIN_ONLY) {
            // Creating a WebView blocks the main thread for a few hundred ms: wait until the home
            // frame is up so the prewarm never delays it.
            main.postDelayed({ if (screen == Screen.HOME && !isFinishing) WebPrewarm.start(this) }, PREWARM_DELAY_MS)
        }
    }

    private fun fetchHome() {
        val requestId = ++homeRequestId
        thread {
            val r = call { NativeSession.request("GET", "/api/home") }
            main.post {
                if (screen != Screen.HOME || requestId != homeRequestId || isFinishing || isDestroyed) return@post
                when {
                    r == null -> if (lastHome == null) renderHomeError() else renderHome(lastHome!!, lastSavedAt, fromCache = true, offline = true)
                    r.status == 401 -> signOutLocal()
                    r.status == 200 -> {
                        val now = System.currentTimeMillis()
                        cache.write(cacheKey(), r.json, now)
                        lastHome = r.json; lastSavedAt = now; homeLoadedOnline = true
                        renderHome(r.json, now, fromCache = false)
                        updateNotifier.onHomeVisible()
                        Log.i(StartupGate.TAG, "native home fresh +${SystemClock.uptimeMillis() - createdAt}ms")
                    }
                    else -> if (lastHome == null) renderHomeError() else renderHome(lastHome!!, lastSavedAt, fromCache = true, offline = true)
                }
            }
        }
    }

    /** Server fetches market prices now (5-minute cooldown), then the home is read again with the new values. */
    private fun refreshPrices(button: Button) {
        if (refreshing) return
        refreshing = true
        button.isEnabled = false
        button.text = PriceRefresh.BUSY_LABEL
        thread {
            val r = call { NativeSession.post(PriceRefresh.PATH, JSONObject(), PriceRefresh.TIMEOUT_MS) }
            main.post {
                refreshing = false
                if (isFinishing || screen != Screen.HOME) return@post
                val outcome = PriceRefresh.outcome(r?.status, r?.json)
                if (outcome.next == PriceRefresh.Next.SIGN_OUT) { signOutLocal(); return@post }
                if (outcome.message.isNotEmpty()) Toast.makeText(this, outcome.message, Toast.LENGTH_LONG).show()
                fetchHome()
            }
        }
    }

    private fun signOutLocal() {
        updateNotifier.hide()
        cache.clear()
        lastHome = null
        homeLoadedOnline = false
        NativeSession.clearLocal()
        WebPrewarm.stop()
        step = "a"
        showLogin()
    }

    private fun masked(): Boolean = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE).getBoolean(KEY_MASK, MASK_DEFAULT)

    private fun topBar(): LinearLayout {
        val bar = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; minimumHeight = dp(62) }
        bar.addView(ImageView(this).apply {
            setImageResource(R.drawable.daraiito_web_mark)
            setColorFilter(if (c.dark) 0xFF3EE0B8.toInt() else 0xFF08735A.toInt())
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }, LinearLayout.LayoutParams(dp(28), dp(28)))
        bar.addView(text("دارایی‌تو", 16f, c.text, true).apply { setPadding(dp(8), 0, dp(8), 0) })
        return bar
    }

    private fun renderSkeleton() {
        content.removeAllViews()
        content.addView(topBar())
        content.contentDescription = "در حال بارگذاری"
        for (h in listOf(150, 90, 90, 220)) {
            content.addView(View(this).apply { background = bg(c.surface2) }, LinearLayout.LayoutParams(-1, dp(h)).apply { topMargin = dp(12) })
        }
    }

    private fun renderHomeError() {
        content.removeAllViews()
        content.addView(topBar())
        val a = alert("خانه باز نشد.", "اتصال به سرور برقرار نشد. اینترنت را بررسی کنید و دوباره امتحان کنید.", "danger")
        content.addView(a, lp(16))
        content.addView(primary("تلاش دوباره").apply { setOnClickListener { fetchHome() } }, lp(16))
    }

    private fun value(label: String, size: Float, isBold: Boolean = true): TextView {
        val m = masked()
        return text(if (m) "••••••" else label, size, c.text, isBold).apply {
            textDirection = View.TEXT_DIRECTION_LTR
            textAlignment = View.TEXT_ALIGNMENT_VIEW_START
            contentDescription = if (m) "پنهان" else label
        }
    }

    private fun chipView(chip: JSONObject?): TextView {
        val kind = chip?.optString("kind").orEmpty()
        val col = when (kind) { "up" -> c.accent; "down" -> c.danger; else -> c.muted }
        return text(chip?.optString("label") ?: "—", 13f, col, true).apply {
            background = bg(c.surface2, 999); setPadding(dp(10), dp(4), dp(10), dp(4))
        }
    }

    private fun points(arr: JSONArray?): List<Double> = arr?.let { a -> (0 until a.length()).map { a.optDouble(it) } } ?: emptyList()

    private fun renderHome(d: JSONObject, savedAt: Long, fromCache: Boolean, offline: Boolean = false) {
        content.removeAllViews()
        content.contentDescription = null
        content.addView(topBar())
        if (offline) {
            content.addView(alert("آفلاین هستید.", "آخرین مبلغ‌های ذخیره‌شده، ${Fa.ago(System.currentTimeMillis() - savedAt)}", "warn"), lp(8))
        }
        if (d.optBoolean("empty")) { renderWelcome(); return }
        val m = masked()
        // hero
        val hero = card()
        hero.background = GradientDrawable(
            GradientDrawable.Orientation.TR_BL,
            intArrayOf(if (c.dark) 0xFF13302E.toInt() else 0xFFE2F3EF.toInt(), c.surface),
        ).apply {
            cornerRadius = dp(20).toFloat()
            setStroke(dp(1), if (c.dark) 0xFF294442.toInt() else 0xFFC7E9E0.toInt())
        }
        val heroHeader = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        val heroLabels = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        heroLabels.addView(text("خالص دارایی", 16f, c.text, true))
        heroLabels.addView(text("دارایی منهای بدهی", 13f, c.muted))
        heroHeader.addView(heroLabels, LinearLayout.LayoutParams(0, -2, 1f))
        heroHeader.addView(ghost(if (m) "نمایش" else "پنهان کردن").apply {
            contentDescription = "نمایش یا پنهان کردن خالص دارایی"
            ViewCompat.setStateDescription(this, if (m) "پنهان" else "نمایان")
            setPadding(dp(10), 0, dp(10), 0)
            setOnClickListener {
                getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE).edit { putBoolean(KEY_MASK, !m) }
                lastHome?.let { renderHome(it, lastSavedAt, fromCache = !homeLoadedOnline, offline = offline) }
            }
        }, LinearLayout.LayoutParams(-2, dp(48)))
        hero.addView(heroHeader)
        val net = d.optJSONObject("net")?.optJSONObject("big")
        val netRow = LinearLayout(this).apply { gravity = Gravity.BOTTOM }
        netRow.addView(value(net?.optString("label").orEmpty(), 32f).apply {
            if (!m) contentDescription = d.optJSONObject("net")?.optString("label").orEmpty() + " تومان"
            setAutoSizeTextTypeUniformWithConfiguration(16, 32, 1, TypedValue.COMPLEX_UNIT_SP)
            maxLines = 1
        }, LinearLayout.LayoutParams(0, -2, 1f))
        netRow.addView(text(" " + MaskRules.netUnit(m, net?.optString("unit")), 14f, c.muted))
        hero.addView(netRow, lp(8))
        val chips = LinearLayout(this)
        val changes = if (m) JSONArray() else d.optJSONArray("changes") ?: JSONArray()
        for (i in 0 until changes.length()) {
            val w = changes.getJSONObject(i)
            chips.addView(text(w.optString("period"), 12f, c.muted).apply { setPadding(0, 0, dp(4), 0) })
            chips.addView(chipView(w), LinearLayout.LayoutParams(-2, -2).apply { marginEnd = dp(10) })
        }
        if (changes.length() > 0) hero.addView(chips, lp(10))
        val stats = LinearLayout(this)
        fun stat(title: String, label: String, extra: View? = null) {
            val col = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = bg(c.surface2, 14, if (c.dark) 0xFF282B33.toInt() else 0xFFE4E6ED.toInt())
                setPadding(dp(8), dp(8), dp(8), dp(8))
            }
            col.addView(text(title, 12f, c.muted))
            col.addView(value(label, 15f))
            extra?.let { col.addView(it, LinearLayout.LayoutParams(-1, dp(20))) }
            stats.addView(col, LinearLayout.LayoutParams(0, -1, 1f).apply {
                if (stats.childCount > 0) marginStart = dp(6)
            })
        }
        stat("جمع دارایی", d.optJSONObject("assets_total")?.optString("label").orEmpty())
        stat("جمع بدهی", d.optJSONObject("debt_total")?.optString("label").orEmpty())
        val usd = d.optJSONObject("usd")
        val usdSpark = usd?.optJSONObject("spark")?.takeIf { !m }?.let { s ->
            Sparkline(this, points(s.optJSONArray("points")), if (s.optString("kind") == "down") c.danger else c.accent)
                .apply { contentDescription = s.optString("label") }
        }
        stat("معادل دلاری", usd?.optString("label").orEmpty(), usdSpark)
        hero.addView(stats, lp(14))
        // price line
        val price = d.optJSONObject("price")
        val age = price?.optString("age")?.takeIf { it.isNotEmpty() && it != "null" }
        val state = price?.optString("state")
        val priceText = when (state) {
            "error" -> "قیمت تازه از چنده نرسید — ارزش‌ها با آخرین قیمت (${age ?: "—"} پیش) حساب شده‌اند."
            "stale" -> if (age != null) "قیمت‌ها $age است به‌روز نشده‌اند" else "قیمتی ثبت نشده"
            else -> if (age != null) "قیمت‌ها $age پیش به‌روز شد" else ""
        }
        if (priceText.isNotEmpty()) {
            val pl = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            pl.addView(text(priceText, 13f, if (state == "fresh") c.muted else c.warn), LinearLayout.LayoutParams(0, -2, 1f))
            val wait = PriceRefresh.waitLabel(price)
            pl.addView(Button(this).apply {
                text = when {
                    refreshing -> PriceRefresh.BUSY_LABEL
                    wait != null -> wait
                    state == "error" -> "تلاش دوباره"
                    else -> "به‌روزرسانی"
                }
                isEnabled = !refreshing && wait == null
                isAllCaps = false; textSize = 13f; setTextColor(if (isEnabled) c.accent else c.muted); typeface = bold
                background = bg(c.surface2, 999); minHeight = dp(48); minimumHeight = dp(48); setPadding(dp(14), 0, dp(14), 0)
                setOnClickListener { refreshPrices(this) }
            }, LinearLayout.LayoutParams(-2, dp(48)).apply { marginStart = dp(8) })
            hero.addView(pl, lp(10))
        }
        content.addView(hero, lp(8))
        // tiles
        val tiles = LinearLayout(this)
        fun tile(title: String, main: String, sub: String, path: String, extra: View? = null) {
            val t = card()
            t.isClickable = true; t.isFocusable = true; t.setOnClickListener { openWeb(path) }
            t.addView(text(title, 13f, c.muted, true))
            t.addView(value(main, 16f), lp(4))
            if (sub.isNotEmpty()) t.addView(text(sub, 12f, c.muted), lp(2))
            extra?.let { t.addView(it, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(6) }) }
            tiles.addView(t, LinearLayout.LayoutParams(0, -1, 1f).apply { marginStart = dp(4); marginEnd = dp(4) })
        }
        val ni = d.optJSONObject("next_instalment")
        tile("قسط بعدی", ni?.optString("amount_label")?.let { "$it تومان" } ?: "قسطی ثبت نشده",
            ni?.let { "${it.optString("title")}، ${it.optString("date_label")}" }.orEmpty(), "/profile?tab=debts",
            ni?.optString("chip")?.takeIf { it.isNotEmpty() }?.let { chip ->
                val soon = ni.optInt("days", 99) <= 3
                text(chip, 12f, if (soon) c.warn else c.muted, true).apply { background = bg(c.surface2, 999); setPadding(dp(10), dp(4), dp(10), dp(4)) }
            })
        val ms = d.optJSONObject("month_spend")
        tile("خرج این ماه", "${ms?.optString("month_label")} تومان", MaskRules.todayLine(m, ms?.optString("today_label").orEmpty()), "/dashboard?tab=daily")
        content.addView(tiles, lp(12))
        // assets
        val rows = d.optJSONArray("rows") ?: JSONArray()
        val assetsHeader = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        val assetsLabels = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        assetsLabels.addView(text("دارایی‌ها", 16f, c.text, true))
        assetsLabels.addView(text("${Fa.digits(rows.length().toString())} مورد، تغییر ۷ روزه", 12f, c.muted))
        assetsHeader.addView(assetsLabels, LinearLayout.LayoutParams(0, -2, 1f))
        assetsHeader.addView(ghost("ویرایش").apply {
            contentDescription = "ویرایش دارایی‌ها"
            setOnClickListener { openWeb("/assets") }
        }, LinearLayout.LayoutParams(-2, dp(48)))
        content.addView(assetsHeader, lp(12))
        for (i in 0 until rows.length()) {
            val r = rows.getJSONObject(i)
            val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; minimumHeight = dp(56); setPadding(0, dp(8), 0, dp(8)) }
            val assetKey = r.optString("key")
            row.addView(ImageView(this).apply {
                setImageResource(assetIcon(assetKey))
                background = bg(if (assetKey == "btc") Color.WHITE else c.surface2, 12)
                setPadding(dp(5), dp(5), dp(5), dp(5))
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            }, LinearLayout.LayoutParams(dp(38), dp(38)).apply { marginEnd = dp(8) })
            val left = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            left.addView(text(r.optString("name_fa"), 15f, c.text, true))
            val quantity = if (m) "••••••" else r.optString("quantity_label")
            left.addView(text("$quantity ${r.optString("unit_fa")}", 12f, c.muted))
            row.addView(left, LinearLayout.LayoutParams(0, -2, 1f))
            val spark = r.optJSONObject("spark")
            if (spark != null && !m) {
                val col = MaskRules.trendColor(spark.optString("kind"), c.dark)
                row.addView(Sparkline(this, points(spark.optJSONArray("points")), col).apply { contentDescription = spark.optString("label") },
                    LinearLayout.LayoutParams(dp(44), dp(24)).apply { marginEnd = dp(8) })
            }
            val right = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.END }
            right.addView(value(r.optString("value_label"), 16f))
            if (!m) {
                val meta = LinearLayout(this)
                meta.addView(text("${r.optString("share_label")}٪ سهم", 12f, c.muted))
                val change = if (r.optBoolean("has_price")) chipView(r.optJSONObject("chip"))
                    else text("بدون قیمت بازار", 12f, c.muted)
                meta.addView(change)
                right.addView(meta)
            }
            row.addView(right, LinearLayout.LayoutParams(0, -2, 1f))
            if (BuildConfig.NATIVE_ASSET_DETAIL &&
                AssetDetailChartModel.isChartableKey(assetKey, r.optBoolean("has_price"))
            ) {
                row.isClickable = true
                row.isFocusable = true
                row.contentDescription = "نمودار ${r.optString("name_fa")}"
                row.setOnClickListener {
                    startActivity(AssetDetailChartActivity.intent(this, assetKey))
                }
            }
            val assetCard = card()
            assetCard.addView(row)
            r.optJSONObject("unit_price")?.let { price ->
                val amount = if (m) "••••••" else price.optString("amount")
                assetCard.addView(text("قیمت روز: $amount تومان / ${price.optString("unit")}", 12f, c.muted))
            }
            content.addView(assetCard, lp(8))
        }
        if (fromCache && !offline) {
            content.addView(text("ذخیره‌شده ${Fa.ago(System.currentTimeMillis() - savedAt)}", 12f, c.muted), lp(8))
        }
    }

    private fun renderWelcome() {
        val w = card()
        w.addView(text("خوش آمدید! بیایید شروع کنیم", 20f, c.text, true))
        w.addView(text("اول دارایی‌هایتان را وارد کنید؛ ارزش امروزشان را همین‌جا با قیمت بازار می‌بینید.", 14f, c.muted), lp(6))
        data class Step(val n: String, val title: String, val small: String, val link: String?, val path: String?)
        val steps = listOf(
            Step("۱", "دارایی‌ها را وارد کنید", "طلا، سکه، دلار، ارز دیجیتال یا نقد", null, null),
            Step("۲", "بدهی یا قسط دارید؟", "اختیاری؛ تا خالص دارایی درست حساب شود", "افزودن", "/profile?tab=debts"),
            Step("۳", "خرج‌ها خودکار ثبت شوند", "اختیاری؛ با اپ اندروید و پیامک", "تنظیم", "/profile"),
        )
        for (st in steps) {
            val r = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(8), 0, dp(8)) }
            r.addView(text(st.n, 14f, c.onAccent, true).apply { gravity = Gravity.CENTER; background = bg(c.accent, 999) }, LinearLayout.LayoutParams(dp(28), dp(28)))
            val tc = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), 0, dp(10), 0) }
            tc.addView(text(st.title, 14f, c.text, true))
            tc.addView(text(st.small, 12f, c.muted))
            r.addView(tc, LinearLayout.LayoutParams(0, -2, 1f))
            if (st.link != null) r.addView(Button(this).apply {
                text = st.link; isAllCaps = false; textSize = 13f; setTextColor(c.accent); typeface = bold
                background = bg(c.surface2, 999); minHeight = dp(48); minimumHeight = dp(48); setPadding(dp(14), 0, dp(14), 0)
                setOnClickListener { openWeb(st.path!!) }
            }, LinearLayout.LayoutParams(-2, dp(48)))
            w.addView(r)
        }
        w.addView(primary("افزودن دارایی").apply {
            setOnClickListener {
                if (BuildConfig.NATIVE_ASSETS) {
                    startActivity(Intent(this@HomeActivity, AssetsActivity::class.java).putExtra(AssetsActivity.EXTRA_OPEN_ADD, true))
                } else openWeb("/assets")
            }
        }, lp(12))
        content.addView(w, lp(8))
    }

    // ---------- bottom nav ----------
    /** Same bar as the web pages below 900px (see WebNav); «خانه» is active and stays on the native home. */
    private fun buildNav(): LinearLayout {
        val nc = WebNav.colors(c.dark)
        val bar = LinearLayout(this).apply {
            visibility = View.GONE; layoutDirection = View.LAYOUT_DIRECTION_RTL
            background = android.graphics.drawable.LayerDrawable(arrayOf(
                android.graphics.drawable.ColorDrawable(nc.bg),
                android.graphics.drawable.ColorDrawable(nc.border),
            )).apply { setLayerGravity(1, Gravity.TOP or Gravity.FILL_HORIZONTAL); setLayerHeight(1, dp(1)) }
            contentDescription = "بخش‌های اصلی"
        }
        for (item in WebNav.ITEMS) {
            val active = item.key == "home"
            val col = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL; gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL
                // Center the icon and label above the system navigation inset.
                setPadding(0, ((dp(WebNav.HEIGHT_DP) - dp(WebNav.PILL_H_DP) - dp(WebNav.GAP_DP) - labelLinePx()) / 2), 0, 0)
                clipChildren = false
                minimumHeight = dp(48); isClickable = true; isFocusable = true
                contentDescription = item.full; isSelected = active
                if (active) ViewCompat.setStateDescription(this, "صفحهٔ فعلی")
                setOnClickListener { if (active) scroll.smoothScrollTo(0, 0) else openTab(item) }
                foreground = android.graphics.drawable.StateListDrawable().apply {
                    addState(intArrayOf(android.R.attr.state_focused),
                        android.graphics.drawable.InsetDrawable(bg(0, 12).apply { setStroke(dp(2), nc.activeIcon) }, dp(2)))
                }
            }
            val pill = FrameLayout(this).apply {
                if (active) background = bg(nc.activeBg, 16).apply { setStroke(dp(1), nc.activeRing) }
            }
            pill.addView(WebNav.IconView(this, item.key).apply { color = if (active) nc.activeIcon else nc.fg },
                FrameLayout.LayoutParams(dp(WebNav.ICON_DP), dp(WebNav.ICON_DP), Gravity.CENTER))
            col.addView(pill, LinearLayout.LayoutParams(dp(WebNav.PILL_W_DP), dp(WebNav.PILL_H_DP)))
            col.addView(text(item.label, WebNav.LABEL_SP, if (active) nc.activeFg else nc.fg, active).apply {
                gravity = Gravity.CENTER; maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
                includeFontPadding = false
                typeface = if (active) bold else (medium ?: regular)
            }, LinearLayout.LayoutParams(-2, -2).apply { topMargin = labelTopMargin() })
            bar.addView(col, LinearLayout.LayoutParams(0, dp(WebNav.HEIGHT_DP), 1f))
        }
        bar.clipChildren = false
        bar.setPadding(dp(4), 0, dp(4), 0)
        return bar
    }

    private fun labelLinePx(): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, WebNav.LABEL_LINE_SP, resources.displayMetrics).toInt()

    /** The label wraps its glyphs (no clipping); centre them on the web 14.4sp line box below the 3dp gap. */
    private fun labelTopMargin(): Int {
        val p = android.graphics.Paint().apply {
            typeface = medium ?: regular
            textSize = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, WebNav.LABEL_SP, resources.displayMetrics)
        }
        val fm = p.fontMetrics
        return dp(WebNav.GAP_DP) + ((labelLinePx() - (fm.descent - fm.ascent)) / 2).toInt()
    }

    /** Settings, خرج‌ها and دارایی‌ها are native when their flags are on; other tabs stay on the web page. */
    private fun openTab(item: WebNav.Item) {
        when {
            item.key == "settings" && BuildConfig.NATIVE_SETTINGS ->
                startActivity(Intent(this, SettingsActivity::class.java))
            item.key == "spending" && BuildConfig.NATIVE_SPENDS ->
                startActivity(Intent(this, SpendsActivity::class.java))
            item.key == "assets" && BuildConfig.NATIVE_ASSETS ->
                startActivity(Intent(this, AssetsActivity::class.java))
            item.key == "debts" && BuildConfig.NATIVE_DEBTS ->
                startActivity(Intent(this, DebtsActivity::class.java))
            else -> startActivity(MainActivity.webIntent(this, item.href, forceWeb = true))
        }
    }

    private fun openPath(path: String) {
        WebShell.openPath(this, path)
    }

    private fun openWeb(path: String) = openPath(path)

    companion object {
        private const val PREWARM_DELAY_MS = 1500L
        const val KEY_MASK = "native_mask_net"
        /** Amounts start hidden until the user taps «نمایش». Stricter than web, where amounts are shown by default. */
        const val MASK_DEFAULT = true
    }
}
