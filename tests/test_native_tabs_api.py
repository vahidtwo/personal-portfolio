"""POST /profile keeps fields that are not sent, and the read-only JSON mirrors for the native tabs."""
import json
from datetime import date
from decimal import Decimal

from tests.test_debts_v2 import _seed, clock  # noqa: F401
from tests.test_holdings import _csrf, _register, no_network  # noqa: F401
from tests.test_quick_ux_5c import _seed_spends

SALARY = 93_410_000
ENDPOINTS = ("/api/assets", "/api/categories", "/api/spends", "/api/debts", "/api/expenses", "/api/settings")


def _user():
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    return db, db.query(User).filter_by(username="alice").one()


def _hold(**values):
    db, user = _user()
    for key, value in values.items():
        setattr(user, key, Decimal(value))
    db.commit()
    db.close()


def _quantities():
    from app.profile import HOLDING_FORM_FIELDS

    db, user = _user()
    out = {k: Decimal(getattr(user, k) or 0) for k in HOLDING_FORM_FIELDS}
    db.close()
    return out


def test_post_with_one_field_keeps_every_other_holding(client, no_network):
    _register(client)
    _hold(gold_grams="12.5", btc="0.25", cash_toman="41270000")
    r = client.post("/profile", data={"eth": "3", "next": "/assets", "csrf": _csrf(client, "/assets")},
                    follow_redirects=False)
    assert r.status_code == 303
    q = _quantities()
    assert q["eth"] == Decimal("3")
    assert q["gold_grams"] == Decimal("12.5") and q["btc"] == Decimal("0.25") and q["cash_toman"] == Decimal("41270000")


def test_sent_empty_field_still_means_zero(client, no_network):
    _register(client)
    _hold(gold_grams="12.5", btc="0.25")
    client.post("/profile", data={"btc": "", "csrf": _csrf(client, "/assets")})
    q = _quantities()
    assert q["btc"] == 0 and q["gold_grams"] == Decimal("12.5")


def test_invalid_sent_field_saves_nothing_and_unsent_stay(client, no_network):
    _register(client)
    _hold(gold_grams="12.5", btc="2")
    r = client.post("/profile", headers={"Accept": "application/json"},
                    data={"btc": "1.2.3", "eth": "5", "next": "/assets", "csrf": _csrf(client, "/assets")})
    assert r.status_code == 422 and set(r.json()["fields"]) == {"btc"}
    q = _quantities()
    assert q["btc"] == Decimal("2") and q["eth"] == 0 and q["gold_grams"] == Decimal("12.5")


def test_full_web_form_still_saves_every_field(client, no_network):
    from app.profile import HOLDING_FORM_FIELDS

    _register(client)
    _hold(gold_grams="12.5", btc="2")
    data = {k: "" for k in HOLDING_FORM_FIELDS}
    data.update(ada="7", csrf=_csrf(client, "/assets"))
    client.post("/profile", data=data)
    q = _quantities()
    assert q["ada"] == Decimal("7") and q["gold_grams"] == 0 and q["btc"] == 0


def test_cash_keep_marker_keeps_cash(client, no_network):
    _register(client)
    _hold(cash_toman="41270000", btc="1")
    client.post("/profile", data={"cash_toman": "", "cash_toman_keep": "1", "btc": "2",
                                  "csrf": _csrf(client, "/assets")})
    q = _quantities()
    assert q["cash_toman"] == Decimal("41270000") and q["btc"] == Decimal("2")


def test_tab_endpoints_need_login(client):
    for path in ENDPOINTS:
        r = client.get(path)
        assert r.status_code == 401, path
        assert "no-store" in r.headers["cache-control"]


def _seed_all(client):
    _register(client)
    _seed([("وام نمونه", 2_357_000, 12, 1405, 8, 5)], expenses=[("اجاره نمونه", 7_130_000, 1)], salary=SALARY)
    _seed_spends()
    _hold(btc="0.25", gold_grams="12.5", cash_toman="41270000")


