from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.formatting import format_toman
from app.models import MarketPrice, PortfolioSnapshot, User, utcnow

ASSET_ORDER = (
    "gold",
    "coin_emami",
    "coin_bahar",
    "coin_half",
    "coin_quarter",
    "coin_gram",
    "silver",
    "btc",
    "ada",
    "eth",
    "sol",
    "doge",
    "matic",
    "usdt",
    "usd",
    "eur",
    "cash",
    "car",
)

ASSET_LABEL_FA = {
    "gold": "طلا ۱۸ عیار",
    "coin_emami": "سکه امامی",
    "coin_bahar": "سکه بهار آزادی",
    "coin_half": "نیم سکه",
    "coin_quarter": "ربع سکه",
    "coin_gram": "سکه گرمی",
    "silver": "نقره",
    "btc": "بیت‌کوین",
    "ada": "کاردانو",
    "eth": "اتریوم",
    "sol": "سولانا",
    "doge": "دوج‌کوین",
    "matic": "پالیگان",
    "usdt": "تتر",
    "usd": "دلار آمریکا",
    "eur": "یورو",
    "cash": "نقد",
    "car": "خودرو",
}

ASSET_META = {
    "gold": {
        "name_fa": "طلا ۱۸ عیار",
        "name_en": "18k Gold",
        "unit_fa": "گرم",
        "unit_en": "g",
        "qty_attr": "gold_grams",
        "qty_places": 4,
    },
    "coin_emami": {
        "name_fa": "سکه امامی",
        "name_en": "Emami Gold Coin",
        "unit_fa": "عدد",
        "unit_en": "coin",
        "qty_attr": "coin_emami",
        "qty_places": 2,
    },
    "coin_bahar": {
        "name_fa": "سکه بهار آزادی",
        "name_en": "Bahar Azadi Coin",
        "unit_fa": "عدد",
        "unit_en": "coin",
        "qty_attr": "coin_bahar",
        "qty_places": 2,
    },
    "coin_half": {
        "name_fa": "نیم سکه",
        "name_en": "Half Coin",
        "unit_fa": "عدد",
        "unit_en": "coin",
        "qty_attr": "coin_half",
        "qty_places": 2,
    },
    "coin_quarter": {
        "name_fa": "ربع سکه",
        "name_en": "Quarter Coin",
        "unit_fa": "عدد",
        "unit_en": "coin",
        "qty_attr": "coin_quarter",
        "qty_places": 2,
    },
    "coin_gram": {
        "name_fa": "سکه گرمی",
        "name_en": "Gram Coin",
        "unit_fa": "عدد",
        "unit_en": "coin",
        "qty_attr": "coin_gram",
        "qty_places": 2,
    },
    "silver": {
        "name_fa": "نقره",
        "name_en": "Silver",
        "unit_fa": "گرم",
        "unit_en": "g",
        "qty_attr": "silver_grams",
        "qty_places": 4,
    },
    "btc": {
        "name_fa": "بیت‌کوین",
        "name_en": "Bitcoin",
        "unit_fa": "BTC",
        "unit_en": "BTC",
        "qty_attr": "btc",
        "qty_places": 8,
    },
    "ada": {
        "name_fa": "کاردانو",
        "name_en": "Cardano",
        "unit_fa": "ADA",
        "unit_en": "ADA",
        "qty_attr": "ada",
        "qty_places": 4,
    },
    "eth": {
        "name_fa": "اتریوم",
        "name_en": "Ethereum",
        "unit_fa": "ETH",
        "unit_en": "ETH",
        "qty_attr": "eth",
        "qty_places": 8,
    },
    "sol": {
        "name_fa": "سولانا",
        "name_en": "Solana",
        "unit_fa": "SOL",
        "unit_en": "SOL",
        "qty_attr": "sol",
        "qty_places": 4,
    },
    "doge": {
        "name_fa": "دوج‌کوین",
        "name_en": "Dogecoin",
        "unit_fa": "DOGE",
        "unit_en": "DOGE",
        "qty_attr": "doge",
        "qty_places": 4,
    },
    "matic": {
        "name_fa": "پالیگان",
        "name_en": "Polygon",
        "unit_fa": "MATIC",
        "unit_en": "MATIC",
        "qty_attr": "matic",
        "qty_places": 4,
    },
    "usdt": {
        "name_fa": "تتر",
        "name_en": "Tether",
        "unit_fa": "USDT",
        "unit_en": "USDT",
        "qty_attr": "usdt",
        "qty_places": 2,
    },
    "usd": {
        "name_fa": "دلار آمریکا",
        "name_en": "US Dollar",
        "unit_fa": "USD",
        "unit_en": "USD",
        "qty_attr": "usd",
        "qty_places": 2,
    },
    "eur": {
        "name_fa": "یورو",
        "name_en": "Euro",
        "unit_fa": "EUR",
        "unit_en": "EUR",
        "qty_attr": "eur",
        "qty_places": 2,
    },
    "cash": {
        "name_fa": "نقد",
        "name_en": "Cash",
        "unit_fa": "تومان",
        "unit_en": "Toman",
        "qty_attr": "cash_toman",
        "qty_places": 0,
    },
    "car": {
        "name_fa": "خودرو",
        "name_en": "Car",
        "unit_fa": "دستگاه",
        "unit_en": "unit",
        "qty_attr": "car_toman",
        "qty_places": 0,
    },
}

