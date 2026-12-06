package app.myinventory

import android.content.Context
import android.content.Intent
import app.myinventory.assets.AssetsModel
import app.myinventory.debts.DebtsModel
import app.myinventory.spends.SpendsModel

/**
 * A6: MainActivity is no longer the general navigation shell. With [BuildConfig.WEBVIEW_ADMIN_ONLY],
 * WebView opens only for `/admin` (settings «مدیریت») or an explicit force-web entry (e.g. car
 * management). All other paths route to native activities.
 */
object WebShell {
    fun isAdminPath(path: String?): Boolean {
        val raw = path?.trim() ?: return false
        val pathOnly = raw.substringBefore('?').substringBefore('#').trimEnd('/')
        return pathOnly == "/admin" || pathOnly.startsWith("/admin/")
    }

    /** `/profile` settings (not debts/assets tabs). */
    fun isSettingsPath(path: String?): Boolean {
        val p = path?.trim() ?: return false
        if (!p.startsWith("/profile")) return false
        if (DebtsModel.isDebtsPath(p)) return false
        if (AssetsModel.isAssetsPath(p)) return false
        return true
    }

    fun isPlainHomePath(path: String?): Boolean {
        // String parse only — android.net.Uri is a no-op stub under JVM unit tests.
        val p = path?.trim() ?: return false
        val pathOnly = p.substringBefore('?').substringBefore('#').trimEnd('/')
        if (pathOnly != "/dashboard") return false
        val query = p.substringAfter('?', missingDelimiterValue = "").substringBefore('#')
        if (query.isEmpty()) return true
        return query.split('&').none { it.substringBefore('=') == "tab" }
    }

    /**
     * When admin-only, WebView loads only if [forceWeb] (explicit fallback) or the path is `/admin`.
     * When the flag is off, every path may load (legacy shell).
     */
    fun shouldLoadInWebView(path: String?, forceWeb: Boolean, adminOnly: Boolean): Boolean {
        if (!adminOnly) return true
        if (forceWeb) return true
        return isAdminPath(path)
    }

    /**
     * Start the native screen for [path], or MainActivity for `/admin`.
     * Returns true when something was started (caller may finish).
     * Plain `/dashboard` is already Home — returns true without starting another activity.
     */
    fun openPath(context: Context, path: String, finishCaller: Boolean = false): Boolean {
        val safe = NotificationTarget.safePath(path) ?: return false
        when {
            BuildConfig.NATIVE_SPENDS && SpendsModel.isDailyPath(safe) -> {
                context.startActivity(
                    Intent(context, SpendsActivity::class.java)
                        .putExtra(SpendsActivity.EXTRA_OPEN_ADD, SpendsModel.wantsAddForm(safe)),
                )
            }
            BuildConfig.NATIVE_ASSETS && AssetsModel.isAssetsPath(safe) -> {
                context.startActivity(Intent(context, AssetsActivity::class.java))
            }
            BuildConfig.NATIVE_DEBTS && DebtsModel.isDebtsPath(safe) -> {
                context.startActivity(Intent(context, DebtsActivity::class.java))
            }
            BuildConfig.NATIVE_SETTINGS && isSettingsPath(safe) -> {
                context.startActivity(Intent(context, SettingsActivity::class.java))
            }
            isAdminPath(safe) -> {
                context.startActivity(MainActivity.webIntent(context, safe, forceWeb = false))
            }
            isPlainHomePath(safe) -> {
                context.startActivity(
                    Intent(context, HomeActivity::class.java)
                        .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                )
            }
            BuildConfig.WEBVIEW_ADMIN_ONLY -> {
                // Unknown deep link: stay native (home), never reopen the shell.
                context.startActivity(
                    Intent(context, HomeActivity::class.java)
                        .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                )
            }
            else -> {
                context.startActivity(MainActivity.webIntent(context, safe, forceWeb = false))
            }
        }
        if (finishCaller && context is android.app.Activity) context.finish()
        return true
    }
}