def test_no_tab_response_carries_the_salary(client, no_network, clock):
    from app.formatting import format_toman

    _seed_all(client)
    salary_label = format_toman(Decimal(SALARY))
    for path in ENDPOINTS:
        r = client.get(path)
        assert r.status_code == 200, path
        text = json.dumps(r.json(), ensure_ascii=False)
        assert str(SALARY) not in text and salary_label not in text, path
        assert "salary_toman" not in text and '"left"' not in text, path


def test_assets_chart_json(client, no_network):
    """Native A5 chart payload: same shape as web asset_detail_chart."""
    import json
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal

    from app.db import SessionLocal
    from app.models import PortfolioSnapshot, User
    from tests.test_phase0_ui import _set_price

    _register(client)
    client.post("/profile", data={"gold_grams": "2", "csrf": _csrf(client, "/assets")})
    _set_price("gold", "4210000")
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    db = SessionLocal()
    user = db.query(User).filter_by(username="alice").one()
    for d in range(10, 0, -1):
        at = (now - timedelta(days=d)).replace(tzinfo=None)
        price = 4000000 + d * 10000
        bd = {"total": str(price * 2), "gold": str(price * 2), "unit_price": {"gold": str(price)}}
        db.add(
            PortfolioSnapshot(
                user_id=user.id,
                taken_at=at,
                total_toman=Decimal(str(price * 2)),
                breakdown_json=json.dumps(bd),
            )
        )
    db.commit()
    db.close()
    data = client.get("/api/assets/chart").json()
    assert "now" in data and "gold" in data["assets"]
    gold = data["assets"]["gold"]
    assert gold["price"] == 4210000
    assert len(gold["daily"]) >= 2
    assert set(gold["daily"][0]) >= {"t", "o", "h", "l", "c", "label"}
    assert "cash" not in data["assets"]


def test_assets_json(client, no_network):
    _seed_all(client)
    data = client.get("/api/assets").json()
    assert [g["key"] for g in data["groups"]] == ["gold", "fx", "crypto"]
    rows = {r["field"]: r for g in data["groups"] for r in g["rows"]}
    assert rows["btc"]["held"] and rows["btc"]["quantity"] == "0.25"
    assert rows["gold_grams"]["quantity"] == "12.5"
    assert rows["cash_toman"]["quantity"] == "41270000" and rows["cash_toman"]["manual"]
    assert not rows["eth"]["held"] and rows["eth"]["quantity"] == "0"
    assert data["car"]["state"] == "none" and data["car"]["value"] is None
    assert data["empty"] is False
    assert {g["key"]: g["count"] for g in data["groups"]} == {"gold": 1, "fx": 1, "crypto": 1}


def test_assets_json_empty_user(client, no_network):
    _register(client)
    data = client.get("/api/assets").json()
    assert data["empty"] is True and all(g["count"] == 0 for g in data["groups"])


def test_categories_json(client):
    _register(client)
    cats = client.get("/api/categories").json()["categories"]
    assert cats and all(c["children"] for c in cats)
    assert all(c["icon"] and c["color"] for c in cats)


def test_spends_json_month_param(client, no_network, clock):
    from app.formatting import format_toman

    _seed_all(client)
    data = client.get("/api/spends?month=1405-07").json()
    assert (data["year"], data["month"]) == (1405, 7)
    rows = [r for g in data["groups"] for r in g["rows"]]
    assert sorted(r["amount"] for r in rows) == ["1250000", "450000", "99000"]
    assert data["month_label"] == format_toman(Decimal(1_799_000))
    assert data["total_count"] == 3 and data["has_any"] is True
    assert data["top"] and data["top"][0]["share"] == 100
    assert client.get("/api/spends?jy=1405&jm=7").json()["groups"] == data["groups"]
    other = client.get("/api/spends?month=1405-05").json()
    assert other["groups"] == [] and other["has_any"] is True


def test_spends_json_bad_month_falls_back_to_this_month(client, clock):
    _register(client)
    data = client.get("/api/spends?month=abc").json()
    assert data["is_current_month"] is True


