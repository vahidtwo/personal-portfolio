"""A4: native Settings اعلان‌ها + MCP JSON APIs (header CSRF)."""
from __future__ import annotations

from tests.test_holdings import _csrf, _register
from tests.test_p6_15_notif_mcp import _prefs
from tests.test_push_notifications import FakeFirebase, _tokens


def _hdr(client):
    return {"X-CSRF-Token": _csrf(client)}


def test_prefs_accept_header_csrf(client):
    _register(client, "fake_a4_prefs")
    client.post("/api/push/register", json={"token": "fake-a4-and", "platform": "android"})
    assert len(_tokens()) == 1
    off = client.post("/api/push/prefs", json={"enabled": False}, headers=_hdr(client))
    body = off.json()
    assert off.status_code == 200 and body["ok"] and body["notifications_enabled"] is False
    assert body["removed"] == 1 and _tokens() == []


def test_push_test_accepts_header_csrf(client, monkeypatch):
    FakeFirebase(monkeypatch)
    _register(client, "fake_a4_test")
    _prefs(client, True)
    client.post("/api/push/register", json={"token": "fake-a4-test", "platform": "android"})
    ok = client.post("/api/push/test", json={}, headers=_hdr(client))
    assert ok.status_code == 200 and ok.json()["ok"] and ok.json()["sent"]["android"] == 1


def test_mcp_token_issue_and_revoke_json(client):
    _register(client, "fake_a4_mcp")
    st = client.get("/api/settings").json()
    assert st["has_mcp_token"] is False and st["mcp_url"].endswith("/mcp")

    bad = client.post("/api/settings/mcp-token", json={})
    assert bad.status_code in (400, 403, 422) or bad.json().get("ok") is not True

    created = client.post("/api/settings/mcp-token", json={}, headers=_hdr(client))
    body = created.json()
    assert created.status_code == 200 and body["ok"] and body["has_mcp_token"] is True
    assert body["token"] and "Bearer" in body["cursor_config"] and body["mcp_url"].endswith("/mcp")
    assert client.get("/api/settings").json()["has_mcp_token"] is True

    # Rotate returns a new once-token
    again = client.post("/api/settings/mcp-token", json={}, headers=_hdr(client)).json()
    assert again["ok"] and again["token"] != body["token"]

    revoked = client.delete("/api/settings/mcp-token", headers=_hdr(client))
    assert revoked.status_code == 200 and revoked.json()["ok"] is True
    assert revoked.json()["has_mcp_token"] is False
    assert client.get("/api/settings").json()["has_mcp_token"] is False
