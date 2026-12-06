"""Asset detail chart: unit-price OHLC from snapshots + tap-to-open sheet chrome."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from tests.amounts_helper import amounts_for
from tests.test_holdings import _csrf, _register, no_network  # noqa: F401
from tests.test_phase0_ui import _set_price


NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _snap(at: datetime, **unit_prices):
    bd = {"total": "1", "unit_price": {k: str(v) for k, v in unit_prices.items()}}
    return SimpleNamespace(taken_at=at, breakdown_json=json.dumps(bd), total_toman=Decimal("1"))


def test_aggregate_unit_price_ohlc_day_buckets():
    from app.dashboard import aggregate_unit_price_ohlc

    d1 = NOW - timedelta(days=2)
    d0 = NOW - timedelta(days=1)
    snaps = [
        _snap(d1.replace(hour=8), gold=100),
        _snap(d1.replace(hour=18), gold=120),
        _snap(d0.replace(hour=10), gold=110),
        _snap(d0.replace(hour=20), gold=130),
        _snap(NOW - timedelta(hours=1), gold=140),
    ]
    bars = aggregate_unit_price_ohlc(snaps, "gold", NOW, "day", live_price=150)
    assert len(bars) == 3
    assert bars[0]["o"] == 100 and bars[0]["h"] == 120 and bars[0]["l"] == 100 and bars[0]["c"] == 120
    assert bars[1]["o"] == 110 and bars[1]["h"] == 130 and bars[1]["l"] == 110 and bars[1]["c"] == 130
    assert bars[2]["o"] == 140 and bars[2]["h"] == 150 and bars[2]["l"] == 140 and bars[2]["c"] == 150
    assert bars[2]["t"] == int(NOW.timestamp() * 1000)
    assert all("label" in b for b in bars)


def test_aggregate_unit_price_ohlc_sparse_empty():
    from app.dashboard import aggregate_unit_price_ohlc

    assert aggregate_unit_price_ohlc([], "gold", NOW, "day", live_price=100) == []
    one_day = [_snap(NOW - timedelta(days=1), gold=100)]
    assert len(aggregate_unit_price_ohlc(one_day, "gold", NOW, "day", live_price=110)) == 2
    assert aggregate_unit_price_ohlc([], "btc", NOW, "day", live_price=1) == []


def test_aggregate_respects_since_and_skips_missing_key():
    from app.dashboard import CHART_DAILY_SPAN, aggregate_unit_price_ohlc

    old = NOW - CHART_DAILY_SPAN - timedelta(days=5)
    snaps = [
        _snap(old, gold=50),
        _snap(NOW - timedelta(days=3), gold=80, btc=1),
        _snap(NOW - timedelta(days=2), btc=2),
        _snap(NOW - timedelta(days=1), gold=90),
    ]
    bars = aggregate_unit_price_ohlc(snaps, "gold", NOW, "day", since=CHART_DAILY_SPAN, live_price=100)
    assert len(bars) == 3
    assert bars[0]["c"] == 80
    assert all(b["t"] >= int((NOW - CHART_DAILY_SPAN).timestamp() * 1000) for b in bars)


def test_dashboard_embeds_asset_detail_chart_sheet(client, no_network):
    from app.db import SessionLocal
    from app.models import PortfolioSnapshot, User

    _register(client, "chartuser")
    client.post("/profile", data={"gold_grams": "1", "csrf": _csrf(client)})
    _set_price("gold", "1000000")

    db = SessionLocal()
    user = db.query(User).filter(User.username == "chartuser").one()
    for d in range(5, 0, -1):
        at = (NOW - timedelta(days=d)).replace(tzinfo=None)
        bd = {"total": "1000000", "gold": "1000000", "unit_price": {"gold": str(900000 + d * 1000)}}
        db.add(
            PortfolioSnapshot(
                user_id=user.id,
                taken_at=at,
                total_toman=Decimal("1000000"),
                breakdown_json=json.dumps(bd),
            )
        )
    db.commit()
    db.close()

    html = client.get("/dashboard").text
    assert 'id="asset-chart-sheet"' in html
    assert 'data-asset-chart="gold"' in html
    assert "asset-detail-chart.js" in html
    assert 'data-adc-mode="line"' in html and 'data-adc-mode="candle"' in html
    assert 'data-adc-range="30"' in html
    assert 'data-asset-chart="cash"' not in html


def test_asset_detail_chart_payload_via_amounts(client, no_network):
    from app.db import SessionLocal
    from app.models import PortfolioSnapshot, User

    _register(client, "ohlcuser")
    client.post("/profile", data={"gold_grams": "2", "csrf": _csrf(client)})
    _set_price("gold", "4210000")

    db = SessionLocal()
    user = db.query(User).filter(User.username == "ohlcuser").one()
    for d in range(10, 0, -1):
        at = (NOW - timedelta(days=d)).replace(tzinfo=None)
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

    assert client.get("/dashboard").status_code == 200
    payload = amounts_for(client, "/dashboard")["asset-detail-chart"]
    assert "gold" in payload["assets"]
    gold = payload["assets"]["gold"]
    assert gold["price"] == 4210000
    assert len(gold["daily"]) >= 2
    assert set(gold["daily"][0]) >= {"t", "o", "h", "l", "c", "label"}
    assert gold["daily"][-1]["c"] == 4210000


def test_js_and_css_ship_minimal_controls():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    js = (root / "app/static/asset-detail-chart.js").read_text(encoding="utf-8")
    css = (root / "app/static/style.css").read_text(encoding="utf-8")
    assert "data-adc-mode" in js and "candle" in js and "line" in js
    assert "asset-chart-sheet" in css and "direction: ltr" in css
    sw = (root / "app/static/sw.js").read_text(encoding="utf-8")
    assert "/static/asset-detail-chart.js" in sw
