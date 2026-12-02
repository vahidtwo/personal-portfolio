"""Car (Sanjeh) card v2 on /assets: connect, refresh, disconnect (+ short undo).

Every route takes CSRF, answers JSON when asked (Accept: application/json) and otherwise redirects back to
/assets (no-JS fallback). GET /assets never calls Sanjeh: only these POSTs and the background jobs do.
"""
from __future__ import annotations

import logging
import time
from decimal import Decimal

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.formatting import format_number, format_toman
from app.jobs import refresh_user_sanjeh_car
from app.models import User, utcnow
from app.portfolio import gain_for
from app.sanjeh import SanjehAuthError, fetch_sanjeh_portfolio
from app.security import csrf_token, get_authenticated_user, redirect_to_login, require_csrf
from app.web import flash, templates

logger = logging.getLogger(__name__)
router = APIRouter()

REFRESH_COOLDOWN_S = 300  # after a SUCCESSFUL refresh: ~1 manual refresh per 5 minutes
RETRY_COOLDOWN_S = 30  # after a failed refresh: «دوباره امتحان کنید» works again soon
UNDO_WINDOW_S = 10
_retry_after_failure: set[int] = set()  # cooldown came from a failed attempt
_next_refresh_at: dict[int, float] = {}  # user id -> monotonic time the next manual refresh is allowed
# single uvicorn worker (Dockerfile --workers 1): undo lives in memory for 10 s, never in the cookie
_pending_undo: dict[int, tuple[float, dict]] = {}

ERR_REJECTED = "سنجه این توکن را نپذیرفت. دوباره از سنجه کپی کنید."
ERR_EMPTY = "توکن API سنجه را بچسبانید."
ERR_FAILED = "سنجه فعلاً پاسخ نمی‌دهد. کمی بعد دوباره امتحان کنید."
ERR_RETRY_SOON = "چند لحظه صبر کنید و دوباره امتحان کنید."
ERR_TOO_SOON = "قیمت همین چند دقیقه پیش گرفته شد. کمی بعد دوباره امتحان کنید."
TOAST_DISCONNECTED = "اتصال سنجه قطع شد."
FLASH_CONNECTED = "به سنجه وصل شد."
FLASH_UNDONE = "اتصال سنجه برگردانده شد."
ERR_MANUAL_ASK = "ارزش سنجه جای عدد دستی بنشیند؟"
FLASH_MANUAL_SAVED = "ارزش خودرو ذخیره شد."
FLASH_MANUAL_REMOVED = "خودرو از دارایی‌ها برداشته شد."


def _ago(dt) -> str | None:  # None -> template shows «نامشخص»
    from datetime import timezone

    from app.dashboard import age_label_fa

    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    label = age_label_fa(utcnow() - dt)
    return "لحظاتی پیش" if label == "لحظاتی" else f"{label} پیش"


def car_state(user: User) -> str:
    if (user.car_source or "none") == "manual":
        return "manual"
    if not user.sanjeh_token:
        return "none"
    if user.sanjeh_status == "rejected":
        return "rejected"
    if user.sanjeh_status == "failed":
        return "fetchfail"
    return "connected"  # 'ok' or NULL (rows from before migration 0004)


def undo_available(user_id: int) -> bool:
    item = _pending_undo.get(user_id)
    if item and item[0] > time.monotonic():
        return True
    _pending_undo.pop(user_id, None)
    return False


def car_context(user: User) -> dict:
    from app.custom_assets import is_stale, manual_meta

    value = Decimal(user.car_toman or 0)
    count = int(user.car_count or 0)
    state = car_state(user)
    shown = state == "manual" or bool(user.sanjeh_token)
    buy = Decimal(user.car_buy_total_toman) if (state == "manual" and user.car_buy_total_toman is not None) else None
    gain = gain_for(value, buy) if state == "manual" else None
    return {
        "car_state": state,
        "car_value_label": format_toman(value) if shown else None,
        "car_value_plain": _plain(value) if state == "manual" else None,
        "car_count_label": format_number(max(count, 1) if state == "manual" else count, 0) if shown else None,
        "car_manual_meta": manual_meta(user.car_fetched_at) if state == "manual" else None,
        "car_stale": state == "manual" and is_stale(user.car_fetched_at),
        "car_ago": _ago(user.car_fetched_at),
        "car_undo": undo_available(user.id),
        "car_buy_plain": _plain(buy) if buy is not None else None,
        "car_gain_label": format_toman(abs(gain)) if gain is not None else None,
        "car_gain_sign": (None if gain is None else ("pos" if gain >= 0 else "neg")),
    }


