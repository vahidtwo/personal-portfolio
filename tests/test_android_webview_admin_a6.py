"""A6 drop WebView shell / admin-only: static checks on the app source + Pass shots."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "android" / "app"
KT = APP / "src" / "main" / "java" / "app" / "myinventory"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_flag_and_prior_native_flags_stay_true():
    g = _read(APP / "build.gradle.kts")
    assert 'buildConfigField("boolean", "WEBVIEW_ADMIN_ONLY", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_SPENDS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_ASSETS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_DEBTS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_NOTIFS_MCP", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_ASSET_DETAIL", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_SETTINGS", "true")' in g
    assert '?: "12.10.0"' in g
    assert "?: 37" in g


def test_webshell_routes_and_admin_gate():
    shell = _read(KT / "WebShell.kt")
    assert "isAdminPath" in shell
    assert "isSettingsPath" in shell
    assert "shouldLoadInWebView" in shell
    assert "WEBVIEW_ADMIN_ONLY" in shell
    main = _read(KT / "MainActivity.kt")
    assert "EXTRA_FORCE_WEB" in main
    assert "WEBVIEW_ADMIN_ONLY" in main
    assert "WebShell.shouldLoadInWebView" in main
    assert "fun webIntent" in main


def test_settings_admin_is_only_default_web_entry():
    settings = _read(KT / "SettingsActivity.kt")
    assert "openAdminWeb" in settings
    assert 'if (d.isAdmin) SettingsListItem(AppIcons.Shield, "مدیریت") { openAdminWeb() }' in settings
    assert 'webIntent(this, "/admin"' in settings
    assert "مدیریت خودرو در وب" in _read(KT / "AssetsActivity.kt")
    assets = _read(KT / "AssetsActivity.kt")
    assert "forceWeb = true" in assets


def test_home_skips_prewarm_when_shell_gone():
    home = _read(KT / "HomeActivity.kt")
    assert "WEBVIEW_ADMIN_ONLY" in home
    assert "WebPrewarm.start" in home
    assert "WebShell.openPath" in home


def test_a6_pass_shots_exist():
    shots = ROOT / "docs" / "a6-webview-admin-shots"
    for name in ("01-light-admin.png", "02-dark-admin.png"):
        assert (shots / name).is_file(), name
    readme = (shots / "README.md").read_text(encoding="utf-8")
    assert "مدیریت" in readme
    assert "تنها صفحهٔ وب باقی‌مانده" in readme
