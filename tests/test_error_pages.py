"""HTML error pages stay Persian and branded; /api and JSON clients keep JSON."""

from __future__ import annotations

import re
from decimal import Decimal

from fastapi import HTTPException
from fastapi.testclient import TestClient

TITLE_404 = "این صفحه پیدا نشد"
BODY_404 = "نشانی اشتباه است یا این صفحه دیگر وجود ندارد."
DOC_404 = "صفحه پیدا نشد · دارایی‌تو"
TITLE_403 = "به این صفحه دسترسی ندارید"
BODY_403 = "اگر فکر می‌کنید اشتباه شده، دوباره وارد شوید."
TITLE_405 = "این درخواست انجام نشد"
BODY_405 = "لطفاً از صفحهٔ قبل دوباره امتحان کنید."
TITLE_500 = "مشکلی پیش آمد"
BODY_500 = "خطا از طرف ماست. چند دقیقه دیگر دوباره امتحان کنید."
HOME = "بازگشت به صفحهٔ اصلی"
ENGLISH = ("Not Found", "Method Not Allowed", "Internal Server Error", "Traceback", "Forbidden")


def _csrf(client: TestClient, path: str = "/register") -> str:
    return re.search(r'name="csrf" value="([^"]+)"', client.get(path).text).group(1)


def _register(client: TestClient, username: str = "sara_demo") -> None:
    token = _csrf(client, "/register")
    resp = client.post(
        "/register",
        data={"username": username, "password": "password123", "password_confirm": "password123", "csrf": token},
        follow_redirects=False,
    )
    assert resp.status_code == 303


def _login(client: TestClient, username: str) -> None:
    client.cookies.clear()
    client.post("/login", data={"username": username, "password": "password123", "csrf": _csrf(client, "/login")})


def _html(response, status: int, title: str, body: str, *, doc: str | None = None) -> str:
    assert response.status_code == status
    assert "text/html" in response.headers.get("content-type", "")
    text = response.text
    assert 'lang="fa"' in text and 'dir="rtl"' in text
    assert title in text and body in text
    assert HOME in text
    assert 'href="/"' in text
    if doc:
        assert f"<title>{doc}</title>" in text
    for leak in ENGLISH:
        assert leak not in text
    assert '{"detail"' not in text
    return text


def test_unknown_url_is_persian_html_404_when_logged_out(client: TestClient):
    r = client.get("/this-page-does-not-exist", follow_redirects=False)
    text = _html(r, 404, TITLE_404, BODY_404, doc=DOC_404)
    assert "۴۰۴" in text
    assert "دارایی‌تو" in text


def test_unknown_url_is_persian_html_404_when_logged_in(client: TestClient):
    _register(client)
    r = client.get("/this-page-does-not-exist", follow_redirects=False)
    text = _html(r, 404, TITLE_404, BODY_404, doc=DOC_404)
    assert "۴۰۴" in text
    assert 'class="main-nav"' in text or "has-main-nav" in text


def test_api_unknown_url_stays_json_404(client: TestClient):
    r = client.get("/api/this-endpoint-does-not-exist")
    assert r.status_code == 404
    assert "application/json" in r.headers.get("content-type", "")
    assert r.json() == {"detail": "Not Found"}
    assert TITLE_404 not in r.text


def test_accept_json_on_unknown_page_stays_json_404(client: TestClient):
    r = client.get("/this-page-does-not-exist", headers={"Accept": "application/json"})
    assert r.status_code == 404
    assert "application/json" in r.headers.get("content-type", "")
    assert r.json() == {"detail": "Not Found"}


def test_mcp_unknown_path_stays_json_404(client: TestClient):
    r = client.get("/mcp/no-such-method")
    assert r.status_code == 404
    assert "application/json" in r.headers.get("content-type", "")
    assert r.json()["detail"] == "Not Found"


def test_html_405_on_existing_page(client: TestClient):
    r = client.post("/", follow_redirects=False)
    text = _html(r, 405, TITLE_405, BODY_405)
    assert "۴۰۵" in text


def test_health_method_not_allowed_stays_json(client: TestClient):
    r = client.post("/health")
    assert r.status_code == 405
    assert "application/json" in r.headers.get("content-type", "")
    assert r.json() == {"detail": "Method Not Allowed"}


