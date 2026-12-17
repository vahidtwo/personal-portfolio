"""A4 native اعلان‌ها + MCP in Settings: static checks on the app source."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "android" / "app"
KT = APP / "src" / "main" / "java" / "app" / "myinventory"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_flag_and_settings_open_native_notifs_mcp():
    g = _read(APP / "build.gradle.kts")
    assert 'buildConfigField("boolean", "NATIVE_NOTIFS_MCP", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_SETTINGS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_SPENDS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_ASSETS", "true")' in g
    assert 'buildConfigField("boolean", "NATIVE_DEBTS", "true")' in g
    settings = _read(KT / "SettingsActivity.kt")
    assert "NATIVE_NOTIFS_MCP" in settings
    assert "NotificationsCard(d, onNotificationsChanged)" in settings
    assert "Page.MCP" in settings and "McpPage" in settings
    assert 'openWeb(WEB_PUSH)' in settings  # flag-false fallback only
    assert 'openWeb(WEB_MCP)' in settings
    assert 'trailing = SettingsModel.notifsTrailing' in settings
    assert 'trailing = SettingsModel.mcpTrailing' in settings
    assert "/api/push/prefs" in settings and "/api/push/test" in settings
    assert "/api/settings/mcp-token" in settings
    assert "ModalBottomSheet" in settings
    assert "SettingsModel.MCP_NEW_TITLE" in settings
    assert "SettingsModel.MCP_REVOKE_TITLE" in settings
    assert "PushRegistrar.registerFcmToken" in settings
    assert "Switch(" in settings


def test_settings_model_has_push_mcp_helpers():
    model = _read(KT / "settings" / "SettingsModel.kt")
    assert "hasMcpToken" in model and "notificationsEnabled" in model
    assert "notifsTrailing" in model and "mcpTrailing" in model
    assert "MCP_NEW_TITLE" in model and "MCP_REVOKE_TITLE" in model
    assert "withPushPrefs" in model and "withMcp" in model


def test_a4_pass_shots_exist():
    shots = ROOT / "docs" / "a4-native-settings-shots"
    for name in (
        "01-light-main.png",
        "02-light-notifs.png",
        "03-light-mcp.png",
        "04-light-mcp-confirm.png",
        "05-dark-main.png",
        "06-dark-notifs.png",
        "07-dark-mcp.png",
        "08-dark-mcp-confirm.png",
    ):
        assert (shots / name).is_file(), name
    readme = (shots / "README.md").read_text(encoding="utf-8")
    assert "پیشرفته: توکن MCP" in readme
    # Gate frames must document MCP on main (01/05), not only on the MCP page.
    assert "01-light-main" in readme and "05-dark-main" in readme
