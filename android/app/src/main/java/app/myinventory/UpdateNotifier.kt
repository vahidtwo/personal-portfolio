package app.myinventory

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.widget.Toast
import androidx.core.content.edit
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/** Offers a newer signed release from native Home and hands its URL to the browser. */
class UpdateNotifier(private val activity: HomeActivity) {
    private val main = Handler(Looper.getMainLooper())
    private val nextCheck = Runnable { onHomeVisible() }
    private var lastCheckedAt: Long? = null
    private var checking = false
    private var available: Pair<UpdateCheck.Info, String>? = null
    private var sheet: UpdateSheet? = null

    fun onHomeVisible() {
        if (!UpdateCheck.inAppUpdatesEnabled || !activity.canShowUpdateSheet()) return
        main.removeCallbacks(nextCheck)
        if (checking) return
        val now = SystemClock.elapsedRealtime()
        val delay = UpdateCheck.delayUntilCheck(now, lastCheckedAt)
        if (delay == 0L) {
            lastCheckedAt = now
            check()
        } else {
            showAvailable()
            main.postDelayed(nextCheck, delay)
        }
    }

    fun hide() {
        main.removeCallbacks(nextCheck)
        sheet?.dismissQuietly()
        sheet = null
    }

    private fun check() {
        val base = BuildConfig.UPDATE_BASE_URL.ifEmpty { NativeSession.BASE }
        val httpHost = BuildConfig.UPDATE_HTTP_HOST.ifEmpty { null }
        val endpoint = UpdateCheck.resolveDownloadUrl(base, "/api/app-version", httpHost) ?: return
        checking = true
        thread(name = "update-check", isDaemon = true) {
            val info = runCatching { UpdateCheck.parse(fetch(endpoint)) }.getOrNull()
            val url = info?.let { UpdateCheck.resolveDownloadUrl(base, it.url, httpHost) }
            activity.runOnUiThread {
                checking = false
                available = if (info != null && url != null) info to url else null
                onHomeVisible()
            }
        }
    }

    private fun fetch(url: String): String? {
        val conn = URL(url).openConnection() as HttpURLConnection
        try {
            conn.connectTimeout = TIMEOUT_MS
            conn.readTimeout = TIMEOUT_MS
            conn.instanceFollowRedirects = false
            conn.useCaches = false
            conn.setRequestProperty("Accept", "application/json")
            if (conn.responseCode != 200) return null
            val out = java.io.ByteArrayOutputStream()
            conn.inputStream.use { input ->
                val chunk = ByteArray(8192)
                while (true) {
                    val n = input.read(chunk)
                    if (n < 0) break
                    out.write(chunk, 0, n)
                    if (out.size() > MAX_BYTES) return null
                }
            }
            return String(out.toByteArray(), Charsets.UTF_8)
        } finally {
            conn.disconnect()
        }
    }

    private fun showAvailable() {
        val (info, url) = available ?: return
        if (!activity.canShowUpdateSheet() || sheet != null) return
        val prefs = activity.getSharedPreferences(MainActivity.PREFS, Context.MODE_PRIVATE)
        val installed = BuildConfig.VERSION_CODE.toLong()
        if (!UpdateCheck.shouldNotify(
                info.versionCode, installed,
                prefs.getLong(KEY_DISMISSED_CODE, 0L), prefs.getLong(KEY_DISMISSED_AT, 0L),
                System.currentTimeMillis(),
            )
        ) return

        fun snooze() {
            prefs.edit {
                putLong(KEY_DISMISSED_CODE, info.versionCode)
                putLong(KEY_DISMISSED_AT, System.currentTimeMillis())
            }
            hide()
            onHomeVisible()
        }

        sheet = UpdateSheet(
            activity,
            onPrimary = { if (openInBrowser(url)) snooze() },
            onDismissByUser = ::snooze,
        ).apply {
            render(info, BuildConfig.VERSION_NAME)
            show()
        }
    }

    companion object {
        private const val KEY_DISMISSED_CODE = "update_dismissed_version_code"
        private const val KEY_DISMISSED_AT = "update_dismissed_at_ms"
        private const val TIMEOUT_MS = 5000
        private const val MAX_BYTES = 64 * 1024
    }

    private fun openInBrowser(url: String): Boolean {
        return try {
            activity.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addCategory(Intent.CATEGORY_BROWSABLE))
            true
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(activity, R.string.update_browser_missing, Toast.LENGTH_LONG).show()
            false
        }
    }
}