MANUAL_TOman_KEYS = frozenset({"cash"})
# Priced types offered only when a feed carries them: a missing price is not a fetch error and an
# unheld one is not reported as missing.
OPTIONAL_PRICE_KEYS = frozenset({"usdt"})

CUSTOM_GROUP_LABEL_FA = {
    "deposit": "سپرده بانکی",
    "property": "ملک",
    "equity": "سهام و صندوق",
    "other": "سایر",
}
CUSTOM_KEY_PREFIX = "custom:"


UNIT_PRICE_EXCLUDED = frozenset({"cash", "car"})
_UNIT_PRICE_UNIT = {"usd": "دلار", "eur": "یورو"}


def unit_price_parts(key: str, unit_price: Decimal | None) -> dict | None:
    """Today's price for one unit of a market-priced asset, for the muted «قیمت روز» line (not private)."""
    if key in UNIT_PRICE_EXCLUDED or unit_price is None or unit_price <= 0:
        return None
    unit = _UNIT_PRICE_UNIT.get(key, ASSET_META[key]["unit_fa"])
    return {"amount": format_toman(unit_price), "unit": unit, "unit_latin": unit.isascii()}


@dataclass
class AssetRow:
    key: str
    name_fa: str
    name_en: str
    quantity: Decimal
    unit_fa: str
    unit_en: str
    unit_price: Decimal | None
    value_toman: Decimal
    manual: bool
    sanjeh: bool = False
    buy_total_toman: Decimal | None = None
    gain_toman: Decimal | None = None


@dataclass
class CustomRow:
    id: int
    key: str  # stable snapshot key, "custom:<id>"
    name: str
    group_key: str
    group_fa: str
    value_toman: Decimal
    updated_at: datetime | None
    buy_total_toman: Decimal | None = None
    gain_toman: Decimal | None = None


@dataclass
class PortfolioView:
    rows: list[AssetRow]
    total_toman: Decimal
    prices_fetched_at: datetime | None
    missing_prices: list[str]
    custom_rows: list[CustomRow] = field(default_factory=list)

    @property
    def custom_total(self) -> Decimal:
        return sum((r.value_toman for r in self.custom_rows), Decimal("0"))


def load_prices(db: Session) -> dict[str, MarketPrice]:
    return {row.symbol: row for row in db.query(MarketPrice).all()}


def latest_market_prices_fetched_at(prices: dict[str, MarketPrice]) -> datetime | None:
    latest: datetime | None = None
    for row in prices.values():
        at = row.fetched_at
        if at is None:
            continue
        if latest is None or at > latest:
            latest = at
    return latest


def _qty(user: User, key: str) -> Decimal:
    attr = ASSET_META[key]["qty_attr"]
    return Decimal(getattr(user, attr) or 0)


def car_is_manual(user: User) -> bool:
    return (getattr(user, "car_source", None) or "none") == "manual"


def gain_for(value_toman: Decimal, buy_total_toman: Decimal | None) -> Decimal | None:
    """Unrealized gain/loss vs cost basis, or None when no buy price was set (no gain/loss line)."""
    if buy_total_toman is None:
        return None
    return (value_toman - Decimal(buy_total_toman)).quantize(Decimal("1"))


def custom_rows_for(user: User) -> list[CustomRow]:
    rows = []
    for item in getattr(user, "custom_assets", None) or []:
        value = Decimal(item.value_toman or 0).quantize(Decimal("1"))
        buy = Decimal(item.buy_total_toman) if item.buy_total_toman is not None else None
        rows.append(
            CustomRow(
                id=item.id,
                key=f"{CUSTOM_KEY_PREFIX}{item.id}",
                name=item.name,
                group_key=item.group_key,
                group_fa=CUSTOM_GROUP_LABEL_FA.get(item.group_key, CUSTOM_GROUP_LABEL_FA["other"]),
                value_toman=value,
                updated_at=item.updated_at,
                buy_total_toman=buy,
                gain_toman=gain_for(value, buy),
            )
        )
    return rows


