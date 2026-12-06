"""More asset types: USDT, «دارایی دیگر» (custom manual-value assets) and a manual car value."""

from __future__ import annotations

import asyncio
import io
import shutil
import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from tests.amounts_helper import amounts_for, with_amounts
from tests.test_holdings import _csrf, _register, no_network  # noqa: F401
from tests.test_p6_12_export_close import _alembic, _insert, _make_user, _read
from tests.test_sanjeh_v2 import fake_sanjeh  # noqa: F401

JSON = {"Accept": "application/json"}


def _db():
    from app.db import SessionLocal

    return SessionLocal()


def _uid(username="alice"):
    from app.models import User

    with _db() as db:
        return db.query(User).filter_by(username=username).one().id


def _customs(username="alice"):
    from app.models import CustomAsset

    with _db() as db:
        return [(c.name, c.group_key, Decimal(c.value_toman)) for c in
                db.query(CustomAsset).filter_by(user_id=_uid(username)).order_by(CustomAsset.id)]


def _add(client, name="سپردهٔ بانک ملت", group="deposit", value="350000000", headers=JSON):
    return client.post("/assets/custom", data={"csrf": _csrf(client, "/assets"), "name": name, "group_key": group,
                                                "value_toman": value}, headers=headers, follow_redirects=False)


def _api_csrf(client):
    return client.get("/api/auth/csrf").json()["csrf"]


def _price(symbol, toman):
    from app.models import MarketPrice, utcnow

    with _db() as db:
        db.merge(MarketPrice(symbol=symbol, price_toman=Decimal(toman), fetched_at=utcnow()))
        db.commit()


@pytest.fixture()
def alice(client, no_network):
    import app.custom_assets as ca

    ca._pending_undo.clear()
    _register(client, "alice")
    return client


# ---- migration --------------------------------------------------------------------------------------

def test_single_alembic_head_is_0020():
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "app/migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["0020_push_notifications_enabled"]
    assert script.get_revision("0020_push_notifications_enabled").down_revision == "0019_holdings_buy_price"
    assert script.get_revision("0019_holdings_buy_price").down_revision == "0018_custom_assets"


