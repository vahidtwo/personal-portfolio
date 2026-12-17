"""B7.4: 20:00 reminder-window copy in settings اعلان‌ها (web + native)."""
from __future__ import annotations

from pathlib import Path

from tests.test_holdings import _register

ROOT = Path(__file__).resolve().parent.parent
COPY = "یادآوری اقساط حدود ساعت ۲۰:۰۰ به وقت تهران فرستاده می‌شود."
PUSH_CFG = {
    "FIREBASE_API_KEY": "AIzaFakeFakeFakeFakeFakeFakeFakeFake000",
    "FIREBASE_AUTH_DOMAIN": "fake-project.firebaseapp.com",
    "FIREBASE_PROJECT_ID": "fake-project",
    "FIREBASE_MESSAGING_SENDER_ID": "123456789012",
    "FIREBASE_APP_ID": "1:123456789012:web:abcdef0123456789",
}


def test_settings_shows_reminder_window_copy(client, monkeypatch):
    import app.config as config

    for k, v in PUSH_CFG.items():
        monkeypatch.setattr(config, k, v)

    _register(client, "fake_b74")
    html = client.get("/profile").text
    assert 'id="push-reminder-window"' in html
    assert COPY in html
    # Stays inside the اعلان‌ها card, after the section desc.
    push = html.split('id="push-settings"', 1)[1].split('id="android-app-settings"', 1)[0]
    assert COPY in push
    assert push.index("v2-desc") < push.index("push-reminder-window") < push.index("push-switch")


def test_native_settings_has_same_reminder_window_copy():
    settings = (ROOT / "android/app/src/main/java/app/myinventory/SettingsActivity.kt").read_text(
        encoding="utf-8"
    )
    model = (ROOT / "android/app/src/main/java/app/myinventory/settings/SettingsModel.kt").read_text(
        encoding="utf-8"
    )
    assert "REMINDER_WINDOW_COPY" in model and COPY in model
    notifications = settings[settings.index("private fun NotificationsCard("):settings.index("private fun McpPage(")]
    assert "SettingsModel.REMINDER_WINDOW_COPY" in notifications
