"""Phase 6 item 15: settings اعلان‌ها off switch + MCP regenerate confirm."""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from tests.test_holdings import _csrf, _register
from tests.test_p6_12_export_close import _alembic, _insert
from tests.test_push_notifications import FakeFirebase, _tokens

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"


def test_single_alembic_head_is_0020():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "app/migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["0020_push_notifications_enabled"]
    assert script.get_revision("0020_push_notifications_enabled").down_revision == "0019_holdings_buy_price"


def test_migration_0019_to_0020_adds_push_pref_and_downgrade(tmp_path):
    db = tmp_path / "base.db"
    _alembic(db, "upgrade", "0019_holdings_buy_price")
    c = sqlite3.connect(db)
    _insert(c, "users", id=1, username="sara", password_hash="x")
    c.commit()
    cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    assert "push_notifications_enabled" not in cols
    c.close()
    copy = tmp_path / "copy.db"
    shutil.copy2(db, copy)

    _alembic(copy, "upgrade", "0020_push_notifications_enabled")
    c = sqlite3.connect(copy)
    cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    assert "push_notifications_enabled" in cols
    assert c.execute("SELECT push_notifications_enabled FROM users WHERE id=1").fetchone() == (1,)
    c.close()

    _alembic(copy, "upgrade", "0020_push_notifications_enabled")  # idempotent
    _alembic(copy, "downgrade", "0019_holdings_buy_price")
    c = sqlite3.connect(copy)
    cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    assert "push_notifications_enabled" not in cols
    c.close()


def _prefs(client, enabled: bool, **headers):
    return client.post(
        "/api/push/prefs",
        json={"csrf": _csrf(client), "enabled": enabled},
        headers=headers,
    )


def test_settings_has_push_switch_and_mcp_regenerate_confirm(client, monkeypatch):
    import app.config as config

    for k, v in {
        "FIREBASE_API_KEY": "AIzaFakeFakeFakeFakeFakeFakeFakeFake000",
        "FIREBASE_AUTH_DOMAIN": "fake-project.firebaseapp.com",
        "FIREBASE_PROJECT_ID": "fake-project",
        "FIREBASE_MESSAGING_SENDER_ID": "123456789012",
        "FIREBASE_APP_ID": "1:123456789012:web:abcdef0123456789",
    }.items():
        monkeypatch.setattr(config, k, v)

    _register(client, "fake_p615_a")
    html = client.get("/profile").text
    assert 'id="push-switch"' in html and 'role="switch"' in html
    assert 'id="push-enable"' in html and "فعال‌سازی اعلان روی این دستگاه" in html
    assert 'data-confirm="mcp-new"' not in html

    client.post("/profile/mcp-token", data={"csrf": _csrf(client)})
    html = client.get("/profile").text
    assert 'data-confirm="mcp-new"' in html
    assert 'data-confirm="revoke"' in html
    assert "confirm(" not in html

    js = (STATIC / "confirm-dialog.js").read_text(encoding="utf-8")
    assert '"mcp-new"' in js and "توکن MCP تازه ساخته شود؟" in js
    assert "confirm(" not in js.replace("data-confirm", "").replace("dataset.confirm", "")


def test_prefs_off_clears_tokens_and_blocks_send(client, monkeypatch):
    fake = FakeFirebase(monkeypatch)
    _register(client, "fake_p615_b")
    client.post("/api/push/register", json={"token": "fake-p615-web", "platform": "web"})
    client.post("/api/push/register", json={"token": "fake-p615-and", "platform": "android"})
    assert len(_tokens()) == 2

    bad = client.post("/api/push/prefs", json={"enabled": False})
    assert bad.json()["error"] == "csrf"
    evil = _prefs(client, False, **{"Origin": "https://evil.example"})
    assert evil.status_code == 403
    assert len(_tokens()) == 2

    off = _prefs(client, False)
    body = off.json()
    assert off.status_code == 200 and body["ok"] and body["notifications_enabled"] is False
    assert body["removed"] == 2 and body["devices"] == {"web": 0, "android": 0}
    assert _tokens() == []

    st = client.get("/api/push/status").json()
    assert st["ok"] and st["notifications_enabled"] is False

    test = client.post("/api/push/test", json={"csrf": _csrf(client)})
    assert test.json()["ok"] is False and test.json()["error"] == "disabled"
    assert fake.messages == []


def test_prefs_on_allows_register_and_send(client, monkeypatch):
    fake = FakeFirebase(monkeypatch)
    _register(client, "fake_p615_c")
    _prefs(client, False)
    assert client.get("/api/push/status").json()["notifications_enabled"] is False

    on = _prefs(client, True)
    assert on.json()["notifications_enabled"] is True
    assert client.post("/api/push/register", json={"token": "fake-p615-c", "platform": "web"}).json()["ok"]
    assert _tokens() == [("fake-p615-c", "web")]

    ok = client.post("/api/push/test", json={"csrf": _csrf(client)})
    assert ok.json()["ok"] and ok.json()["sent"]["web"] == 1
    assert [m.token for m in fake.messages] == ["fake-p615-c"]


def test_register_while_disabled_turns_prefs_back_on(client):
    _register(client, "fake_p615_d")
    _prefs(client, False)
    assert client.get("/api/push/status").json()["notifications_enabled"] is False
    assert client.post("/api/push/register", json={"token": "fake-p615-d", "platform": "android"}).json()["ok"]
    assert client.get("/api/push/status").json()["notifications_enabled"] is True
    assert _tokens() == [("fake-p615-d", "android")]


def test_push_js_wires_switch_and_prefs(client, monkeypatch):
    import app.config as config

    monkeypatch.setattr(config, "FIREBASE_API_KEY", "AIzaFakeFakeFakeFakeFakeFakeFakeFake000")
    monkeypatch.setattr(config, "FIREBASE_AUTH_DOMAIN", "fake.firebaseapp.com")
    monkeypatch.setattr(config, "FIREBASE_PROJECT_ID", "fake")
    monkeypatch.setattr(config, "FIREBASE_MESSAGING_SENDER_ID", "1")
    monkeypatch.setattr(config, "FIREBASE_APP_ID", "1:1:web:1")

    _register(client, "fake_p615_e")
    html = client.get("/profile").text
    assert 'id="push-settings"' in html and 'data-csrf="' in html
    js = (STATIC / "push.js").read_text(encoding="utf-8")
    assert "/api/push/prefs" in js and "push-switch" in js
    assert "notifications_enabled" in js and "disabled" in js
