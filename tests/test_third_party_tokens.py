"""Admin-managed API keys are the only way to read /api/prices."""

from tests.test_native_api import _csrf, _signup


def _admin(client, monkeypatch, name="alice"):
    monkeypatch.setattr("app.security.ADMIN_USERNAMES", frozenset({name}))
    _signup(client, name)


def _token_from_page(html: str) -> str:
    import re

    match = re.search(r'<input dir="ltr" readonly value="([^"]+)"', html)
    assert match, html
    return match.group(1)


def test_anonymous_and_member_cannot_open_the_key_page(client, monkeypatch):
    assert client.get("/admin/third-parties", follow_redirects=False).status_code == 303
    _signup(client)
    monkeypatch.setattr("app.security.ADMIN_USERNAMES", frozenset({"boss"}))
    response = client.get("/admin/third-parties", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/dashboard"


def test_admin_can_create_rename_regenerate_and_delete_a_key(client, monkeypatch):
    _admin(client, monkeypatch)
    page = client.get("/admin/third-parties")
    assert page.status_code == 200 and "سرویس جدید" in page.text

    created = client.post(
        "/admin/third-parties",
        data={"name": "khodro45", "csrf": _csrf(client)},
        follow_redirects=True,
    )
    raw = _token_from_page(created.text)
    assert "khodro45" in created.text
    again = client.get("/admin/third-parties")
    assert raw not in again.text and "khodro45" in again.text

    prices = client.get("/api/prices", headers={"Authorization": f"Bearer {raw}"})
    assert prices.status_code == 200 and prices.json()["prices"] == []

    renamed = client.post(
        "/admin/third-parties/1",
        data={"name": "k45", "csrf": _csrf(client)},
        follow_redirects=True,
    )
    assert "k45" in renamed.text and "khodro45" not in renamed.text
    taken = client.post(
        "/admin/third-parties",
        data={"name": "k45", "csrf": _csrf(client)},
        follow_redirects=True,
    )
    assert "قبلاً ثبت شده" in taken.text

    rotated = client.post(
        "/admin/third-parties/1/regenerate",
        data={"csrf": _csrf(client)},
        follow_redirects=True,
    )
    fresh = _token_from_page(rotated.text)
    assert fresh != raw
    assert client.get("/api/prices", headers={"Authorization": f"Bearer {raw}"}).status_code == 401
    assert client.get("/api/prices", headers={"Authorization": f"Bearer {fresh}"}).status_code == 200

    deleted = client.post(
        "/admin/third-parties/1/delete",
        data={"csrf": _csrf(client)},
        follow_redirects=True,
    )
    assert "k45" not in deleted.text
    assert client.get("/api/prices", headers={"Authorization": f"Bearer {fresh}"}).status_code == 401