def test_debts_and_expenses_json(client, clock):
    from app.formatting import format_toman

    _seed_all(client)
    data = client.get("/api/debts").json()
    assert len(data["debts"]) == 1 and data["active_count"] == 1
    debt = data["debts"][0]
    assert debt["title"] == "وام نمونه" and debt["months_left"] == 12 and debt["monthly"] == "2357000"
    assert debt["reminder_days_before"] == 1
    assert data["summary"]["total_label"] == format_toman(Decimal(2_357_000 * 12))
    assert data["summary"]["expenses_label"] == format_toman(Decimal(7_130_000))
    assert data["next"] and data["next"]["title"] == "وام نمونه"
    assert len(data["expenses"]) == 1 and data["expenses"][0]["amount"] == "7130000"
    assert data["empty_debts"] is False and data["empty_expenses"] is False
    assert data["reminder_options"][0][0] == "-1"
    exp = client.get("/api/expenses").json()
    assert exp["expenses"][0]["amount"] == "7130000" and exp["expenses"][0]["due_day"] == 1


def test_settings_json(client):
    _register(client)
    data = client.get("/api/settings").json()
    assert data["account"]["username"] == "alice"
    assert "has_salary" not in data and data["car_connected"] is False
    assert set(data["push"]) == {"server", "android", "notifications_enabled", "devices"}
    assert data["push"]["notifications_enabled"] is True
    assert data["has_mcp_token"] is False
    assert data["mcp_url"].endswith("/mcp")


def test_tab_endpoints_do_not_write(client, no_network, clock):
    from app.db import SessionLocal
    from app.models import DailySpend, Debt, MonthlyExpense

    _seed_all(client)
    client.get("/api/categories")
    before = _quantities()
    db = SessionLocal()
    counts = (db.query(Debt).count(), db.query(MonthlyExpense).count(), db.query(DailySpend).count())
    db.close()
    for path in ENDPOINTS:
        client.get(path)
    db = SessionLocal()
    assert (db.query(Debt).count(), db.query(MonthlyExpense).count(), db.query(DailySpend).count()) == counts
    db.close()
    assert _quantities() == before


def _csrf_header(client):
    return {"X-CSRF-Token": client.get("/api/auth/csrf").json()["csrf"]}


def _child_id(client) -> int:
    cats = client.get("/api/categories").json()["categories"]
    return cats[0]["children"][0]["id"]


def test_api_spends_write_create_edit_delete(client, no_network, clock):
    from app.db import SessionLocal
    from app.models import DailySpend

    _register(client)
    child = _child_id(client)
    today = client.get("/api/spends").json()["today"]
    body = {
        "amount_toman": "125000",
        "year": str(today[0]),
        "month": str(today[1]),
        "day": str(today[2]),
        "category_id": str(child),
        "note": "نان",
    }
    assert client.post("/api/spends", json=body).status_code == 400
    created = client.post("/api/spends", json=body, headers=_csrf_header(client))
    assert created.status_code == 200 and created.json()["ok"] is True
    spend_id = created.json()["id"]
    db = SessionLocal()
    row = db.get(DailySpend, spend_id)
    assert row is not None and Decimal(row.amount_toman) == Decimal("125000") and row.note == "نان"
    db.close()

    edited = client.post(
        f"/api/spends/{spend_id}",
        json={**body, "amount_toman": "150000", "note": "شیر"},
        headers=_csrf_header(client),
    )
    assert edited.status_code == 200 and edited.json()["ok"] is True
    db = SessionLocal()
    row = db.get(DailySpend, spend_id)
    assert Decimal(row.amount_toman) == Decimal("150000") and row.note == "شیر"
    db.close()

    bad = client.post(
        "/api/spends",
        json={**body, "amount_toman": "۰"},
        headers=_csrf_header(client),
    )
    assert bad.status_code == 422 and "amount_toman" in bad.json()["fields"]

    deleted = client.post(f"/api/spends/{spend_id}/delete", json={}, headers=_csrf_header(client))
    assert deleted.status_code == 200 and deleted.json() == {"ok": True, "id": spend_id}
    db = SessionLocal()
    assert db.get(DailySpend, spend_id).deleted_at is not None
    db.close()


def test_api_spends_write_needs_login(client):
    assert client.post("/api/spends", json={}, headers={"X-CSRF-Token": "x"}).status_code in (400, 401)


