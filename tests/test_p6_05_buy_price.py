"""Phase 6 item 5: optional «قیمت خرید» (cost basis) and unrealized gain/loss."""

from __future__ import annotations

import io
import shutil
import sqlite3
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

from tests.test_holdings import _csrf, _register, no_network  # noqa: F401
from tests.test_p6_12_export_close import _alembic, _insert, _read

JSON = {"Accept": "application/json"}


def _db():
    from app.db import SessionLocal

    return SessionLocal()


def _uid(username="alice"):
    from app.models import User

    with _db() as db:
        return db.query(User).filter_by(username=username).one().id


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
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "app/migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["0020_push_notifications_enabled"]
    assert script.get_revision("0020_push_notifications_enabled").down_revision == "0019_holdings_buy_price"
    assert script.get_revision("0019_holdings_buy_price").down_revision == "0018_custom_assets"


def test_migration_0018_to_0019_adds_holdings_buy_and_downgrade(tmp_path):
    db = tmp_path / "base.db"
    _alembic(db, "upgrade", "0018_custom_assets")
    c = sqlite3.connect(db)
    _insert(c, "users", id=1, username="sara", password_hash="x")
    c.execute(
        "INSERT INTO holdings (user_id, asset_key, quantity, updated_at) "
        "VALUES (1, 'btc', 0.5, '2026-01-01T00:00:00+00:00')"
    )
    c.commit()
    cols = {r[1] for r in c.execute("PRAGMA table_info(holdings)")}
    assert "buy_total_toman" not in cols
    c.close()
    copy = tmp_path / "copy.db"
    shutil.copy2(db, copy)

    _alembic(copy, "upgrade", "0019_holdings_buy_price")
    c = sqlite3.connect(copy)
    cols = {r[1] for r in c.execute("PRAGMA table_info(holdings)")}
    assert "buy_total_toman" in cols
    assert c.execute("SELECT buy_total_toman FROM holdings WHERE asset_key='btc'").fetchone() == (None,)
    c.close()

    _alembic(copy, "upgrade", "0019_holdings_buy_price")  # idempotent
    _alembic(copy, "downgrade", "0018_custom_assets")
    c = sqlite3.connect(copy)
    cols = {r[1] for r in c.execute("PRAGMA table_info(holdings)")}
    assert "buy_total_toman" not in cols
    c.close()


# ---- gain helper ------------------------------------------------------------------------------------

def test_gain_for_none_when_no_buy_else_value_minus_buy():
    from app.portfolio import gain_for

    assert gain_for(Decimal("100"), None) is None
    assert gain_for(Decimal("100"), Decimal("40")) == Decimal("60")
    assert gain_for(Decimal("100"), Decimal("150")) == Decimal("-50")
    assert gain_for(Decimal("100"), Decimal("100")) == Decimal("0")


# ---- market holdings via /profile -------------------------------------------------------------------

def test_optional_buy_price_set_clear_and_gain_on_assets(alice):
    _price("btc", "1000000000")  # 1 BTC = 1e9 toman
    csrf = _csrf(alice, "/assets")
    # set quantity + buy (cost basis below market → green gain)
    r = alice.post(
        "/profile",
        data={"csrf": csrf, "btc": "1", "btc_buy": "800000000", "next": "/assets"},
        headers=JSON,
        follow_redirects=False,
    )
    assert r.status_code in (200, 303)
    with _db() as db:
        from app.models import User

        u = db.query(User).filter_by(username="alice").one()
        assert u.btc == Decimal("1")
        assert u.get_holding_buy("btc") == Decimal("800000000")

    page = alice.get("/assets")
    assert page.status_code == 200
    assert "نسبت به قیمت خرید" in page.text
    assert "gain-positive" in page.text

    # empty buy clears cost basis (no gain/loss line)
    csrf = _csrf(alice, "/assets")
    alice.post(
        "/profile",
        data={"csrf": csrf, "btc": "1", "btc_buy": "", "next": "/assets"},
        headers=JSON,
        follow_redirects=False,
    )
    with _db() as db:
        from app.models import User

        u = db.query(User).filter_by(username="alice").one()
        assert u.get_holding_buy("btc") is None

    page = alice.get("/assets")
    assert "نسبت به قیمت خرید" not in page.text


def test_buy_price_loss_sign(alice):
    _price("usd", "60000")
    csrf = _csrf(alice, "/assets")
    alice.post(
        "/profile",
        data={"csrf": csrf, "usd": "10", "usd_buy": "800000", "next": "/assets"},
        headers=JSON,
        follow_redirects=False,
    )
    # market value 600_000, buy 800_000 → loss
    page = alice.get("/assets")
    assert "gain-negative" in page.text and "نسبت به قیمت خرید" in page.text


# ---- custom assets ----------------------------------------------------------------------------------