def _plain(value: Decimal) -> str:
    text = format(Decimal(value), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _wants_json(request: Request) -> bool:
    return "application/json" in (request.headers.get("accept") or "")


def _card_html(request: Request, user: User) -> str:
    tpl = templates.get_template("partials/car_card.html")
    return tpl.render(csrf=csrf_token(request), **car_context(user))


def _ok(request: Request, user: User, message: str | None = None):
    if _wants_json(request):
        return JSONResponse({"ok": True, "state": car_state(user), "html": _card_html(request, user),
                             "message": message})
    if message:
        flash(request, message)
    return RedirectResponse("/assets#group-car", status_code=303)


def _fail(request: Request, user: User, error: str, message: str, *, status: int, sheet: str | None = None):
    if _wants_json(request):
        return JSONResponse({"ok": False, "error": error, "message": message, "state": car_state(user),
                             "html": _card_html(request, user)}, status_code=status)
    if sheet:
        return RedirectResponse(f"/assets?car={sheet}&err={error}#car-sheet", status_code=303)
    flash(request, message, error=True)
    return RedirectResponse("/assets#group-car", status_code=303)


@router.post("/assets/car/connect")
async def car_connect(request: Request, csrf: str = Form(""), token: str = Form(""),
                      replace_manual: str = Form(""), db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    if (user.car_source or "none") == "manual" and replace_manual != "1":
        # «ارزش سنجه جای عدد دستی بنشیند؟» must be answered «بله» first; the manual value is untouched
        return _fail(request, user, "manual", ERR_MANUAL_ASK, status=409, sheet="ask")
    token = token.strip()
    sheet = "replace" if user.sanjeh_token else "connect"
    if not token or len(token) > 128:
        return _fail(request, user, "empty" if not token else "rejected", ERR_EMPTY if not token else ERR_REJECTED,
                     status=422, sheet=sheet)
    # validate with Sanjeh BEFORE saving: a rejected/failed token never replaces the old one
    try:
        portfolio = await fetch_sanjeh_portfolio(token)
    except SanjehAuthError:
        return _fail(request, user, "rejected", ERR_REJECTED, status=422, sheet=sheet)
    except Exception:
        logger.exception("Sanjeh connect check failed for user %s", user.id)
        return _fail(request, user, "failed", ERR_FAILED, status=502, sheet=sheet)
    user.sanjeh_token = token
    user.car_source = "sanjeh"
    user.car_toman = portfolio.total_toman
    user.car_count = portfolio.car_count
    user.car_fetched_at = utcnow()
    user.sanjeh_status = "ok"
    db.commit()
    _pending_undo.pop(user.id, None)
    _next_refresh_at[user.id] = time.monotonic() + REFRESH_COOLDOWN_S  # just fetched successfully
    _retry_after_failure.discard(user.id)
    return _ok(request, user, FLASH_CONNECTED)


@router.post("/assets/car/refresh")
async def car_refresh(request: Request, csrf: str = Form(""), db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    if not user.sanjeh_token:
        return _ok(request, user)
    if time.monotonic() < _next_refresh_at.get(user.id, 0.0):
        msg = ERR_RETRY_SOON if user.id in _retry_after_failure else ERR_TOO_SOON
        return _fail(request, user, "too_soon", msg, status=429)
    # short guard while this attempt runs/after it fails; the 5-minute cooldown starts only on success
    _next_refresh_at[user.id] = time.monotonic() + RETRY_COOLDOWN_S
    _retry_after_failure.add(user.id)
    try:
        await refresh_user_sanjeh_car(user)
    except SanjehAuthError:
        db.commit()  # sanjeh_status = rejected; old value kept
        return _fail(request, user, "rejected", ERR_REJECTED, status=200)
    except Exception:
        logger.exception("Sanjeh manual refresh failed for user %s", user.id)
        db.commit()  # sanjeh_status = failed; old value kept
        return _fail(request, user, "failed", ERR_FAILED, status=200)
    _next_refresh_at[user.id] = time.monotonic() + REFRESH_COOLDOWN_S
    _retry_after_failure.discard(user.id)
    db.commit()
    return _ok(request, user)


@router.post("/assets/car/disconnect")
async def car_disconnect(request: Request, csrf: str = Form(""), db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    if (user.car_source or "none") == "manual":
        return _ok(request, user)  # a manual value is removed from its own sheet, never by a Sanjeh disconnect
    if user.sanjeh_token:
        _pending_undo[user.id] = (time.monotonic() + UNDO_WINDOW_S, {
            "sanjeh_token": user.sanjeh_token, "car_toman": user.car_toman, "car_count": user.car_count,
            "car_fetched_at": user.car_fetched_at, "sanjeh_status": user.sanjeh_status,
            "car_source": user.car_source,
        })
    user.car_source = "none"
    user.sanjeh_token = None
    user.car_toman = Decimal("0")
    user.car_count = 0
    user.car_fetched_at = None
    user.sanjeh_status = None
    db.commit()
    if _wants_json(request):
        return _ok(request, user, TOAST_DISCONNECTED)
    return RedirectResponse("/assets#group-car", status_code=303)  # the toast (with undo) renders server-side


@router.post("/assets/car/undo")
async def car_undo(request: Request, csrf: str = Form(""), db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    item = _pending_undo.pop(user.id, None)
    if not item or item[0] <= time.monotonic() or user.sanjeh_token or (user.car_source or "none") == "manual":
        return _fail(request, user, "expired", "دیگر نمی‌شود برگرداند؛ دوباره وصل شوید.", status=410)
    for key, val in item[1].items():
        setattr(user, key, val)
    db.commit()
    return _ok(request, user, FLASH_UNDONE)


# ---- manual car value («ارزش را خودم وارد می‌کنم») -----------------------------------------------------

_UNSET = object()  # "buy_total_toman not posted" vs. posted empty (None = cost basis cleared)


def set_manual_car(user: User, value: Decimal, count: int = 1, buy_total_toman=_UNSET) -> None:
    """Manual value: one field in the UI (count is always 1 from the client). Zero removes the car."""
    if value == 0:
        user.car_source = "none"
        user.car_toman = Decimal("0")
        user.car_count = 0
        user.car_fetched_at = None
        user.car_buy_total_toman = None  # cost basis goes with the car it belonged to
        return
    user.car_source = "manual"
    user.car_toman = value
    user.car_count = max(int(count or 1), 1)
    user.car_fetched_at = utcnow()  # «به‌روزشده …» for both sources
    if buy_total_toman is not _UNSET:
        user.car_buy_total_toman = buy_total_toman
    _pending_undo.pop(user.id, None)


@router.post("/assets/car/manual")
async def car_manual(request: Request, csrf: str = Form(""), value_toman: str = Form(""),
                     buy_price: str = Form(""), confirm_delete: str = Form(""), db: Session = Depends(get_db)):
    from app.custom_assets import _snapshot, clean_buy_value, clean_value

    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    if user.sanjeh_token and (user.car_source or "none") != "manual":
        return _fail(request, user, "connected", "اول اتصال سنجه را قطع کنید.", status=409)
    value, err = clean_value(value_toman)
    if err:
        return _fail(request, user, "value", err, status=422, sheet="manual")
    buy, buy_err = clean_buy_value(buy_price)
    if buy_err:
        return _fail(request, user, "buy", buy_err, status=422, sheet="manual")
    if value == 0 and confirm_delete != "1":
        if (user.car_source or "none") != "manual":
            return _fail(request, user, "value", "ارزش امروز را وارد کنید.", status=422, sheet="manual")
        if _wants_json(request):
            return JSONResponse({"ok": False, "error": "zero", "state": car_state(user)}, status_code=409)
        return RedirectResponse("/assets?car=zero#car-zero", status_code=303)
    set_manual_car(user, value, buy_total_toman=buy)
    db.commit()
    _snapshot(db, user)
    return _ok(request, user, FLASH_MANUAL_SAVED if value else FLASH_MANUAL_REMOVED)


@router.post("/api/car/manual")
async def api_car_manual(request: Request, db: Session = Depends(get_db)):
    """Native: {value_toman, count, buy_price}. count is accepted for the API shape; the UI always sends 1."""
    from app.custom_assets import _api, _api_user, _snapshot, clean_buy_value, clean_value

    user, err, body = await _api_user(request, db)
    if err:
        return err
    if user.sanjeh_token and (user.car_source or "none") != "manual":
        return _api({"ok": False, "error": "connected"}, 409)
    value, verr = clean_value(body.get("value_toman"))
    if verr:
        return _api({"ok": False, "fields": {"value_toman": verr}}, 422)
    try:
        count = int(body["count"]) if body.get("count") not in (None, "") else 1
    except (TypeError, ValueError):
        return _api({"ok": False, "fields": {"count": "تعداد نامعتبر است."}}, 422)
    if count < 1 or count > 99:
        return _api({"ok": False, "fields": {"count": "تعداد نامعتبر است."}}, 422)
    buy = _UNSET
    if "buy_price" in body:
        buy, buy_err = clean_buy_value(body.get("buy_price"))
        if buy_err:
            return _api({"ok": False, "fields": {"buy_price": buy_err}}, 422)
    set_manual_car(user, value, count, buy_total_toman=buy)
    db.commit()
    _snapshot(db, user)
    return _api({"ok": True, "car": car_api(user)})


def car_api(user: User) -> dict:
    source = user.car_source or "none"
    shown = source == "manual" or bool(user.sanjeh_token)
    at = user.car_fetched_at
    if at is not None and at.tzinfo is None:
        from datetime import timezone

        at = at.replace(tzinfo=timezone.utc)
    value = Decimal(user.car_toman or 0)
    buy = Decimal(user.car_buy_total_toman) if (source == "manual" and user.car_buy_total_toman is not None) else None
    gain = gain_for(value, buy) if source == "manual" else None
    return {
        "source": source,
        "state": car_state(user),
        "value": _plain(value) if shown else None,
        "count": int(user.car_count or 0) if shown else 0,
        "updated_at": at.isoformat() if at else None,
        "buy_total_toman": _plain(buy) if buy is not None else None,
        "gain_toman": _plain(gain) if gain is not None else None,
        "gain_sign": (None if gain is None else ("pos" if gain >= 0 else "neg")),
    }
