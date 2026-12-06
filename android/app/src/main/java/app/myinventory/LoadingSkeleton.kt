package app.myinventory

import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView

/**
 * Cover shown over a WebView tab until its first paint. Same centered logo B as the launch splash /
 * activity_main cover (light/dark bg), not grey placeholder bars or a spinner.
 */
object LoadingSkeleton {
    fun install(cover: FrameLayout, dark: Boolean) {
        val bg = if (dark) 0xFF050608.toInt() else 0xFFEEF1F8.toInt()
        cover.setBackgroundColor(bg)
        cover.layoutDirection = View.LAYOUT_DIRECTION_RTL
        cover.contentDescription = "در حال بارگذاری"
        ensureLogo(cover)
    }

    private fun ensureLogo(cover: FrameLayout) {
        val existing = (0 until cover.childCount)
            .map { cover.getChildAt(it) }
            .filterIsInstance<ImageView>()
            .firstOrNull()
        if (existing != null) {
            existing.visibility = View.VISIBLE
            // Drop leftover bars/spinner from older installs that wiped the logo.
            for (i in cover.childCount - 1 downTo 0) {
                val child = cover.getChildAt(i)
                if (child !== existing) cover.removeViewAt(i)
            }
            return
        }
        cover.removeAllViews()
        val logo = ImageView(cover.context).apply {
            setImageResource(R.mipmap.ic_launcher_round)
            contentDescription = cover.context.getString(R.string.app_name)
            scaleType = ImageView.ScaleType.FIT_CENTER
        }
        cover.addView(
            logo,
            FrameLayout.LayoutParams(dp(cover, 160), dp(cover, 160), Gravity.CENTER),
        )
    }

    private fun dp(cover: FrameLayout, v: Int) =
        (v * cover.resources.displayMetrics.density).toInt()
}
