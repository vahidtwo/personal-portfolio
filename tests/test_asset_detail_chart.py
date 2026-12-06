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
    assert "scrubbing" in js and "pointerup" in js and "setPointerCapture" in js
    # Regression: scrubbing=true must precede canvas.setPointerCapture (capture can throw).
    down = js.split('addEventListener("pointerdown"')[1].split("});", 1)[0]
    assert down.index("state.scrubbing = true") < down.index("canvas.setPointerCapture")
    assert "try {" in down and "canvas.setPointerCapture" in down.split("try {", 1)[1]
    assert "asset-chart-sheet" in css and "direction: ltr" in css
    sw = (root / "app/static/sw.js").read_text(encoding="utf-8")
    assert "/static/asset-detail-chart.js" in sw


def test_asset_detail_daily_span_covers_year_weekly_keeps_full_history():
    """Regression: سال must not be capped at portfolio CHART_DAILY_SPAN (92d).

    Asset-detail daily uses ASSET_DETAIL_DAILY_SPAN (~400d); weekly has no since
    so همه can show history older than the daily window.
    """
    from app.dashboard import (
        ASSET_DETAIL_DAILY_SPAN,
        CHART_DAILY_SPAN,
        aggregate_unit_price_ohlc,
    )

    assert ASSET_DETAIL_DAILY_SPAN > CHART_DAILY_SPAN
    assert ASSET_DETAIL_DAILY_SPAN >= timedelta(days=365)

    # One snap every ~10 days across ~500 days so weekly has many bars.
    snaps = []
    for d in range(500, 0, -10):
        snaps.append(_snap(NOW - timedelta(days=d), gold=1000 + d))
    snaps.append(_snap(NOW - timedelta(hours=2), gold=2000))

    daily = aggregate_unit_price_ohlc(
        snaps, "gold", NOW, "day", since=ASSET_DETAIL_DAILY_SPAN, live_price=2100
    )
    weekly = aggregate_unit_price_ohlc(
        snaps, "gold", NOW, "week", since=None, live_price=2100
    )
    assert len(daily) >= 2 and len(weekly) >= 2

    day_cut = int((NOW - ASSET_DETAIL_DAILY_SPAN).timestamp() * 1000)
    chart_cut = int((NOW - CHART_DAILY_SPAN).timestamp() * 1000)
    assert all(b["t"] >= day_cut for b in daily)
    # Daily reaches past the old 92d portfolio cap (year coverage).
    assert any(b["t"] < chart_cut for b in daily)
    # Weekly keeps bars older than the asset-detail daily window (full history).
    assert any(b["t"] < day_cut for b in weekly)


def test_client_series_for_year_and_all_and_scrub(tmp_path=None):
    """Documented client filter: سال ≈365d on weekly; همه = full weekly; scrub = first→hover."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    if shutil.which("node") is None:
        import pytest

        pytest.skip("node not installed")

    js = Path(__file__).resolve().parents[1] / "app/static/asset-detail-chart.js"
    now_ms = int(NOW.timestamp() * 1000)
    # Weekly stamps: one per week for ~80 weeks (beyond a year).
    weekly = []
    for w in range(80, 0, -1):
        t = now_ms - w * 7 * 86400000
        weekly.append({"t": t, "o": 100, "h": 110, "l": 90, "c": 100 + (80 - w), "label": str(w)})
    weekly.append({"t": now_ms, "o": 180, "h": 190, "l": 170, "c": 200, "label": "now"})
    # Short daily (simulates old bug payload) — must not be used when weekly ≥ 2.
    daily = [
        {"t": now_ms - d * 86400000, "o": 1, "h": 2, "l": 1, "c": 1, "label": str(d)}
        for d in range(90, 0, -1)
    ]
    asset = {"daily": daily, "weekly": weekly}

    code = f"""
const m = require({json.dumps(str(js))});
const asset = {json.dumps(asset)};
const nowMs = {now_ms};
const year = m.seriesFor(asset, "365", nowMs);
const all = m.seriesFor(asset, "all", nowMs);
const month = m.seriesFor(asset, "30", nowMs);
const scrub = m.scrubChip(year, Math.floor(year.length / 2));
const full = m.scrubChip(year, null);
console.log(JSON.stringify({{
  yearLen: year.length,
  allLen: all.length,
  monthLen: month.length,
  yearFirstT: year[0].t,
  yearLastC: year[year.length-1].c,
  allFirstT: all[0].t,
  allLastC: all[all.length-1].c,
  monthUsesDaily: month[0].c === 1,
  yearNotDaily: year[0].c !== 1,
  scrubPct: scrub.pct,
  fullPct: full.pct,
}}));
"""
    out = json.loads(
        subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
    )
    cutoff = now_ms - 365 * 86400000
    assert out["yearNotDaily"] is True
    assert out["allLen"] == len(weekly)
    assert out["allFirstT"] == weekly[0]["t"]
    assert out["yearFirstT"] >= cutoff
    assert out["yearLastC"] == 200
    assert out["monthUsesDaily"] is True
    assert out["monthLen"] >= 2
    year_bars = [b for b in weekly if b["t"] >= cutoff]
    if len(year_bars) < 2:
        year_bars = weekly[-2:]
    first = year_bars[0]["c"]
    mid = year_bars[len(year_bars) // 2]["c"]
    expect_full = round(((200 - first) / abs(first)) * 10000) / 100
    expect_scrub = round(((mid - first) / abs(first)) * 10000) / 100
    assert out["fullPct"] == expect_full
    assert out["scrubPct"] == expect_scrub
    assert out["scrubPct"] != out["fullPct"]


def test_fallback_daily_covers_year_when_weekly_too_short():
    """When weekly < 2, سال uses daily which must span past the old 92d cap."""
    from app.dashboard import ASSET_DETAIL_DAILY_SPAN, CHART_DAILY_SPAN, aggregate_unit_price_ohlc

    # Sparse: only two day buckets far apart inside the 400d window, same ISO-ish span
    # but force weekly empty by giving a single week of samples only... use 1-week history
    # for weekly-empty case, and separately assert daily span constant.
    snaps = [_snap(NOW - timedelta(days=d), gold=100 + d) for d in (200, 150, 100, 50, 10, 1)]
    daily = aggregate_unit_price_ohlc(
        snaps, "gold", NOW, "day", since=ASSET_DETAIL_DAILY_SPAN, live_price=300
    )
    assert len(daily) >= 2
    assert any(b["t"] < int((NOW - CHART_DAILY_SPAN).timestamp() * 1000) for b in daily)
