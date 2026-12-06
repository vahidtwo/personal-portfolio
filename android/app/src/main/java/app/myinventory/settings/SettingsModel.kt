package app.myinventory.settings

import org.json.JSONObject

/** What GET /api/settings returns. Nothing about the salary, not even whether one is saved. */
data class SettingsData(
    val fullName: String,
    val username: String,
    val mobile: String,
    val isAdmin: Boolean,
    val hasMcpToken: Boolean = false,
    val mcpUrl: String = "",
    val notificationsEnabled: Boolean = true,
    val pushServer: Boolean = false,
    val pushAndroid: Boolean = false,
    val devicesWeb: Int = 0,
    val devicesAndroid: Int = 0,
)

/** Result of a settings write: ok with the saved copy, or field errors in the server's own words. */
data class WriteResult(val ok: Boolean, val title: String, val detail: String, val errors: Map<String, String>, val json: JSONObject)

/** Pure parsing and display rules for the settings tab (unit tested). */
object SettingsModel {
    fun parse(json: JSONObject): SettingsData? {
        val account = json.optJSONObject("account") ?: return null
        val push = json.optJSONObject("push")
        val devices = push?.optJSONObject("devices")
        return SettingsData(
            fullName = account.optString("full_name"),
            username = account.optString("username"),
            mobile = account.optString("mobile"),
            isAdmin = json.optBoolean("is_admin"),
            hasMcpToken = json.optBoolean("has_mcp_token"),
            mcpUrl = json.optString("mcp_url"),
            notificationsEnabled = push?.optBoolean("notifications_enabled", true) ?: true,
            pushServer = push?.optBoolean("server") ?: false,
            pushAndroid = push?.optBoolean("android") ?: false,
            devicesWeb = devices?.optInt("web") ?: 0,
            devicesAndroid = devices?.optInt("android") ?: 0,
        )
    }

    fun withAccount(data: SettingsData, json: JSONObject): SettingsData {
        val a = json.optJSONObject("account") ?: return data
        return data.copy(fullName = a.optString("full_name"), username = a.optString("username"), mobile = a.optString("mobile"))
    }

    fun withPushPrefs(data: SettingsData, json: JSONObject): SettingsData {
        val devices = json.optJSONObject("devices")
        return data.copy(
            notificationsEnabled = json.optBoolean("notifications_enabled", data.notificationsEnabled),
            devicesWeb = devices?.optInt("web") ?: 0,
            devicesAndroid = devices?.optInt("android") ?: 0,
        )
    }

    fun withMcp(data: SettingsData, hasToken: Boolean, mcpUrl: String = data.mcpUrl): SettingsData =
        data.copy(hasMcpToken = hasToken, mcpUrl = mcpUrl.ifEmpty { data.mcpUrl })

    fun writeResult(status: Int, json: JSONObject): WriteResult {
        val errors = mutableMapOf<String, String>()
        json.optJSONObject("errors")?.let { e -> e.keys().forEach { k -> errors[k] = e.optString(k) } }
        val ok = status == 200 && json.optBoolean("ok")
        return WriteResult(ok, json.optString("title"), json.optString("detail"), errors, json)
    }

    /** First letter for the avatar: the name, else the username, else «؟». */
    fun avatarLetter(fullName: String, username: String): String =
        (fullName.trim().ifEmpty { username.trim() }).firstOrNull()?.uppercaseChar()?.toString() ?: "؟"

    /** «۴۵٬۰۰۰٬۰۰۰ تومان» → («۴۵٬۰۰۰٬۰۰۰», «تومان»). Anything without a number means none saved. */
    fun salaryParts(label: String): Pair<String, String>? {
        val t = label.trim()
        if (t.none { it.isDigit() }) return null
        val unit = "تومان"
        return if (t.endsWith(unit)) t.removeSuffix(unit).trim() to unit else t to unit
    }

    /** A revealed salary of zero means none is saved yet. */
    fun salaryIsNone(number: String): Boolean = number.none { it.isDigit() && it != '0' && it != '۰' }

    /** «12.7.1» → «۱۲٫۷٫۱». */
    fun versionLabel(name: String, faDigits: (String) -> String): String = faDigits(name).replace('.', '٫')

    /** A username change needs the current password (same rule as the web form). */
    fun needsCurrentPassword(original: String, typed: String): Boolean =
        typed.trim().lowercase() != original.trim().lowercase()

    /** Trailing text of the SMS row. */
    fun smsTrailing(active: Boolean, keywords: Int, faDigits: (String) -> String): String =
        if (active) "روشن، ${faDigits(keywords.toString())} کلمه" else "خاموش"

    fun notifsTrailing(enabled: Boolean): String = if (enabled) "روشن" else "خاموش"

    fun mcpTrailing(hasToken: Boolean): String = if (hasToken) "فعال" else "ساخته نشده"

    fun deviceCountLabel(web: Int, android: Int, faDigits: (String) -> String): String {
        val total = web + android
        return if (total == 0) "هنوز دستگاهی ثبت نشده"
        else "${faDigits(total.toString())} دستگاه ثبت شده"
    }

    fun pushRegisterHint(state: String): String = when (state) {
        "ok" -> "اعلان‌های این گوشی فعال شد."
        "pending" -> "در حال فعال‌سازی…"
        "unconfigured" -> "اعلان اپ روی سرور تنظیم نشده است."
        "login" -> "برای فعال‌سازی دوباره وارد شوید."
        "token-failed" -> "توکن اعلان از گوگل گرفته نشد. اینترنت یا Google Play Services را بررسی کنید."
        "register-failed" -> "ثبت دستگاه روی سرور ممکن نشد. دوباره امتحان کنید."
        else -> ""
    }

    /** B7.4: same 20:00 reminder-window copy as web settings «اعلان‌ها» (#push-reminder-window). */
    const val REMINDER_WINDOW_COPY =
        "یادآوری اقساط حدود ساعت ۲۰:۰۰ به وقت تهران فرستاده می‌شود."

    /** Same copy as web confirm-dialog.js «mcp-new». */
    const val MCP_NEW_TITLE = "توکن MCP تازه ساخته شود؟"
    const val MCP_NEW_BODY =
        "توکن فعلی از کار می‌افتد. دستیارهایی که با توکن قبلی وصل‌اند دیگر به حسابتان دسترسی ندارند."
    const val MCP_NEW_OK = "بساز"

    /** Same copy as web confirm-dialog.js «revoke». */
    const val MCP_REVOKE_TITLE = "توکن MCP غیرفعال شود؟"
    const val MCP_REVOKE_BODY =
        "دستیارهایی که با این توکن وصل‌اند دیگر به حسابتان دسترسی ندارند. بعداً می‌توانید توکن تازه بسازید."
    const val MCP_REVOKE_OK = "غیرفعال کن"
}