def test_api_assets_save_qty(client, no_network):
    _register(client)
    _hold(btc="0.25", gold_grams="1")
    ok = client.post(
        "/api/assets",
        json={"quantities": {"btc": "0.5"}, "buy": {"btc": "1000000"}},
        headers=_csrf_header(client),
    )
    assert ok.status_code == 200 and ok.json()["ok"] is True
    q = _quantities()
    assert q["btc"] == Decimal("0.5") and q["gold_grams"] == Decimal("1")
    bad = client.post(
        "/api/assets",
        json={"quantities": {"btc": "۱٫۲٫۳"}},
        headers=_csrf_header(client),
    )
    assert bad.status_code == 422 and "btc" in bad.json()["fields"]


def test_api_debts_write_create_pay_delete(client, clock):
    from app.db import SessionLocal
    from app.models import Debt

    _register(client)
    body = {
        "title": "قسط تست",
        "monthly_toman": "1000000",
        "months_left": "3",
        "due_year": "1405",
        "due_month": "10",
        "due_day": "15",
        "reminder_days_before": "1",
    }
    assert client.post("/api/debts", json=body).status_code == 400
    created = client.post("/api/debts", json=body, headers=_csrf_header(client))
    assert created.status_code == 200 and created.json()["ok"] is True
    debt_id = created.json()["id"]
    page = client.get("/api/debts").json()
    assert any(d["id"] == debt_id for d in page["debts"])
    paid = client.post(
        f"/api/debts/{debt_id}/paid",
        json={"expect": "3"},
        headers=_csrf_header(client),
    )
    assert paid.status_code == 200 and paid.json()["ok"] is True
    body = paid.json()
    assert body["period_label"] == "قسط دی"
    assert body["title"] == "«قسط دی» از «قسط تست» کم شد. قسط بعدی به ماه بعد رفت."
    again = client.post(
        f"/api/debts/{debt_id}/paid",
        json={"expect": "3"},
        headers=_csrf_header(client),
    )
    assert again.status_code == 409
    deleted = client.post(f"/api/debts/{debt_id}/delete", json={}, headers=_csrf_header(client))
    assert deleted.status_code == 200 and deleted.json()["ok"] is True
    db = SessionLocal()
    assert db.get(Debt, debt_id).deleted_at is not None
    db.close()


def test_api_expenses_write_create_pay_delete(client, clock):
    from app.db import SessionLocal
    from app.models import MonthlyExpense

    _register(client)
    body = {"title": "اجاره", "amount_toman": "5000000", "due_day": "5"}
    created = client.post("/api/expenses", json=body, headers=_csrf_header(client))
    assert created.status_code == 200 and created.json()["ok"] is True
    exp_id = created.json()["id"]
    paid = client.post(f"/api/expenses/{exp_id}/paid", json={}, headers=_csrf_header(client))
    assert paid.status_code == 200 and paid.json()["ok"] is True
    unpaid = client.post(f"/api/expenses/{exp_id}/unpaid", json={}, headers=_csrf_header(client))
    assert unpaid.status_code == 200 and unpaid.json()["ok"] is True
    deleted = client.post(f"/api/expenses/{exp_id}/delete", json={}, headers=_csrf_header(client))
    assert deleted.status_code == 200 and deleted.json()["ok"] is True
    db = SessionLocal()
    assert db.get(MonthlyExpense, exp_id) is None
    db.close()


def test_spends_supplies_categories_beyond_first_four(client, clock):
    from app.daily_spend import categories_for_user, ensure_spend_categories
    from app.db import SessionLocal
    from app.models import DailySpend, User

    _register(client)
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="alice").one()
        ensure_spend_categories(db, user)
        parents, _ = categories_for_user(db, user)
        for index, category in enumerate(parents[:5], start=1):
            db.add(DailySpend(
                user_id=user.id, category_id=category.id, amount_toman=Decimal(index * 1000),
                spent_on=date(2026, 10, 4), note="",
            ))
        db.commit()

    data = client.get("/api/spends?month=1405-07").json()
    assert len(data["top"]) == 4 and len(data["rest"]) == data["rest_count"] == 1
    assert data["rest"][0]["parent_id"] not in {bar["parent_id"] for bar in data["top"]}
    assert data["rest"][0]["share"] < data["top"][-1]["share"]