def user_has_assets(user: User) -> bool:
    """True if the user has any non-zero holding (quantity or manual toman amount)."""
    if any(r.value_toman > 0 for r in custom_rows_for(user)):
        return True
    for key in ASSET_ORDER:
        if key == "car":
            if (user.car_count or 0) > 0:
                return True
            if Decimal(user.car_toman or 0) > 0:
                return True
            continue
        if _qty(user, key) > 0:
            return True
    return False


def build_portfolio(user: User, prices: dict[str, MarketPrice]) -> PortfolioView:
    rows: list[AssetRow] = []
    missing: list[str] = []
    total = Decimal("0")
    fetched_at = None
    for key in ASSET_ORDER:
        meta = ASSET_META[key]
        if key == "car":
            amount = Decimal(user.car_toman or 0).quantize(Decimal("1"))
            count = int(user.car_count or 0)
            if count <= 0 and amount > 0:
                count = 1
            quantity = Decimal(count) if count > 0 else Decimal("0")
            unit_price = (amount / quantity).quantize(Decimal("1")) if quantity > 0 else None
            from_sanjeh = bool(getattr(user, "sanjeh_token", None)) and not car_is_manual(user)
            # A manual buy price only makes sense for a manual car value (Phase 6 item 5).
            car_buy = Decimal(user.car_buy_total_toman) if (not from_sanjeh and user.car_buy_total_toman is not None) else None
            rows.append(
                AssetRow(
                    key=key,
                    name_fa=meta["name_fa"],
                    name_en=meta["name_en"],
                    quantity=quantity,
                    unit_fa=meta["unit_fa"],
                    unit_en=meta["unit_en"],
                    unit_price=unit_price,
                    value_toman=amount,
                    manual=not from_sanjeh,
                    sanjeh=from_sanjeh,
                    buy_total_toman=car_buy,
                    gain_toman=gain_for(amount, car_buy),
                )
            )
            total += amount
            continue

        if key in MANUAL_TOman_KEYS:
            attr = meta["qty_attr"]
            amount = Decimal(getattr(user, attr) or 0).quantize(Decimal("1"))
            quantity = amount
            unit_price = None
            value = amount
            rows.append(
                AssetRow(
                    key=key,
                    name_fa=meta["name_fa"],
                    name_en=meta["name_en"],
                    quantity=quantity,
                    unit_fa=meta["unit_fa"],
                    unit_en=meta["unit_en"],
                    unit_price=unit_price,
                    value_toman=value,
                    manual=True,
                )
            )
            total += value
            continue

        market = prices.get(key)
        quantity = _qty(user, key)
        unit_price = Decimal(market.price_toman) if market else None
        if market and (fetched_at is None or market.fetched_at > fetched_at):
            fetched_at = market.fetched_at
        if unit_price is None:
            if key not in OPTIONAL_PRICE_KEYS or quantity > 0:
                missing.append(key)
            value = Decimal("0")
        else:
            value = (quantity * unit_price).quantize(Decimal("1"))
        buy = user.get_holding_buy(meta["qty_attr"])
        rows.append(
            AssetRow(
                key=key,
                name_fa=meta["name_fa"],
                name_en=meta["name_en"],
                quantity=quantity,
                unit_fa=meta["unit_fa"],
                unit_en=meta["unit_en"],
                unit_price=unit_price,
                value_toman=value,
                manual=False,
                buy_total_toman=buy,
                gain_toman=gain_for(value, buy),
            )
        )
        total += value

    custom = custom_rows_for(user)
    total += sum((r.value_toman for r in custom), Decimal("0"))
    return PortfolioView(
        rows=rows,
        total_toman=total.quantize(Decimal("1")),
        prices_fetched_at=fetched_at,
        missing_prices=missing,
        custom_rows=custom,
    )


def snapshot_user(db: Session, user: User, prices: dict[str, MarketPrice], taken_at: datetime) -> bool:
    if not user_has_assets(user):
        return False
    view = build_portfolio(user, prices)
    breakdown = {
        row.key: str(row.value_toman) for row in view.rows
    }
    for crow in view.custom_rows:
        breakdown[crow.key] = str(crow.value_toman)
    breakdown["total"] = str(view.total_toman)
    breakdown["unit_price"] = {
        row.key: str(row.unit_price) for row in view.rows if row.unit_price is not None
    }
    db.add(
        PortfolioSnapshot(
            user_id=user.id,
            taken_at=taken_at,
            total_toman=view.total_toman,
            breakdown_json=json.dumps(breakdown, ensure_ascii=False),
        )
    )
    return True


def snapshot_all_users(db: Session, prices: dict[str, MarketPrice]) -> int:
    taken_at = utcnow()
    users = db.query(User).all()
    count = 0
    for user in users:
        if snapshot_user(db, user, prices, taken_at):
            count += 1
    return count