def test_custom_buy_optional_clear_and_gain(alice):
    csrf = _csrf(alice, "/assets")
    r = alice.post(
        "/assets/custom",
        data={"csrf": csrf, "name": "سپرده", "group_key": "deposit", "value_toman": "350000000",
              "buy_price": "300000000"},
        headers=JSON,
        follow_redirects=False,
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    with _db() as db:
        from app.models import CustomAsset

        item = db.query(CustomAsset).one()
        assert item.buy_total_toman == Decimal("300000000")
        cid = item.id

    page = alice.get("/assets")
    assert "gain-positive" in page.text

    r = alice.post(
        f"/assets/custom/{cid}",
        data={"csrf": _csrf(alice, "/assets"), "name": "سپرده", "group_key": "deposit",
              "value_toman": "350000000", "buy_price": ""},
        headers=JSON,
        follow_redirects=False,
    )
    assert r.json()["ok"] is True
    with _db() as db:
        from app.models import CustomAsset

        assert db.get(CustomAsset, cid).buy_total_toman is None

    body = alice.get("/api/custom-assets").json()
    assert body["custom"][0]["buy_total_toman"] is None
    assert body["custom"][0]["gain_toman"] is None


def test_api_custom_buy_price(alice):
    h = {"X-CSRF-Token": _api_csrf(alice)}
    r = alice.post(
        "/api/custom-assets",
        json={"name": "ملک", "group_key": "property", "value_toman": "5000000000", "buy_price": "4500000000"},
        headers=h,
    )
    assert r.status_code == 201
    asset = r.json()["asset"]
    assert asset["buy_total_toman"] == "4500000000"
    assert asset["gain_toman"] == "500000000"
    assert asset["gain_sign"] == "pos"

    cid = asset["id"]
    r = alice.patch(
        f"/api/custom-assets/{cid}",
        json={"buy_price": ""},
        headers=h,
    )
    assert r.status_code == 200
    assert r.json()["asset"]["buy_total_toman"] is None


# ---- manual car -------------------------------------------------------------------------------------

def test_manual_car_buy_and_gain(alice):
    csrf = _csrf(alice, "/assets")
    r = alice.post(
        "/assets/car/manual",
        data={"csrf": csrf, "value_toman": "950000000", "buy_price": "800000000"},
        headers=JSON,
        follow_redirects=False,
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    with _db() as db:
        from app.models import User

        u = db.query(User).filter_by(username="alice").one()
        assert u.car_buy_total_toman == Decimal("800000000")

    page = alice.get("/assets")
    assert 'data-car-buy="800000000"' in page.text
    assert "gain-positive" in page.text

    car = alice.get("/api/assets").json()["car"]
    assert car["buy_total_toman"] == "800000000"
    assert car["gain_toman"] == "150000000"
    assert car["gain_sign"] == "pos"

    # clear buy
    alice.post(
        "/assets/car/manual",
        data={"csrf": _csrf(alice, "/assets"), "value_toman": "950000000", "buy_price": ""},
        headers=JSON,
        follow_redirects=False,
    )
    with _db() as db:
        from app.models import User

        assert db.query(User).filter_by(username="alice").one().car_buy_total_toman is None
    assert alice.get("/api/assets").json()["car"]["gain_toman"] is None


# ---- export -----------------------------------------------------------------------------------------

def test_export_includes_buy_price_columns(alice):
    from app.models import Holding

    with _db() as db:
        db.add(Holding(user_id=_uid(), asset_key="btc", quantity=Decimal("0.5"),
                       buy_total_toman=Decimal("400000000")))
        db.commit()
    r = alice.post(
        "/assets/custom",
        data={"csrf": _csrf(alice, "/assets"), "name": "صندوق", "group_key": "equity",
              "value_toman": "1000", "buy_price": "900"},
        headers=JSON,
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    alice.post(
        "/assets/car/manual",
        data={"csrf": _csrf(alice, "/assets"), "value_toman": "950000000", "buy_price": "800000000"},
        headers=JSON,
    )
    res = alice.post("/profile/export", data={"csrf": _csrf(alice, "/profile")})
    zf = zipfile.ZipFile(io.BytesIO(res.content))
    holdings = _read(zf, "holdings.csv")
    assert holdings[0] == ["دارایی", "مقدار", "واحد", "قیمت خرید (تومان)"]
    assert ["بیت‌کوین", "0.5", "واحد", "400000000"] in holdings
    assert ["ارزش خودرو (دستی)", "950000000", "تومان", "800000000"] in holdings
    customs = _read(zf, "custom_assets.csv")
    assert customs[0][:4] == ["نام", "گروه", "ارزش (تومان)", "قیمت خرید (تومان)"]
    assert ["صندوق", "سهام و صندوق", "1000", "900"] == customs[1][:4]


# ---- static -----------------------------------------------------------------------------------------

def test_static_version_buy_price():
    from app.config import STATIC_ASSET_VERSION

    assert STATIC_ASSET_VERSION >= "20261202m"
    root = Path(__file__).resolve().parents[1] / "app"
    assert "data-asset-buy" in (root / "static/assets-page.js").read_text()
    assert "custom-buy" in (root / "static/custom-assets.js").read_text()
    assert "data-car-buy" in (root / "static/car-card.js").read_text()
    assert "قیمت خرید" in (root / "templates/partials/custom_asset_forms.html").read_text()
    assert "p6-gl" in (root / "static/style.css").read_text()
