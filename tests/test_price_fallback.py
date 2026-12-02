"""bonbast → chande → tgju → navasan price chain."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import httpx

TS = "2026-11-29 12:35:32"


def _tgju_payload():
    rial = {
        "price_dollar_rl": "3,047,000",
        "geram18": "267,198,000",
        "sekee": "2,718,900,000",
        "sekeb": "2,620,250,000",
        "nim": "1,438,100,000",
        "rob": "778,300,000",
        "gerami": "390,000,000",
        "silver_999": "4,506,100",
        "price_eur": "3,218,700",
        "crypto-bitcoin": "58746.68",
        "crypto-ethereum": "1626.59",
        "crypto-solana": "69.83",
        "crypto-cardano": "0.14203845",
        "crypto-dogecoin": "0.05596361",
    }
    return {"current": {k: {"p": v, "ts": TS} for k, v in rial.items()}}


def _navasan_payload():
    vals = {"usd_sell": "304700", "eur": "321870", "18ayar": "26719800", "sekkeh": "271890000", "bahar": "262025000",
            "nim": "143810000", "rob": "77830000", "gerami": "39000000", "btc": "58746", "eth": "1626"}
    return {k: {"value": v, "date": "1405-09-08 12:00:00"} for k, v in vals.items()}


def _bonbast_payload():
    return {"usd1": "304000", "eur1": "321000", "gol18": "26686365", "emami1": "272500000", "azadi1": "262000000",
            "azadi1_2": "144000000", "azadi1_4": "78000000", "azadi1g": "39000000", "bitcoin": "58659.75",
            "last_modified": "November 29, 2026 09:09"}


def _run(responses: dict[str, httpx.Response]):
    from app.chande import fetch_chande_prices

    posted = {}

    async def fake_get(url, **kwargs):
        for host, resp in responses.items():
            if host in str(url) and not host.endswith("/json"):
                return resp
        raise AssertionError(url)

    async def fake_post(url, data=None, **kwargs):
        posted["param"] = data["param"]
        return responses["bonbast.com/json"]

    mock_client = AsyncMock()
    mock_client.get = fake_get
    mock_client.post = fake_post
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    with patch("app.chande.httpx.AsyncClient", return_value=mock_client), patch(
        "app.price_sources.httpx.AsyncClient", return_value=mock_client
    ):
        prices = {p.key: p for p in asyncio.run(fetch_chande_prices())}
    return prices, posted


def _resp(status, json=None, text=None):
    req = httpx.Request("GET", "https://x/")
    return httpx.Response(status, text=text, request=req) if text is not None else httpx.Response(status, json=json, request=req)


BONBAST_DOWN = {"bonbast.com": _resp(503)}


def _seed_stored():
    from app.db import SessionLocal
    from app.models import MarketPrice, utcnow

    db = SessionLocal()
    for sym, price in {"matic": "34340", "silver": "450000", "sol": "21000000", "ada": "43000", "doge": "17000"}.items():
        db.merge(MarketPrice(symbol=sym, price_toman=Decimal(price), fetched_at=utcnow()))
    db.commit()
    db.close()


def test_bonbast_and_chande_down_falls_back_to_tgju(client):
    from app.chande import CHANDE_SYMBOLS

    _seed_stored()
    by_key, _ = _run({**BONBAST_DOWN, "chande.net": _resp(403), "tgju.org": _resp(200, _tgju_payload())})
    assert set(by_key) == set(CHANDE_SYMBOLS) - {"usdt"}  # optional: no feed in these fixtures has it
    assert by_key["usd"].price_toman == Decimal("304700")
    assert by_key["eur"].price_toman == Decimal("321870")
    assert by_key["gold"].price_toman == Decimal("26719800")
    assert by_key["coin_emami"].price_toman == Decimal("271890000")
    assert by_key["silver"].price_toman == Decimal("450610")  # silver_999 is rial per gram
    assert by_key["sol"].price_toman == (Decimal("69.83") * Decimal("304700")).quantize(Decimal("1"))
    assert by_key["matic"].price_toman == Decimal("34340")  # not on tgju: stored price kept


def test_bonbast_chande_tgju_down_falls_back_to_navasan(client):
    _seed_stored()
    with patch("app.price_sources.NAVASAN_API_KEY", "k"):
        by_key, _ = _run({
            **BONBAST_DOWN,
            "chande.net": _resp(502),
            "tgju.org": _resp(503),
            "navasan.tech": _resp(200, _navasan_payload()),
        })
    assert by_key["usd"].price_toman == Decimal("304700")
    assert by_key["eur"].price_toman == Decimal("321870")
    assert by_key["coin_gram"].price_toman == Decimal("39000000")
    assert by_key["btc"].price_toman == Decimal("58746") * Decimal("304700")
    assert by_key["silver"].price_toman == Decimal("450000")  # stored


def test_bonbast_first_then_chande_fills_the_rest(client):
    from app.chande import CHANDE_SYMBOLS

    page = '<script>$.post(\'/json\', {param: "abc,tOfmd,2026-11-29-09-07-54"}, function(json){})</script>'
    chande = {"prices": [
        {"symbol": "USD", "priceToman": 999999},  # bonbast already has usd: must not override
        {"symbol": "SILVER", "priceToman": 14000000},
        *({"symbol": s, "priceToman": 1000} for s in ("ETH", "SOL", "ADA", "DOGE", "MATIC")),
    ]}
    by_key, posted = _run({
        "bonbast.com": _resp(200, text=page),
        "bonbast.com/json": _resp(200, _bonbast_payload()),
        "chande.net": _resp(200, chande),
    })
    assert posted["param"] == "abc,tOfmd,2026-11-29-09-07-54"
    assert set(by_key) == set(CHANDE_SYMBOLS) - {"usdt"}  # optional: no feed in these fixtures has it
    assert by_key["usd"].price_toman == Decimal("304000")
    assert by_key["eur"].price_toman == Decimal("321000")
    assert by_key["coin_half"].price_toman == Decimal("144000000")
    assert by_key["btc"].price_toman == (Decimal("58659.75") * Decimal("304000")).quantize(Decimal("1"))
    assert by_key["silver"].price_toman == (Decimal("14000000") / Decimal("31.1034768")).quantize(Decimal("1"))
    assert by_key["matic"].price_toman == Decimal("1000")
