"""Market prices from several sources, in order: bonbast -> chande -> tgju -> navasan.

Each source fills only the keys still missing; whatever none has keeps its stored DB price.
"""

from __future__ import annotations

import logging
import re
from decimal import Decimal

import httpx

from app.chande import CHANDE_SYMBOLS, FetchedPrice, fetch_chande_found
from app.config import BONBAST_URL, NAVASAN_API_KEY, NAVASAN_URL, TGJU_URL
from app.db import SessionLocal
from app.models import utcnow
from app.portfolio import OPTIONAL_PRICE_KEYS, load_prices

logger = logging.getLogger(__name__)

_HEADERS = {"Accept": "application/json", "User-Agent": "Mozilla/5.0 (compatible; daraiito/1.0; +https://daraiito.ir)"}

Found = dict[str, tuple[Decimal, str | None]]

# bonbast /json: toman; gold per gram; bitcoin in USD. No silver, eth, sol, ada, doge, matic.
_BONBAST_TOMAN = {
    "usd": "usd1",
    "eur": "eur1",
    "gold": "gol18",
    "coin_emami": "emami1",
    "coin_bahar": "azadi1",
    "coin_half": "azadi1_2",
    "coin_quarter": "azadi1_4",
    "coin_gram": "azadi1g",
}
_BONBAST_USD = {"btc": "bitcoin"}
# The page embeds a short-lived token that its own JS posts to /json.
_BONBAST_PARAM = re.compile(r'param:\s*"([^"]+)"')

# tgju ajax.json: rial prices (per gram for gold/silver); crypto in USD.
_TGJU_RIAL = {
    "usd": "price_dollar_rl",
    "eur": "price_eur",
    "gold": "geram18",
    "coin_emami": "sekee",
    "coin_bahar": "sekeb",
    "coin_half": "nim",
    "coin_quarter": "rob",
    "coin_gram": "gerami",
    "silver": "silver_999",
    "usdt": "crypto-tether-irr",
}
_TGJU_USD = {
    "btc": "crypto-bitcoin",
    "eth": "crypto-ethereum",
    "sol": "crypto-solana",
    "ada": "crypto-cardano",
    "doge": "crypto-dogecoin",
}

# navasan /latest: toman prices; btc/eth in USD. No silver, sol, ada, doge, matic.
_NAVASAN_TOMAN = {
    "usd": "usd_sell",
    "eur": "eur",
    "gold": "18ayar",
    "coin_emami": "sekkeh",
    "coin_bahar": "bahar",
    "coin_half": "nim",
    "coin_quarter": "rob",
    "coin_gram": "gerami",
}
_NAVASAN_USD = {"btc": "btc", "eth": "eth"}


def _dec(raw: object) -> Decimal | None:
    if raw in (None, ""):
        return None
    value = Decimal(str(raw).replace(",", ""))
    return value if value > 0 else None


async def fetch_all_prices() -> list[FetchedPrice]:
    found: Found = {}
    for name, fetch in _SOURCES:
        if len(found) == len(CHANDE_SYMBOLS):
            break
        try:
            got = await fetch()
        except Exception as exc:
            logger.warning("%s prices unavailable (%s)", name, exc)
            continue
        for key, value in got.items():
            found.setdefault(key, value)
    if not found:
        raise ValueError("No price source available")

    fetched_at = utcnow()
    result = [
        FetchedPrice(key=k, symbol=CHANDE_SYMBOLS[k], price_toman=p, source_updated_at=ts, fetched_at=fetched_at)
        for k, (p, ts) in found.items()
    ]
    missing = [k for k in CHANDE_SYMBOLS if k not in found]
    if missing:
        db = SessionLocal()
        try:
            stored = load_prices(db)
        finally:
            db.close()
        for key in list(missing):
            row = stored.get(key)
            if row is None or row.price_toman is None:
                continue
            result.append(
                FetchedPrice(
                    key=key,
                    symbol=CHANDE_SYMBOLS[key],
                    price_toman=Decimal(row.price_toman),
                    source_updated_at=row.source_updated_at,
                    fetched_at=fetched_at,
                )
            )
            missing.remove(key)
            logger.info("No source had %s; kept stored price", key)
    missing = [k for k in missing if k not in OPTIONAL_PRICE_KEYS]  # e.g. USDT: offered only when a feed has it
    if missing:
        raise ValueError("Missing symbols from all price sources: " + ", ".join(missing))
    return result


