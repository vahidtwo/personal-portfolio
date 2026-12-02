"""«دارایی دیگر»: named assets whose toman value the user types (deposit, property, fund, other).

Web form posts live on /assets/custom* (JSON when asked, redirect back to /assets otherwise) and the native
app uses /api/custom-assets*. Both call the same service functions below and only ever touch rows of the
signed-in user. Deleting keeps a short in-memory undo (single uvicorn worker), like the car card.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import jdatetime
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.daily_spend import JALALI_MONTHS
from app.db import get_db
from app.formatting import TEHRAN, format_toman, persian_digits
from app.models import CUSTOM_GROUPS, CUSTOM_NAME_MAX, CustomAsset, User, utcnow
from app.number_input import field_error_message, normalize_number_text, quantity_error
from app.portfolio import CUSTOM_GROUP_LABEL_FA, gain_for
from app.security import get_authenticated_user, redirect_to_login, require_csrf
from app.web import flash

router = APIRouter()

STALE_AFTER = timedelta(days=90)
UNDO_WINDOW_S = 30  # the toast shows 8 s after the page reloads; the server keeps a little slack
VALUE_MAX = Decimal("999999999999999")  # 15 digits: far above any real asset, well inside NUMERIC(20, 2)
_pending_undo: dict[int, tuple[float, dict]] = {}
_UNSET = object()  # "buy_total_toman not posted at all" vs. posted empty (None = cost basis cleared)

ERR_NAME_EMPTY = "نام را وارد کنید."
ERR_NAME_LONG = "نام حداکثر ۴۰ نویسه است."
ERR_GROUP = "گروه را انتخاب کنید."
ERR_VALUE_EMPTY = "ارزش امروز را وارد کنید."
ERR_VALUE_BIG = "این عدد خیلی بزرگ است."
ERR_BUY_BIG = "این عدد خیلی بزرگ است."
ERR_NOT_FOUND = "این دارایی پیدا نشد."
ERR_UNDO_EXPIRED = "دیگر نمی‌شود برگرداند."
STALE_HINT = "این ارزش ۳ ماه است به‌روز نشده."
_SPACES = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


# ---- validation ----------------------------------------------------------------------------------

def clean_name(raw: str | None) -> tuple[str, str | None]:
    name = _SPACES.sub(" ", _CONTROL.sub("", raw or "")).strip()
    if not name:
        return name, ERR_NAME_EMPTY
    if len(name) > CUSTOM_NAME_MAX:
        return name, ERR_NAME_LONG
    return name, None


def clean_group(raw: str | None) -> tuple[str, str | None]:
    key = (raw or "").strip()
    return (key, None) if key in CUSTOM_GROUPS else (key, ERR_GROUP)


def clean_value(raw) -> tuple[Decimal | None, str | None]:
    """Toman value: required, not negative, at most 2 decimals. Zero is valid (it means «delete»)."""
    text = "" if raw is None else str(raw)
    reason = quantity_error(text, 2)
    if reason:
        return None, field_error_message(reason, 2)
    norm = normalize_number_text(text)
    if norm == "":
        return None, ERR_VALUE_EMPTY
    value = abs(Decimal(norm))  # «-0» is the only minus that passes quantity_error
    if value > VALUE_MAX:
        return None, ERR_VALUE_BIG
    return value, None


def clean_buy_value(raw) -> tuple[Decimal | None, str | None]:
    """«قیمت خرید»: optional toman cost basis. Empty text is valid and means «no cost basis» (None)."""
    text = "" if raw is None else str(raw)
    reason = quantity_error(text, 2)
    if reason:
        return None, field_error_message(reason, 2)
    norm = normalize_number_text(text)
    if norm == "":
        return None, None
    value = abs(Decimal(norm))
    if value > VALUE_MAX:
        return None, ERR_BUY_BIG
    return value, None


# ---- display -------------------------------------------------------------------------------------

def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def updated_label(dt: datetime | None) -> str | None:
    """«۱۲ آذر» in Tehran (plus the year when it is not this Jalali year)."""
    dt = _aware(dt)
    if dt is None:
        return None
    local = dt.astimezone(TEHRAN)
    j = jdatetime.date.fromgregorian(date=local.date())
    now_j = jdatetime.date.fromgregorian(date=utcnow().astimezone(TEHRAN).date())
    text = f"{j.day} {JALALI_MONTHS[j.month - 1]}"
    if j.year != now_j.year:
        text += f" {j.year}"
    return persian_digits(text)


def manual_meta(dt: datetime | None) -> str:
    label = updated_label(dt)
    return f"دستی · به‌روزشده {label}" if label else "دستی"


def is_stale(dt: datetime | None, now: datetime | None = None) -> bool:
    dt = _aware(dt)
    return dt is not None and (now or utcnow()) - dt > STALE_AFTER


def _plain(value: Decimal) -> str:
    text = format(Decimal(value), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def asset_json(item: CustomAsset) -> dict:
    """API shape. Values are numbers like every other /api amount; masking stays on the client."""
    value = Decimal(item.value_toman or 0)
    buy = Decimal(item.buy_total_toman) if item.buy_total_toman is not None else None
    gain = gain_for(value, buy)
    return {
        "id": item.id,
        "key": f"custom:{item.id}",
        "name": item.name,
        "group_key": item.group_key,
        "group_fa": CUSTOM_GROUP_LABEL_FA.get(item.group_key, CUSTOM_GROUP_LABEL_FA["other"]),
        "value": _plain(value),
        "value_label": format_toman(value),
        "buy_total_toman": _plain(buy) if buy is not None else None,
        "buy_total_toman_label": format_toman(buy) if buy is not None else None,
        "gain_toman": _plain(gain) if gain is not None else None,
        "gain_toman_label": format_toman(abs(gain)) if gain is not None else None,
        "gain_sign": (None if gain is None else ("pos" if gain >= 0 else "neg")),
        "updated_at": _aware(item.updated_at).isoformat() if item.updated_at else None,
        "meta": manual_meta(item.updated_at),
        "stale": is_stale(item.updated_at),
    }


# ---- service -------------------------------------------------------------------------------------

def own_asset(db: Session, user: User, asset_id: int) -> CustomAsset | None:
    return db.query(CustomAsset).filter(CustomAsset.id == asset_id, CustomAsset.user_id == user.id).first()


def create_asset(db: Session, user: User, name: str, group_key: str, value: Decimal,
                 buy_total_toman: Decimal | None = None) -> CustomAsset:
    now = utcnow()
    item = CustomAsset(user_id=user.id, name=name, group_key=group_key, value_toman=value,
                       buy_total_toman=buy_total_toman, created_at=now, updated_at=now)
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def update_asset(db: Session, item: CustomAsset, *, name: str | None = None, group_key: str | None = None,
                 value: Decimal | None = None, buy_total_toman=_UNSET) -> CustomAsset:
    if name is not None:
        item.name = name
    if group_key is not None:
        item.group_key = group_key
    if value is not None and Decimal(item.value_toman or 0) != value:
        item.value_toman = value
        item.updated_at = utcnow()  # the stale hint follows the value, not a rename
    if buy_total_toman is not _UNSET:
        item.buy_total_toman = buy_total_toman
    db.commit()
    return item


def delete_asset(db: Session, user: User, item: CustomAsset) -> dict:
    data = {
        "id": item.id, "name": item.name, "group_key": item.group_key, "value_toman": item.value_toman,
        "buy_total_toman": item.buy_total_toman, "created_at": item.created_at, "updated_at": item.updated_at,
    }
    db.delete(item)
    db.commit()
    _pending_undo[user.id] = (time.monotonic() + UNDO_WINDOW_S, data)
    return data


def pending_undo(user_id: int) -> dict | None:
    item = _pending_undo.get(user_id)
    if item and item[0] > time.monotonic():
        return item[1]
    _pending_undo.pop(user_id, None)
    return None


def undo_delete(db: Session, user: User) -> CustomAsset | None:
    data = pending_undo(user.id)
    _pending_undo.pop(user.id, None)
    if data is None:
        return None
    fields = {k: v for k, v in data.items() if k != "id"}
    # Same id when it is still free, so the chart keeps one line for this asset.
    free = db.get(CustomAsset, data["id"]) is None
    item = CustomAsset(user_id=user.id, **fields, **({"id": data["id"]} if free else {}))
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def _snapshot(db: Session, user: User) -> None:
    from app.jobs import snapshot_user_with_stored_prices

    db.expire(user)  # reload custom_assets after the write
    snapshot_user_with_stored_prices(db, user)


# ---- web (/assets) -------------------------------------------------------------------------------

def _wants_json(request: Request) -> bool:
    return "application/json" in (request.headers.get("accept") or "")


def _back(anchor: str = "group-custom") -> RedirectResponse:
    return RedirectResponse(f"/assets#{anchor}", status_code=303)


def _form_fail(request: Request, fields: dict[str, str], *, status: int = 422, again: str | None = None):
    if _wants_json(request):
        return JSONResponse({"ok": False, "fields": fields, "message": next(iter(fields.values()))},
                            status_code=status)
    flash(request, next(iter(fields.values())), error=True)
    return RedirectResponse(again or "/assets#group-custom", status_code=303)


def _done(request: Request, message: str | None = None, **extra):
    if _wants_json(request):
        return JSONResponse({"ok": True, "message": message, **extra})
    if message:
        flash(request, message)
    return _back()


@router.post("/assets/custom")
async def web_custom_add(request: Request, csrf: str = Form(""), name: str = Form(""), group_key: str = Form(""),
                         value_toman: str = Form(""), buy_price: str = Form(""), db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    clean, fields = _validated(name, group_key, value_toman, buy_price)
    if not fields and clean["value"] == 0:
        fields["value_toman"] = ERR_VALUE_EMPTY
    if fields:
        return _form_fail(request, fields, again=f"/assets?custom=add&group={clean['group'] or 'deposit'}#custom-sheet")
    item = create_asset(db, user, clean["name"], clean["group"], clean["value"], clean["buy"])
    _snapshot(db, user)
    return _done(request, "دارایی اضافه شد.", id=item.id)


@router.post("/assets/custom/undo")
async def web_custom_undo(request: Request, csrf: str = Form(""), db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    item = undo_delete(db, user)
    if item is None:
        return _form_fail(request, {"undo": ERR_UNDO_EXPIRED}, status=410)
    _snapshot(db, user)
    return _done(request, f"«{item.name}» برگشت.", id=item.id)


@router.post("/assets/custom/{asset_id}")
async def web_custom_edit(request: Request, asset_id: int, csrf: str = Form(""), name: str = Form(""),
                          group_key: str = Form(""), value_toman: str = Form(""), buy_price: str = Form(""),
                          confirm_delete: str = Form(""), db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    item = own_asset(db, user, asset_id)
    if item is None:
        return _form_fail(request, {"id": ERR_NOT_FOUND}, status=404)
    clean, fields = _validated(name, group_key, value_toman, buy_price)
    if fields:
        return _form_fail(request, fields, again=f"/assets?custom=edit&id={item.id}#custom-sheet")
    if clean["value"] == 0:
        if confirm_delete != "1":
            # «حذف این دارایی؟» first, exactly like a priced asset set to zero
            if _wants_json(request):
                return JSONResponse({"ok": False, "error": "zero", "name": item.name}, status_code=409)
            return RedirectResponse(f"/assets?custom_zero={item.id}#custom-zero", status_code=303)
        delete_asset(db, user, item)
        _snapshot(db, user)
        return _done(request, None, deleted=True)
    update_asset(db, item, name=clean["name"], group_key=clean["group"], value=clean["value"], buy_total_toman=clean["buy"])
    _snapshot(db, user)
    return _done(request, "ذخیره شد.", id=item.id)


@router.post("/assets/custom/{asset_id}/delete")
async def web_custom_delete(request: Request, asset_id: int, csrf: str = Form(""), db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    item = own_asset(db, user, asset_id)
    if item is None:
        return _form_fail(request, {"id": ERR_NOT_FOUND}, status=404)
    delete_asset(db, user, item)
    _snapshot(db, user)
    return _done(request, None, deleted=True)  # the undo toast renders on the reloaded page


def _validated(name, group_key, value, buy_price="") -> tuple[dict, dict[str, str]]:
    fields: dict[str, str] = {}
    clean_n, err = clean_name(name)
    if err:
        fields["name"] = err
    clean_g, err = clean_group(group_key)
    if err:
        fields["group_key"] = err
    clean_v, err = clean_value(value)
    if err:
        fields["value_toman"] = err
    clean_b, err = clean_buy_value(buy_price)
    if err:
        fields["buy_price"] = err
    return {"name": clean_n, "group": clean_g if clean_g in CUSTOM_GROUPS else "", "value": clean_v,
           "buy": clean_b}, fields


# ---- JSON API (native app) -----------------------------------------------------------------------

NO_STORE = {"Cache-Control": "no-store, private", "Pragma": "no-cache", "Vary": "Cookie"}


def _api(data: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status_code, headers=NO_STORE)


async def _api_user(request: Request, db: Session) -> tuple[User | None, JSONResponse | None, dict]:
    user = get_authenticated_user(request, db)
    if user is None:
        return None, _api({"error": "login required"}, 401), {}
    require_csrf(request, request.headers.get("x-csrf-token"))
    try:
        body = await request.json() if (await request.body()) else {}
    except ValueError:
        return user, _api({"ok": False, "error": "invalid json"}, 422), {}
    if not isinstance(body, dict):
        return user, _api({"ok": False, "error": "invalid json"}, 422), {}
    return user, None, body


@router.get("/api/custom-assets")
async def api_custom_list(request: Request, db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return _api({"error": "login required"}, 401)
    items = db.query(CustomAsset).filter(CustomAsset.user_id == user.id).order_by(CustomAsset.id).all()
    return _api({"custom": [asset_json(i) for i in items]})


@router.post("/api/custom-assets")
async def api_custom_create(request: Request, db: Session = Depends(get_db)):
    user, err, body = await _api_user(request, db)
    if err:
        return err
    clean, fields = _validated(body.get("name"), body.get("group_key"), body.get("value_toman"),
                               body.get("buy_price"))
    if not fields and clean["value"] == 0:
        fields["value_toman"] = ERR_VALUE_EMPTY
    if fields:
        return _api({"ok": False, "fields": fields}, 422)
    item = create_asset(db, user, clean["name"], clean["group"], clean["value"], clean["buy"])
    _snapshot(db, user)
    return _api({"ok": True, "asset": asset_json(item)}, 201)


@router.post("/api/custom-assets/undo")
async def api_custom_undo(request: Request, db: Session = Depends(get_db)):
    user, err, _body = await _api_user(request, db)
    if err:
        return err
    item = undo_delete(db, user)
    if item is None:
        return _api({"ok": False, "error": "expired", "message": ERR_UNDO_EXPIRED}, 410)
    _snapshot(db, user)
    return _api({"ok": True, "asset": asset_json(item)})


@router.patch("/api/custom-assets/{asset_id}")
async def api_custom_update(request: Request, asset_id: int, db: Session = Depends(get_db)):
    user, err, body = await _api_user(request, db)
    if err:
        return err
    item = own_asset(db, user, asset_id)
    if item is None:
        return _api({"ok": False, "error": "not_found"}, 404)
    fields: dict[str, str] = {}
    name = group = value = None
    buy = _UNSET
    if "name" in body:
        name, e = clean_name(body.get("name"))
        if e:
            fields["name"] = e
    if "group_key" in body:
        group, e = clean_group(body.get("group_key"))
        if e:
            fields["group_key"] = e
    if "value_toman" in body:
        value, e = clean_value(body.get("value_toman"))
        if e:
            fields["value_toman"] = e
        elif value == 0:
            # the client asks «حذف این دارایی؟» and then calls DELETE (which offers undo)
            return _api({"ok": False, "error": "zero", "message": "برای حذف، DELETE بفرستید."}, 409)
    if "buy_price" in body:
        buy, e = clean_buy_value(body.get("buy_price"))
        if e:
            fields["buy_price"] = e
    if fields:
        return _api({"ok": False, "fields": fields}, 422)
    update_asset(db, item, name=name, group_key=group, value=value, buy_total_toman=buy)
    _snapshot(db, user)
    return _api({"ok": True, "asset": asset_json(item)})


@router.delete("/api/custom-assets/{asset_id}")
async def api_custom_delete(request: Request, asset_id: int, db: Session = Depends(get_db)):
    user, err, _body = await _api_user(request, db)
    if err:
        return err
    item = own_asset(db, user, asset_id)
    if item is None:
        return _api({"ok": False, "error": "not_found"}, 404)
    data = asset_json(item)
    delete_asset(db, user, item)
    _snapshot(db, user)
    return _api({"ok": True, "deleted": data, "undo_seconds": UNDO_WINDOW_S})
