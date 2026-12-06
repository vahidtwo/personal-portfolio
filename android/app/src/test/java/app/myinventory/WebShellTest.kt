package app.myinventory

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WebShellTest {
    @Test fun adminPaths() {
        assertTrue(WebShell.isAdminPath("/admin"))
        assertTrue(WebShell.isAdminPath("/admin/"))
        assertTrue(WebShell.isAdminPath("/admin/users?x=1"))
        assertFalse(WebShell.isAdminPath("/assets"))
        assertFalse(WebShell.isAdminPath("/profile"))
        assertFalse(WebShell.isAdminPath(null))
    }

    @Test fun settingsPathsExcludeDebtsAndAssetsTabs() {
        assertTrue(WebShell.isSettingsPath("/profile"))
        assertTrue(WebShell.isSettingsPath("/profile?section=settings#account-settings"))
        assertTrue(WebShell.isSettingsPath("/profile#push-settings"))
        assertFalse(WebShell.isSettingsPath("/profile?tab=debts"))
        assertFalse(WebShell.isSettingsPath("/profile?tab=assets"))
        assertFalse(WebShell.isSettingsPath("/dashboard?tab=daily"))
    }

    @Test fun plainHome() {
        assertTrue(WebShell.isPlainHomePath("/dashboard"))
        assertTrue(WebShell.isPlainHomePath("/dashboard?src=notification"))
        assertFalse(WebShell.isPlainHomePath("/dashboard?tab=daily"))
    }

    @Test fun shouldLoadInWebViewAdminOnly() {
        assertTrue(WebShell.shouldLoadInWebView("/admin", forceWeb = false, adminOnly = true))
        assertFalse(WebShell.shouldLoadInWebView("/assets", forceWeb = false, adminOnly = true))
        assertTrue(WebShell.shouldLoadInWebView("/assets", forceWeb = true, adminOnly = true))
        assertTrue(WebShell.shouldLoadInWebView("/dashboard", forceWeb = false, adminOnly = false))
    }
}