def _with_usd(found: Found, usd_toman: Decimal, usd_rows: dict[str, tuple[Decimal | None, str | None]]) -> Found:
    for key, (usd, ts) in usd_rows.items():
        if usd is not None:
            found[key] = ((usd * usd_toman).quantize(Decimal("1")), ts)
    return found


async def fetch_bonbast_found() -> Found:
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=_HEADERS) as client:
        page = await client.get(BONBAST_URL)
        page.raise_for_status()
        match = _BONBAST_PARAM.search(page.text)
        if not match:
            raise ValueError("bonbast token not found")
        response = await client.post(
            BONBAST_URL.rstrip("/") + "/json",
            data={"param": match.group(1)},
            headers={"Referer": BONBAST_URL, "X-Requested-With": "XMLHttpRequest"},
        )
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Unexpected bonbast payload")
    ts = str(payload.get("last_modified") or "") or None
    usd_toman = _dec(payload.get("usd1"))
    if usd_toman is None:
        raise ValueError("bonbast USD price missing")
    found: Found = {}
    for key, sym in _BONBAST_TOMAN.items():
        price = _dec(payload.get(sym))
        if price is not None:
            found[key] = (price, ts)
    return _with_usd(found, usd_toman, {k: (_dec(payload.get(sym)), ts) for k, sym in _BONBAST_USD.items()})


async def _get_json(url: str, params: dict | None = None) -> object:
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        response = await client.get(url, params=params, headers=_HEADERS)
        response.raise_for_status()
        return response.json()


async def fetch_tgju_found() -> Found:
    payload = await _get_json(TGJU_URL)
    current = payload.get("current") if isinstance(payload, dict) else None
    if not isinstance(current, dict):
        raise ValueError("Unexpected tgju payload")

    def row(sym: str) -> tuple[Decimal | None, str | None]:
        r = current.get(sym)
        if not isinstance(r, dict):
            return None, None
        return _dec(r.get("p")), (str(r.get("ts") or "") or None)

    usd_rial, _ = row("price_dollar_rl")
    if usd_rial is None:
        raise ValueError("tgju USD price missing")
    usd_toman = usd_rial / 10

    found: Found = {}
    for key, sym in _TGJU_RIAL.items():
        rial, ts = row(sym)
        if rial is not None:
            found[key] = ((rial / 10).quantize(Decimal("1")), ts)
    return _with_usd(found, usd_toman, {k: row(sym) for k, sym in _TGJU_USD.items()})


async def fetch_navasan_found() -> Found:
    if not NAVASAN_API_KEY:
        raise ValueError("NAVASAN_API_KEY is not set")
    payload = await _get_json(NAVASAN_URL, params={"api_key": NAVASAN_API_KEY})
    if not isinstance(payload, dict):
        raise ValueError("Unexpected navasan payload")

    def row(sym: str) -> tuple[Decimal | None, str | None]:
        r = payload.get(sym)
        if not isinstance(r, dict):
            return None, None
        return _dec(r.get("value")), (str(r.get("date") or "") or None)

    usd_toman, _ = row("usd_sell")
    if usd_toman is None:
        raise ValueError("navasan USD price missing")

    found: Found = {}
    for key, sym in _NAVASAN_TOMAN.items():
        price, ts = row(sym)
        if price is not None:
            found[key] = (price, ts)
    return _with_usd(found, usd_toman, {k: row(sym) for k, sym in _NAVASAN_USD.items()})


_SOURCES = (
    ("bonbast", fetch_bonbast_found),
    ("chande", fetch_chande_found),
    ("tgju", fetch_tgju_found),
    ("navasan", fetch_navasan_found),
)
