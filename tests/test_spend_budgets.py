from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

from tests.test_debts_v2 import clock  # noqa: F401
from tests.test_holdings import _csrf, _register

URL = "/dashboard?tab=daily&jy=1405&jm=7"


def _write(client, *, scope="total", amount="1000", action="save", month=7):
    return client.post(
        "/api/spends/budget",
        json={"year": 1405, "month": month, "scope": scope, "amount_toman": amount, "action": action},
        headers={"X-CSRF-Token": _csrf(client, URL)},
    )


def test_android_and_pwa_share_limits_for_the_selected_month(client, clock):
    from app.daily_spend import jalali_month_bounds
    from app.db import SessionLocal
    from app.models import DailySpend, User

    _register(client)
    categories = client.get("/api/categories").json()["categories"]
    parent, other = categories[:2]
    start, end = jalali_month_bounds(1405, 7)
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="alice").one()
        for category, day, amount, deleted_at in (
            (parent["children"][0]["id"], start, 1250, None),
            (other["children"][0]["id"], end - timedelta(days=1), 250, None),
            (parent["id"], start, 999, user.created_at),
            (parent["id"], end, 900, None),
        ):
            db.add(DailySpend(user_id=user.id, category_id=category, amount_toman=Decimal(amount),
                              spent_on=day, note="", deleted_at=deleted_at))
        db.commit()

    web = client.post(
        "/profile/spend-budget",
        data={"csrf": _csrf(client, URL), "jy": "۱۴۰۵", "jm": "۷", "scope": "total",
              "amount_toman": "۲٬۰۰۰", "action": "save"},
        follow_redirects=False,
    )
    assert web.status_code == 303 and web.headers["location"].endswith("&jm=7#monthly-budget")
    category = str(parent["id"])
    assert _write(client, scope=category, amount="1000").json() == {"ok": True}

    rows = client.get("/api/spends?month=1405-07&page=2").json()["budget"]["rows"]
    assert [(r["scope"], r["spent_label"], r["balance_label"], r["over"]) for r in rows] == [
        ("total", "۱٬۵۰۰", "۵۰۰", False),
        (category, "۱٬۲۵۰", "۲۵۰", True),
    ]
    assert client.get("/api/spends?month=1405-08").json()["budget"]["rows"] == []

    html = client.get(URL).text.split('id="monthly-budget"', 1)[1].split("</section>", 1)[0]
    assert "بیش از بودجه" in html and html.count('data-mask="portfolio"') == 6
    assert _write(client, scope=category, amount="1250").json() == {"ok": True}
    rows = client.get("/api/spends?month=1405-07").json()["budget"]["rows"]
    assert len(rows) == 2 and rows[1]["balance_label"] == "۰" and not rows[1]["over"]

    export = client.post("/profile/export", data={"csrf": _csrf(client)})
    with ZipFile(BytesIO(export.content)) as archive:
        csv = archive.read("spend_budgets.csv").decode("utf-8-sig")
        assert "1405/07,کل خرج‌های ماه,2000" in csv
        assert ",1250" in csv

    assert _write(client, scope=category, action="remove", amount="").json() == {"ok": True}
    assert [r["scope"] for r in client.get("/api/spends?month=1405-07").json()["budget"]["rows"]] == ["total"]


def test_rejects_invalid_budget_changes_and_keeps_accounts_separate(client, clock):
    _register(client)
    assert client.post("/api/spends/budget", json={"year": 1405, "month": 7}).status_code == 400
    assert _write(client).status_code == 200
    assert _write(client, amount="1.5").status_code == 422
    assert _write(client, amount="0").status_code == 422
    assert _write(client, amount="1000000000000000").status_code == 422
    assert _write(client, month=13).status_code == 422
    assert _write(client, action="noop").status_code == 422
    child = client.get("/api/categories").json()["categories"][0]["children"][0]["id"]
    assert _write(client, scope=str(child)).status_code == 422
    invalid_web = client.post("/profile/spend-budget", data={
        "csrf": _csrf(client, URL), "jy": "1405", "jm": "7", "scope": "total", "amount_toman": "0",
    })
    assert invalid_web.status_code == 422 and 'role="alert"' in invalid_web.text
    assert client.get("/api/spends?month=1405-07").json()["budget"]["rows"][0]["limit_label"] == "۱٬۰۰۰"

    client.cookies.clear()
    _register(client, "other_budget_user")
    assert client.get("/api/spends?month=1405-07").json()["budget"]["rows"] == []
    assert _write(client, action="remove").status_code == 200
    from app.db import SessionLocal
    from app.models import MonthlySpendBudget

    with SessionLocal() as db:
        assert db.query(MonthlySpendBudget).count() == 1


def test_budget_migration_preserves_existing_spends(client, clock):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    from app.db import engine

    _register(client)
    category = client.get("/api/categories").json()["categories"][0]["children"][0]["id"]
    year, month, day = client.get("/api/spends").json()["today"]
    payload = {"amount_toman": "12000", "category_id": category, "year": year, "month": month, "day": day}
    assert client.post("/api/spends", json=payload, headers={"X-CSRF-Token": _csrf(client)}).status_code == 200
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "app" / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0020_push_notifications_enabled")
        before = conn.exec_driver_sql("SELECT * FROM daily_spends").all()
        assert len(before) == 1
        command.upgrade(cfg, "head")
        assert conn.exec_driver_sql("SELECT * FROM daily_spends").all() == before
        assert conn.exec_driver_sql("SELECT count(*) FROM monthly_spend_budgets").scalar() == 0
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == "0021_monthly_spend_budgets"