def test_html_403_and_500_and_401_redirect(client: TestClient):
    from app.main import app

    secret = "SECRET_STACK_SHOULD_NOT_LEAK"

    @app.get("/__test-forbidden")
    def _forbidden():
        raise HTTPException(status_code=403, detail="hidden-reason")

    @app.get("/__test-boom")
    def _boom():
        raise RuntimeError(secret)

    @app.get("/__test-login-required")
    def _need_login():
        raise HTTPException(status_code=401, detail="login required")

    _register(client)
    forbidden = client.get("/__test-forbidden", follow_redirects=False)
    text = _html(forbidden, 403, TITLE_403, BODY_403)
    assert "۴۰۳" in text
    assert "hidden-reason" not in text

    quiet = TestClient(app, raise_server_exceptions=False)
    quiet.cookies.update(client.cookies)
    boom = quiet.get("/__test-boom", follow_redirects=False)
    text = _html(boom, 500, TITLE_500, BODY_500)
    assert "۵۰۰" in text
    assert secret not in text
    assert "RuntimeError" not in text

    client.cookies.clear()
    unauth = client.get("/__test-login-required", follow_redirects=False)
    assert unauth.status_code in (302, 303, 307)
    assert unauth.headers["location"].startswith("/auth")

    json_401 = client.get("/__test-login-required", headers={"Accept": "application/json"})
    assert json_401.status_code == 401
    assert json_401.json() == {"detail": "login required"}

    json_500 = quiet.get("/__test-boom", headers={"Accept": "application/json"})
    assert json_500.status_code == 500
    assert json_500.json() == {"detail": "Internal Server Error"}
    assert secret not in json_500.text


def test_missing_and_foreign_rows_share_the_same_html_404(client: TestClient):
    from app.db import SessionLocal
    from app.models import Debt, User

    _register(client, "alice")
    with SessionLocal() as db:
        alice = db.query(User).filter_by(username="alice").one()
        debt = Debt(
            user_id=alice.id,
            title="وام نمونه",
            monthly_toman=Decimal("100"),
            months_left=3,
            due_year=1405,
            due_month=1,
            due_day=1,
        )
        db.add(debt)
        db.commit()
        debt_id = debt.id
    client.cookies.clear()
    _register(client, "mallory")
    token = _csrf(client, "/profile")
    foreign = client.post(
        f"/profile/debts/{debt_id}",
        data={
            "title": "pwned",
            "monthly_toman": "1",
            "months_left": "1",
            "due_year": "1405",
            "due_month": "1",
            "due_day": "1",
            "csrf": token,
        },
        follow_redirects=False,
    )
    missing = client.post(
        "/profile/debts/999999",
        data={
            "title": "x",
            "monthly_toman": "1",
            "months_left": "1",
            "due_year": "1405",
            "due_month": "1",
            "due_day": "1",
            "csrf": token,
        },
        follow_redirects=False,
    )
    foreign_text = _html(foreign, 404, TITLE_404, BODY_404, doc=DOC_404)
    missing_text = _html(missing, 404, TITLE_404, BODY_404, doc=DOC_404)
    assert "بدهی پیدا نشد" not in foreign_text
    assert "بدهی پیدا نشد" not in missing_text
    assert "وام نمونه" not in foreign_text
    json_foreign = client.post(
        f"/profile/debts/{debt_id}/delete",
        data={"csrf": token},
        headers={"Accept": "application/json"},
        follow_redirects=False,
    )
    assert json_foreign.status_code == 404
    assert "application/json" in json_foreign.headers.get("content-type", "")
    assert json_foreign.json()["ok"] is False
    with SessionLocal() as db:
        assert db.get(Debt, debt_id) is not None

    from datetime import datetime, timezone
    with SessionLocal() as db:
        db.get(Debt, debt_id).deleted_at = datetime.now(timezone.utc)
        db.commit()
    _login(client, "alice")
    soft = client.post(
        f"/profile/debts/{debt_id}",
        data={
            "title": "edited",
            "monthly_toman": "1",
            "months_left": "1",
            "due_year": "1405",
            "due_month": "1",
            "due_day": "1",
            "csrf": _csrf(client, "/profile"),
        },
        follow_redirects=False,
    )
    soft_text = _html(soft, 404, TITLE_404, BODY_404, doc=DOC_404)
    assert "بدهی پیدا نشد" not in soft_text
    assert "وام نمونه" not in soft_text
