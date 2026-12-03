"""Phase 1: dedicated Assets page (/assets).

Read-only view over the same data the old profile «دارایی‌ها» tab edited. The form still posts to the
existing POST /profile handler (app.profile.profile_save), so parsing (app.number_input) and saving are
unchanged. No schema changes.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.formatting import format_toman, format_when
from app.custom_assets import is_stale, manual_meta, pending_undo
from app.models import CUSTOM_GROUPS
from app.portfolio import (
    ASSET_META,
    CUSTOM_GROUP_LABEL_FA,
    OPTIONAL_PRICE_KEYS,
    build_portfolio,
    load_prices,
    unit_price_parts,
)
from app.security import get_authenticated_user, redirect_to_login
from app.car_routes import ERR_EMPTY, ERR_FAILED, ERR_REJECTED, car_context
from app.web import pop_flash, render

router = APIRouter()

# Groups shown as cards, in display order. Keys are app.portfolio asset keys; every quantity field of
# the old profile assets form appears exactly once (tests/test_assets_page.py checks this).
ASSET_GROUPS = (
    ("gold", "طلا و سکه", ("gold", "coin_emami", "coin_bahar", "coin_half", "coin_quarter", "coin_gram", "silver")),
    ("fx", "ارز و نقد", ("usd", "eur", "cash")),
    ("crypto", "رمزارز", ("btc", "ada", "eth", "sol", "doge", "matic", "usdt")),
)
# Unit shown inside the quantity box (the dashboard keeps ASSET_META units).
_UNIT_OVERRIDE = {"usd": "دلار", "eur": "یورو"}
_LATIN_UNIT = frozenset({"btc", "ada", "eth", "sol", "doge", "matic", "usdt"})


def _plain(value: Decimal | None) -> str:
    """Plain Latin decimal text for data-* attributes (JS live values only)."""
    if value is None:
        return ""
    text = format(Decimal(value), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def assets_context(user, db: Session, form: dict[str, str], saved: dict[str, str] | None = None,
                   field_errors: dict[str, str] | None = None) -> dict:
    saved = form if saved is None else saved
    field_errors = field_errors or {}
    view = build_portfolio(user, load_prices(db))
    by_key = {row.key: row for row in view.rows}
    groups = []
    for gkey, title, keys in ASSET_GROUPS:
        rows = []
        subtotal = Decimal("0")
        for key in keys:
            meta = ASSET_META[key]
            field = meta["qty_attr"]
            row = by_key[key]
            value_text = form.get(field, "") or ""
            if key in OPTIONAL_PRICE_KEYS and row.unit_price is None and not (saved.get(field) or "").strip():
                continue  # offered only while a price feed carries it (or the user already holds some)
            manual = key == "cash"
            price = Decimal("1") if manual else row.unit_price
            subtotal += row.value_toman
            gain = row.gain_toman
            rows.append(
                {
                    "key": key,
                    "field": field,
                    "name": meta["name_fa"],
                    "symbol": meta["unit_en"] if key in _LATIN_UNIT else "",
                    "unit": _UNIT_OVERRIDE.get(key, meta["unit_fa"]),
                    "unit_latin": key in _LATIN_UNIT,
                    "value": value_text,
                    # visible = saved before, or typed/invalid in this post (keeps the original row visibility)
                    "held": bool(saved.get(field, "").strip()) or value_text.strip() != "" or field in field_errors,
                    "error": field_errors.get(field),
                    "manual": manual,
                    "thousands": manual,
                    "price_plain": _plain(price),
                    "unit_price": unit_price_parts(key, row.unit_price),
                    "value_plain": _plain(row.value_toman),
                    "value_label": format_toman(row.value_toman) if price is not None else None,
                    # «قیمت خرید»: cash has no cost basis (it is money, not a holding with a buy price)
                    "buy_field": None if manual else f"{field}_buy",
                    "buy_plain": None if manual else _plain(row.buy_total_toman),
                    "buy_label": None if (manual or row.buy_total_toman is None) else format_toman(row.buy_total_toman),
                    "gain_plain": None if manual else _plain(gain),
                    "gain_label": None if (manual or gain is None) else format_toman(abs(gain)),
                    "gain_sign": None if (manual or gain is None) else ("pos" if gain >= 0 else "neg"),
                }
            )
        groups.append(
            {
                "key": gkey,
                "title": title,
                "rows": rows,
                "subtotal_plain": _plain(subtotal),
                "subtotal_label": format_toman(subtotal),
            }
        )
    car = by_key["car"]
    custom = [
        {
            "id": c.id,
            "name": c.name,
            "group_key": c.group_key,
            "group_fa": c.group_fa,
            "value_plain": _plain(c.value_toman),
            "value_label": format_toman(c.value_toman),
            "meta": manual_meta(c.updated_at),
            "stale": is_stale(c.updated_at),
            "buy_plain": _plain(c.buy_total_toman),
            "gain_label": format_toman(abs(c.gain_toman)) if c.gain_toman is not None else None,
            "gain_sign": None if c.gain_toman is None else ("pos" if c.gain_toman >= 0 else "neg"),
        }
        for c in view.custom_rows
    ]
    custom_total = view.custom_total
    return {
        "custom_rows": custom,
        "custom_total_plain": _plain(custom_total),
        "custom_total_label": format_toman(custom_total),
        "custom_groups": [(k, CUSTOM_GROUP_LABEL_FA[k]) for k in CUSTOM_GROUPS],
        "asset_groups": groups,
        "assets_total_plain": _plain(view.total_toman),
        "assets_total_label": format_toman(view.total_toman),
        "car_value_plain": _plain(car.value_toman),
        "car_group_label": format_toman(car.value_toman) if car.value_toman > 0 else None,
        "missing_prices": bool(view.missing_prices),
        # only assets the user actually holds (a zero row without a price isn't news)
        "missing_names": [r["name"] for g in groups for r in g["rows"]
                          if r["key"] in view.missing_prices and (saved.get(r["field"]) or "").strip()],
        "has_sanjeh_token": bool(user.sanjeh_token),
        **car_context(user),  # car (Sanjeh) card v2; reads the DB only, never calls Sanjeh
    }


def render_assets(request: Request, db: Session, user, *, form: dict[str, str] | None = None, error: str | None = None,
                  flash_message: str | None = None, flash_error: bool = False, field_errors: dict[str, str] | None = None,
                  field_short: dict[str, str] | None = None):
    from app.profile import holdings_form

    saved = holdings_form(user)
    if form is None:
        form = saved
    else:
        # error re-render: an untouched hidden row posts nothing (FastAPI default "0"); show it empty, not Latin «0»
        form = {k: ("" if (v or "").strip() in ("", "0") and not saved.get(k) else v) for k, v in form.items()}
    return render(
        request,
        "assets.html",
        db,
        error=error,
        flash=flash_message,
        flash_error=flash_error,
        form=form,
        field_errors=field_errors or {},
        field_short=field_short or {},
        car_open=request.query_params.get("car"),
        car_replace=request.query_params.get("replace") == "1",
        car_err={"rejected": ERR_REJECTED, "empty": ERR_EMPTY, "failed": ERR_FAILED}.get(request.query_params.get("err") or ""),
        car_err_manual="ارزش امروز را درست وارد کنید." if request.query_params.get("err") == "value" else None,
        **_custom_sheet(request, user),
        **assets_context(user, db, form, saved=saved, field_errors=field_errors or {}),
    )


@router.get("/assets", response_class=HTMLResponse)
async def assets_page(request: Request, db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    flash_message, flash_error = pop_flash(request)
    return render_assets(request, db, user, flash_message=flash_message, flash_error=flash_error)


def _custom_sheet(request: Request, user) -> dict:
    """No-JS state of the «دارایی دیگر» sheet (?custom=add&group=… / ?custom=edit&id=… / ?custom_zero=…)."""
    q = request.query_params
    mode = q.get("custom")
    edit = None
    if mode == "edit" or q.get("custom_zero"):
        try:
            wanted = int(q.get("id") or q.get("custom_zero") or 0)
        except ValueError:
            wanted = 0
        edit = next((c for c in (user.custom_assets or []) if c.id == wanted), None)
    group = q.get("group") if q.get("group") in CUSTOM_GROUPS else "deposit"
    undo = pending_undo(user.id)
    return {
        "custom_open": "edit" if (mode == "edit" and edit) else ("add" if mode == "add" else None),
        "custom_edit": ({"id": edit.id, "name": edit.name, "group_key": edit.group_key,
                        "buy_plain": _plain(edit.buy_total_toman)} if edit else None),
        "custom_zero": ({"id": edit.id, "name": edit.name,
                         "value_label": format_toman(Decimal(edit.value_toman or 0))}
                        if (q.get("custom_zero") and edit) else None),
        "custom_group": edit.group_key if edit else group,
        "custom_undo": {"name": undo["name"]} if undo else None,
    }
