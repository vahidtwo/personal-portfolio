package app.myinventory

import android.annotation.SuppressLint
import android.content.res.Configuration
import android.os.Build
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.style.ImageSpan
import android.view.Gravity
import android.view.LayoutInflater
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatDialog
import androidx.core.content.ContextCompat

/** The native update notice. */
class UpdateSheet(
    private val activity: HomeActivity,
    private val onPrimary: () -> Unit,
    private val onDismissByUser: () -> Unit,
) {
    private val dialog = AppCompatDialog(activity, R.style.Theme_MyInventory_UpdateSheet)
    private val root: LinearLayout = LayoutInflater.from(activity).inflate(R.layout.update_sheet, null) as LinearLayout
    private val icon: ImageView = root.findViewById(R.id.sheet_icon)
    private val title: TextView = root.findViewById(R.id.sheet_title)
    private val meta: TextView = root.findViewById(R.id.sheet_meta)
    private val notes: LinearLayout = root.findViewById(R.id.sheet_notes)
    private val actions: LinearLayout = root.findViewById(R.id.sheet_actions)
    private val primary: Button = root.findViewById(R.id.sheet_primary)
    private val secondary: Button = root.findViewById(R.id.sheet_secondary)
    private val scroll: MaxHeightScrollView = root.findViewById(R.id.sheet_scroll)

    init {
        dialog.setContentView(root)
        dialog.setCancelable(true) // Back
        dialog.setCanceledOnTouchOutside(true) // scrim tap
        dialog.setOnCancelListener { onDismissByUser() }
        dialog.setOnDismissListener { activity.setPageHiddenFromAccessibility(false) }
        primary.setOnClickListener { onPrimary() }
        secondary.setOnClickListener { dialog.cancel() }
        enableSwipeDown(root.findViewById(R.id.sheet_drag))
        enableSwipeDown(root.findViewById(R.id.sheet_header))
    }

    private fun dp(v: Int) = (v * activity.resources.displayMetrics.density).toInt()

    fun show() {
        if (dialog.isShowing) return
        val window = dialog.window ?: return
        val metrics = activity.resources.displayMetrics
        val landscape = activity.resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        window.setLayout(minOf(metrics.widthPixels, dp(560)), ViewGroup.LayoutParams.WRAP_CONTENT)
        window.setGravity(Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL)
        window.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
        if (metrics.widthPixels / metrics.density <= 370) root.setPaddingRelative(dp(16), 0, dp(16), dp(20))
        // Landscape: buttons side by side and always visible; content scrolls.
        actions.orientation = if (landscape) LinearLayout.HORIZONTAL else LinearLayout.VERTICAL
        listOf(primary, secondary).forEachIndexed { i, b ->
            val lp = b.layoutParams as LinearLayout.LayoutParams
            if (landscape) {
                lp.width = 0; lp.weight = 1f; lp.topMargin = 0; lp.marginStart = if (i == 1) dp(12) else 0
            } else {
                lp.width = ViewGroup.LayoutParams.MATCH_PARENT; lp.weight = 0f
                lp.topMargin = if (i == 1) dp(12) else 0; lp.marginStart = 0
            }
            b.layoutParams = lp
        }
        scroll.maxHeightPx = metrics.heightPixels - dp(16) - dp(if (landscape) 110 else 230)
        activity.setPageHiddenFromAccessibility(true) // focus stays inside the sheet
        dialog.show()
        focusTitle()
    }

    /** Close without counting as «بعداً» (screen change, activity recreated). */
    fun dismissQuietly() {
        if (dialog.isShowing) dialog.dismiss()
    }

    fun render(info: UpdateCheck.Info, installedName: String) {
        val version = UpdateCheck.fa(info.versionName).replace('.', '٫')
        val sep = activity.getString(R.string.update_sep)
        icon.setImageResource(R.mipmap.ic_launcher)
        title.setText(R.string.update_available_title)
        meta.text = listOfNotNull(
            activity.getString(R.string.update_version, version),
            UpdateCheck.sizeAbout(info.sizeBytes),
            activity.getString(R.string.update_you_have, UpdateCheck.fa(installedName).replace('.', '٫')),
        ).joinToString(sep)
        fillNotes(info.notes)
        primary.text = withIcon(activity.getString(R.string.update_available_action), R.drawable.ic_update_download)
        primary.contentDescription = activity.getString(R.string.update_available_action_cd, version)
        secondary.setText(R.string.update_later)
        if (Build.VERSION.SDK_INT >= 28) dialog.window?.decorView?.accessibilityPaneTitle = title.text
        dialog.setTitle(title.text)
    }

    private fun fillNotes(items: List<String>) {
        notes.removeAllViews()
        if (items.isEmpty()) return
        notes.visibility = View.VISIBLE
        items.take(UpdateCheck.MAX_NOTES).forEachIndexed { i, text ->
            val row = LinearLayout(activity).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutDirection = View.LAYOUT_DIRECTION_RTL
                if (i > 0) setPadding(0, dp(10), 0, 0)
            }
            row.addView(ImageView(activity).apply {
                setImageResource(R.drawable.ic_update_bullet)
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
                layoutParams = LinearLayout.LayoutParams(dp(18), dp(18)).apply { topMargin = dp(4) }
            })
            row.addView(TextView(activity).apply {
                this.text = text
                typeface = resources.getFont(R.font.vazirmatn)
                textSize = 14.5f
                setTextColor(ContextCompat.getColor(activity, R.color.update_text))
                setLineSpacing(0f, 1.3f)
                textAlignment = View.TEXT_ALIGNMENT_VIEW_START
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginStart = dp(10) }
            })
            notes.addView(row)
        }
    }

    private fun withIcon(text: String, iconRes: Int): CharSequence {
        val d = ContextCompat.getDrawable(activity, iconRes) ?: return text
        d.setBounds(0, 0, dp(20), dp(20))
        val sb = SpannableStringBuilder(text).append("  ").append(" ")
        val align = if (Build.VERSION.SDK_INT >= 29) ImageSpan.ALIGN_CENTER else ImageSpan.ALIGN_BASELINE
        sb.setSpan(ImageSpan(d, align), sb.length - 1, sb.length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        return sb
    }

    private fun focusTitle() {
        title.post {
            title.requestFocus()
            title.performAccessibilityAction(AccessibilityNodeInfo.ACTION_ACCESSIBILITY_FOCUS, null)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun enableSwipeDown(handle: View) {
        var startY = 0f
        var dragging = false
        handle.setOnTouchListener { _, e ->
            when (e.actionMasked) {
                MotionEvent.ACTION_DOWN -> { startY = e.rawY; dragging = true; true }
                MotionEvent.ACTION_MOVE -> {
                    if (dragging) root.translationY = maxOf(0f, e.rawY - startY)
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    val dy = e.rawY - startY
                    dragging = false
                    if (e.actionMasked == MotionEvent.ACTION_UP && dy > dp(80)) {
                        dialog.cancel() // swipe down counts as «بعداً»
                    } else {
                        root.animate().translationY(0f).setDuration(120).start()
                    }
                    true
                }
                else -> false
            }
        }
    }
}