def test_migration_0017_to_0018_backfill_idempotent_and_downgrade(tmp_path):
    db = tmp_path / "base.db"
    _alembic(db, "upgrade", "0017_close_requested_at")
    c = sqlite3.connect(db)
    _insert(c, "users", id=1, username="sara_demo", password_hash="x", sanjeh_token="enc1:abc", car_toman=2850000000)
    _insert(c, "users", id=2, username="no_car", password_hash="x", car_toman=0)
    _insert(c, "users", id=3, username="blank_token", password_hash="x", sanjeh_token="  ", car_toman=0)
    c.commit()
    c.close()
    copy = tmp_path / "copy.db"
    shutil.copy2(db, copy)

    _alembic(copy, "upgrade", "0018_custom_assets")
    c = sqlite3.connect(copy)
    assert c.execute("select username, car_source, car_toman, car_buy_total_toman from users order by id").fetchall() == [
        ("sara_demo", "sanjeh", 2850000000, None), ("no_car", "none", 0, None), ("blank_token", "none", 0, None)]
    cols = {r[1] for r in c.execute("pragma table_info(custom_assets)")}
    assert cols == {"id", "user_id", "name", "group_key", "value_toman", "buy_total_toman", "created_at", "updated_at"}
    c.execute("insert into custom_assets (user_id, name, group_key, value_toman, created_at, updated_at) "
              "values (1, 'سپرده', 'deposit', 1000, '2026-12-01', '2026-12-01')")
    c.commit()
    c.close()

    _alembic(copy, "stamp", "0017_close_requested_at")
    _alembic(copy, "upgrade", "0018_custom_assets")  # idempotent re-run keeps the row
    c = sqlite3.connect(copy)
    assert c.execute("select count(*) from custom_assets").fetchone() == (1,)
    c.close()

    _alembic(copy, "downgrade", "0017_close_requested_at")
    c = sqlite3.connect(copy)
    assert "custom_assets" not in {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
    cols = {r[1] for r in c.execute("pragma table_info(users)")}
    assert "car_source" not in cols and "car_buy_total_toman" not in cols
    assert c.execute("select username, car_toman from users order by id").fetchall() == [
        ("sara_demo", 2850000000), ("no_car", 0), ("blank_token", 0)]
    c.close()


# ---- USDT ------------------------------------------------------------------------------------------

def test_usdt_from_tgju_and_missing_usdt_never_fails_the_fetch(client):
    from tests.test_price_fallback import BONBAST_DOWN, _resp, _run, _seed_stored, _tgju_payload

    _seed_stored()
    payload = _tgju_payload()
    payload["current"]["crypto-tether-irr"] = {"p": "3,000,000", "ts": "x"}
    by_key, _ = _run({**BONBAST_DOWN, "chande.net": _resp(403), "tgju.org": _resp(200, payload)})
    assert by_key["usdt"].price_toman == Decimal("300000")
    by_key, _ = _run({**BONBAST_DOWN, "chande.net": _resp(403), "tgju.org": _resp(200, _tgju_payload())})
    assert "usdt" not in by_key and "usd" in by_key


def test_usdt_row_only_when_priced_or_held_and_saves_to_holdings(alice):
    html = alice.get("/assets").text
    assert 'data-asset-row="usdt"' not in html and 'name="usdt"' not in html
    _price("usdt", "300000")
    html = alice.get("/assets").text
    assert 'data-asset-row="usdt"' in html and "تتر" in html and "/static/logos/usdt.svg" in html
    alice.post("/profile", data={"usdt": "2500", "next": "/assets", "csrf": _csrf(alice, "/assets")})
    from app.models import Holding, User
    from app.portfolio import build_portfolio, load_prices

    with _db() as db:
        u = db.query(User).filter_by(username="alice").one()
        assert db.query(Holding).filter_by(user_id=u.id, asset_key="usdt").one().quantity == Decimal("2500")
        view = build_portfolio(u, load_prices(db))
        row = next(r for r in view.rows if r.key == "usdt")
        assert row.value_toman == Decimal("750000000") and "usdt" not in view.missing_prices
    with _db() as db:  # a held USDT whose price disappears is still listed and reported missing
        from app.models import MarketPrice

        db.query(MarketPrice).filter_by(symbol="usdt").delete()
        db.commit()
    html = alice.get("/assets").text
    assert 'data-asset-row="usdt"' in html and "قیمت روز تتر در دسترس نیست" in html


def test_unheld_unpriced_usdt_is_not_reported_missing():
    from app.models import User
    from app.portfolio import build_portfolio

    assert "usdt" not in build_portfolio(User(username="x", password_hash="x"), {}).missing_prices


# ---- custom assets (web) ---------------------------------------------------------------------------

def test_old_account_looks_the_same_until_a_custom_asset_is_added(alice):
    html = alice.get("/assets").text
    assert 'data-asset-group="custom"' not in html and 'id="group-custom"' not in html
    assert "دارایی دیگر (ارزش دستی)" in html  # only inside the add sheet template
    assert 'data-custom-sheet hidden' in html


def test_add_edit_rename_delete_and_undo(alice):
    r = _add(alice)
    assert r.status_code == 200 and r.json()["ok"]
    _add(alice, "صندوق درآمد ثابت لوتوس", "equity", "۱۸۰٬۰۰۰٬۰۰۰")
    assert _customs() == [("سپردهٔ بانک ملت", "deposit", Decimal("350000000")),
                          ("صندوق درآمد ثابت لوتوس", "equity", Decimal("180000000"))]
    from app.models import CustomAsset

    with _db() as db:
        first = db.query(CustomAsset).order_by(CustomAsset.id).first()
        cid, stamp = first.id, first.updated_at
    t = _csrf(alice, "/assets")
    r = alice.post(f"/assets/custom/{cid}", data={"csrf": t, "name": "سپردهٔ یک‌ساله ملت", "group_key": "deposit",
                                                  "value_toman": "350000000"}, headers=JSON)
    assert r.json()["ok"]
    with _db() as db:
        assert db.get(CustomAsset, cid).updated_at == stamp  # a rename is not a value update
    r = alice.post(f"/assets/custom/{cid}", data={"csrf": t, "name": "سپردهٔ یک‌ساله ملت", "group_key": "property",
                                                  "value_toman": "400000000"}, headers=JSON)
    with _db() as db:
        row = db.get(CustomAsset, cid)
        assert (row.group_key, row.value_toman) == ("property", Decimal("400000000")) and row.updated_at != stamp
    assert len(_customs()) == 2

    r = alice.post(f"/assets/custom/{cid}", data={"csrf": t, "name": "x", "group_key": "deposit", "value_toman": "0"},
                   headers=JSON)
    assert r.status_code == 409 and r.json()["error"] == "zero" and len(_customs()) == 2  # asks first
    r = alice.post(f"/assets/custom/{cid}/delete", data={"csrf": t}, headers=JSON)
    assert r.json()["ok"] and [c[0] for c in _customs()] == ["صندوق درآمد ثابت لوتوس"]
    html = alice.get("/assets").text
    assert "حذف شد" in html and "بازگرداندن" in html and "سپردهٔ یک‌ساله ملت" in html  # undo toast
    r = alice.post("/assets/custom/undo", data={"csrf": t}, headers=JSON)
    assert r.json()["ok"] and r.json()["id"] == cid  # same id: one chart line for the asset
    assert len(_customs()) == 2
    r = alice.post("/assets/custom/undo", data={"csrf": t}, headers=JSON)
    assert r.status_code == 410


def test_zero_with_confirm_deletes_and_no_js_paths_redirect(alice):
    _add(alice)
    from app.models import CustomAsset

    with _db() as db:
        cid = db.query(CustomAsset).one().id
    t = _csrf(alice, "/assets")
    r = alice.post(f"/assets/custom/{cid}", data={"csrf": t, "name": "a", "group_key": "deposit", "value_toman": "0"},
                   follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/assets?custom_zero={cid}#custom-zero"
    page = alice.get(f"/assets?custom_zero={cid}").text
    assert "حذف این دارایی؟" in page and f'action="/assets/custom/{cid}/delete"' in page
    assert 'data-custom-zero hidden' not in page
    r = alice.post(f"/assets/custom/{cid}", data={"csrf": t, "name": "a", "group_key": "deposit", "value_toman": "0",
                                                  "confirm_delete": "1"}, follow_redirects=False)
    assert r.status_code == 303 and _customs() == []
    page = alice.get("/assets?custom=add&group=property").text
    assert 'data-custom-sheet hidden' not in page and 'value="property" checked' in page


@pytest.mark.parametrize("name,group,value,field", [
    ("", "deposit", "1000", "name"),
    ("   ", "deposit", "1000", "name"),
    ("ا" * 41, "deposit", "1000", "name"),
    ("ok", "stocks", "1000", "group_key"),
    ("ok", "deposit", "-5", "value_toman"),
    ("ok", "deposit", "abc", "value_toman"),
    ("ok", "deposit", "", "value_toman"),
    ("ok", "deposit", "0", "value_toman"),
    ("ok", "deposit", "1.234", "value_toman"),
    ("ok", "deposit", "9" * 16, "value_toman"),
])
def test_add_validation(alice, name, group, value, field):
    r = _add(alice, name, group, value)
    assert r.status_code == 422 and field in r.json()["fields"]
    assert _customs() == []


def test_forty_chars_and_thirteen_digits_are_kept_exactly(alice):
    name = "آپارتمان تهرانپارس شمالی – واحد ۴ طبقه د"
    assert len(name) == 40
    assert _add(alice, name, "property", "1234567891234").json()["ok"]
    assert _customs() == [(name, "property", Decimal("1234567891234"))]
    page = with_amounts(alice, "/assets")
    assert name in page and "۱٬۲۳۴٬۵۶۷٬۸۹۱٬۲۳۴" in page


def test_only_own_rows_and_csrf_and_login(alice):
    _add(alice)
    from app.models import CustomAsset

    with _db() as db:
        cid = db.query(CustomAsset).one().id
    bob = _make_user("bob")
    with _db() as db:
        db.add(CustomAsset(user_id=bob, name="مال باب", group_key="other", value_toman=Decimal("5")))
        db.commit()
        bob_cid = db.query(CustomAsset).filter_by(user_id=bob).one().id
    t = _csrf(alice, "/assets")
    r = alice.post(f"/assets/custom/{bob_cid}/delete", data={"csrf": t}, headers=JSON)
    assert r.status_code == 404
    r = alice.post(f"/assets/custom/{bob_cid}", data={"csrf": t, "name": "x", "group_key": "other",
                                                      "value_toman": "9"}, headers=JSON)
    assert r.status_code == 404 and _customs("bob") == [("مال باب", "other", Decimal("5"))]
    assert alice.post(f"/assets/custom/{cid}/delete", data={"csrf": "nope"}).status_code == 400
    alice.cookies.clear()
    r = alice.post(f"/assets/custom/{cid}/delete", data={"csrf": t}, follow_redirects=False)
    assert r.status_code in (302, 303) and len(_customs()) == 1


# ---- totals, snapshots, chart --------------------------------------------------------------------

def test_custom_value_in_total_snapshot_and_not_a_price_move(alice):
    _price("usd", "100000")
    alice.post("/profile", data={"usd": "10", "next": "/assets", "csrf": _csrf(alice, "/assets")})
    _add(alice, value="5000000")
    import json

    from app.dashboard import net_worth_changes
    from app.models import CustomAsset, PortfolioSnapshot, User
    from app.portfolio import build_portfolio, load_prices

    with _db() as db:
        u = db.query(User).filter_by(username="alice").one()
        cid = db.query(CustomAsset).one().id
        view = build_portfolio(u, load_prices(db))
        assert view.total_toman == Decimal("6000000") and view.custom_total == Decimal("5000000")
        snap = db.query(PortfolioSnapshot).filter_by(user_id=u.id).order_by(PortfolioSnapshot.id.desc()).first()
        bd = json.loads(snap.breakdown_json)
        assert bd[f"custom:{cid}"] == "5000000" and bd["total"] == "6000000"
        assert f"custom:{cid}" not in bd["unit_price"]
        old = PortfolioSnapshot(user_id=u.id, taken_at=datetime.now(timezone.utc) - timedelta(hours=24),
                                total_toman=Decimal("1000000"),
                                breakdown_json=json.dumps({"usd": "1000000", "total": "1000000",
                                                           "unit_price": {"usd": "100000"}}))
        changes = net_worth_changes([old], view, Decimal("0"), datetime.now(timezone.utc))
        assert changes["windows"][0]["delta"] == 0  # adding a custom asset is not a price move


def test_masked_html_has_no_custom_amounts_but_names_and_badges(alice):
    _add(alice, value="350000000")
    html = alice.get("/assets").text
    for leak in ("350000000", "۳۵۰٬۰۰۰٬۰۰۰", "350,000,000"):
        assert leak not in html
    assert "سپردهٔ بانک ملت" in html and "دستی" in html and "سپرده بانکی" in html
    section = html[html.index('data-asset-group="custom"'):html.index('data-asset-group="car"')]
    assert section.count('data-mask="portfolio"') == 2  # group total + the row value; CSS hides both when masked
    values = amounts_for(alice, "/assets")
    assert any(v == "۳۵۰٬۰۰۰٬۰۰۰" for v in values.values())


def test_meta_and_stale_hint_after_90_days(alice):
    _add(alice)
    from app.models import CustomAsset

    html = alice.get("/assets").text
    assert "دستی · به‌روزشده" in html and "این ارزش ۳ ماه است به‌روز نشده." not in html
    with _db() as db:
        row = db.query(CustomAsset).one()
        row.updated_at = datetime.now(timezone.utc) - timedelta(days=91)
        db.commit()
    assert "این ارزش ۳ ماه است به‌روز نشده." in alice.get("/assets").text


def test_updated_label_format():
    from app.custom_assets import is_stale, manual_meta, updated_label

    now = datetime.now(timezone.utc)
    assert manual_meta(None) == "دستی"
    assert manual_meta(now).startswith("دستی · به‌روزشده ")
    assert not any(ch.isascii() and ch.isdigit() for ch in updated_label(now))
    assert is_stale(now - timedelta(days=91)) and not is_stale(now - timedelta(days=89))
    assert updated_label(datetime(2026, 12, 2, 12, tzinfo=timezone.utc)).startswith("۱۱ آذر")


# ---- JSON API ----------------------------------------------------------------------------------------

def test_api_crud_undo_and_auth(alice):
    h = {"X-CSRF-Token": _api_csrf(alice)}
    r = alice.post("/api/custom-assets", json={"name": "ملک", "group_key": "property", "value_toman": "4200000000"},
                   headers=h)
    assert r.status_code == 201
    asset = r.json()["asset"]
    assert asset["key"] == f"custom:{asset['id']}" and asset["value"] == "4200000000" and asset["meta"].startswith("دستی")
    r = alice.patch(f"/api/custom-assets/{asset['id']}", json={"value_toman": "4300000000"}, headers=h)
    assert r.json()["asset"]["value"] == "4300000000"
    r = alice.patch(f"/api/custom-assets/{asset['id']}", json={"value_toman": "0"}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "zero"
    r = alice.patch(f"/api/custom-assets/{asset['id']}", json={"name": ""}, headers=h)
    assert r.status_code == 422 and "name" in r.json()["fields"]
    listing = alice.get("/api/custom-assets").json()["custom"]
    assert [a["name"] for a in listing] == ["ملک"]
    assert alice.get("/api/assets").json()["custom"][0]["value"] == "4300000000"
    r = alice.delete(f"/api/custom-assets/{asset['id']}", headers=h)
    assert r.json()["deleted"]["name"] == "ملک" and _customs() == []
    r = alice.post("/api/custom-assets/undo", headers=h)
    assert r.json()["asset"]["id"] == asset["id"] and len(_customs()) == 1
    assert alice.delete(f"/api/custom-assets/{asset['id'] + 99}", headers=h).status_code == 404
    r = alice.post("/api/custom-assets", json={"name": "x", "group_key": "other", "value_toman": "1"})
    assert r.status_code == 400 and len(_customs()) == 1  # no X-CSRF-Token
    alice.cookies.clear()
    assert alice.post("/api/custom-assets", json={}, headers=h).status_code == 401
    assert alice.get("/api/custom-assets").status_code == 401


# ---- manual car --------------------------------------------------------------------------------------

def _user():
    from app.models import User

    db = _db()
    return db, db.query(User).filter_by(username="alice").one()


def test_manual_car_sheet_badge_and_count_one(alice, fake_sanjeh):
    html = alice.get("/assets").text
    assert "ارزش را خودم وارد می‌کنم" in html and "اتصال به سنجه" in html
    r = alice.post("/assets/car/manual", data={"csrf": _csrf(alice, "/assets"), "value_toman": "۹۵۰٬۰۰۰٬۰۰۰"},
                   headers=JSON)
    assert r.json()["ok"] and r.json()["state"] == "manual"
    db, u = _user()
    assert (u.car_source, u.car_toman, u.car_count) == ("manual", Decimal("950000000"), 1) and u.car_fetched_at
    db.close()
    page = with_amounts(alice, "/assets")
    assert 'data-car-state="manual"' in page and "ویرایش ارزش" in page and "دستی · به‌روزشده" in page
    assert "۹۵۰٬۰۰۰٬۰۰۰" in page and "950000000" not in alice.get("/assets").text
    assert fake_sanjeh.calls == []


def test_manual_car_survives_job_and_refresh_and_needs_yes_to_connect(alice, fake_sanjeh):
    t = _csrf(alice, "/assets")
    alice.post("/assets/car/manual", data={"csrf": t, "value_toman": "950000000"})
    from app.jobs import refresh_all_sanjeh_cars, refresh_user_sanjeh_car

    asyncio.run(refresh_all_sanjeh_cars())
    db, u = _user()
    asyncio.run(refresh_user_sanjeh_car(u))  # no token + manual: must not zero the value
    assert (u.car_source, u.car_toman) == ("manual", Decimal("950000000"))
    db.close()
    r = alice.post("/assets/car/connect", data={"csrf": t, "token": "FAKE-OK"}, headers=JSON)
    assert r.status_code == 409 and r.json()["error"] == "manual"  # «نه، دستی بماند» = nothing changes
    assert fake_sanjeh.calls == []
    r = alice.post("/assets/car/connect", data={"csrf": t, "token": "FAKE-OK"}, follow_redirects=False)
    assert r.headers["location"].startswith("/assets?car=ask")
    assert "ارزش سنجه جای عدد دستی بنشیند؟" in alice.get("/assets?car=ask").text
    alice.post("/assets/car/disconnect", data={"csrf": t})  # never clears a manual value
    db, u = _user()
    assert (u.car_source, u.car_toman, u.sanjeh_token) == ("manual", Decimal("950000000"), None)
    db.close()
    r = alice.post("/assets/car/connect", data={"csrf": t, "token": "BAD-1", "replace_manual": "1"}, headers=JSON)
    assert r.status_code == 422
    db, u = _user()
    assert (u.car_source, u.car_toman) == ("manual", Decimal("950000000"))  # a rejected token keeps manual
    db.close()
    r = alice.post("/assets/car/connect", data={"csrf": t, "token": "FAKE-OK", "replace_manual": "1"}, headers=JSON)
    assert r.json()["state"] == "connected"
    db, u = _user()
    assert (u.car_source, u.car_toman, u.car_count) == ("sanjeh", Decimal("2850000000"), 2)
    db.close()
    r = alice.post("/assets/car/manual", data={"csrf": t, "value_toman": "1"}, headers=JSON)
    assert r.status_code == 409  # connected: disconnect first
    alice.post("/assets/car/disconnect", data={"csrf": t})
    db, u = _user()
    assert (u.car_source, u.car_toman) == ("none", Decimal("0"))
    db.close()


def test_manual_car_zero_asks_then_removes(alice):
    t = _csrf(alice, "/assets")
    alice.post("/assets/car/manual", data={"csrf": t, "value_toman": "950000000"})
    r = alice.post("/assets/car/manual", data={"csrf": t, "value_toman": "0"}, headers=JSON)
    assert r.status_code == 409 and r.json()["error"] == "zero"
    r = alice.post("/assets/car/manual", data={"csrf": t, "value_toman": "0"}, follow_redirects=False)
    assert r.headers["location"] == "/assets?car=zero#car-zero"
    assert alice.post("/assets/car/manual", data={"csrf": t, "value_toman": "0", "confirm_delete": "1"},
                      headers=JSON).json()["state"] == "none"
    db, u = _user()
    assert (u.car_source, u.car_toman, u.car_count) == ("none", Decimal("0"), 0)
    db.close()
    r = alice.post("/assets/car/manual", data={"csrf": t, "value_toman": "-1"}, headers=JSON)
    assert r.status_code == 422


def test_api_car_manual_and_assets_car_shape(alice):
    h = {"X-CSRF-Token": _api_csrf(alice)}
    r = alice.post("/api/car/manual", json={"value_toman": "950000000", "count": 1}, headers=h)
    assert r.json()["car"]["source"] == "manual" and r.json()["car"]["value"] == "950000000"
    car = alice.get("/api/assets").json()["car"]
    assert car["source"] == "manual" and car["state"] == "manual" and car["value"] == "950000000" and car["count"] == 1
    assert alice.post("/api/car/manual", json={"value_toman": "1", "count": 0}, headers=h).status_code == 422


# ---- export & delete -----------------------------------------------------------------------------

def test_export_has_own_custom_assets_usdt_and_manual_car(alice):
    from app.models import CustomAsset, Holding

    _add(alice, name="=HYPERLINK(1)", group="other", value="1000")
    bob = _make_user("bob")
    with _db() as db:
        db.add(CustomAsset(user_id=bob, name="BOB-SECRET", group_key="other", value_toman=Decimal("5")))
        db.add(Holding(user_id=_uid(), asset_key="usdt", quantity=Decimal("2500")))
        db.commit()
    alice.post("/assets/car/manual", data={"csrf": _csrf(alice, "/assets"), "value_toman": "950000000"})
    res = alice.post("/profile/export", data={"csrf": _csrf(alice, "/profile")})
    zf = zipfile.ZipFile(io.BytesIO(res.content))
    rows = _read(zf, "custom_assets.csv")
    assert rows[0][:4] == ["نام", "گروه", "ارزش (تومان)", "قیمت خرید (تومان)"]
    assert [r[:4] for r in rows[1:]] == [["'=HYPERLINK(1)", "سایر", "1000", ""]]
    assert b"BOB-SECRET" not in b"".join(zf.read(n) for n in zf.namelist())
    holdings = _read(zf, "holdings.csv")
    assert ["تتر", "2500", "تتر", ""] in holdings and ["ارزش خودرو (دستی)", "950000000", "تومان", ""] in holdings


def test_hard_delete_covers_custom_assets(alice):
    from app.config import DATA_DIR
    from app.user_delete import _user_tables

    conn = sqlite3.connect(DATA_DIR / "inventory.db")
    try:
        assert "custom_assets" in _user_tables(conn)
    finally:
        conn.close()


# ---- static ----------------------------------------------------------------------------------------

def test_static_version_and_scripts():
    from pathlib import Path

    from app.config import STATIC_ASSET_VERSION

    assert STATIC_ASSET_VERSION >= "20261202j"
    root = Path(__file__).resolve().parents[1] / "app"
    js = (root / "static/custom-assets.js").read_text()
    assert "8000" in js and "data-custom-zero-amt" in js
    assert "custom-pick-tpl" in (root / "static/assets-v2.js").read_text()
    assert (root / "static/logos/usdt.svg").exists() and (root / "static/logos/custom.svg").exists()
