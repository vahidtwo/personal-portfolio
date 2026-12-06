"""JSON mirrors of the signed-in tabs for the native Android screens.

Each endpoint calls the same functions the HTML pages and forms use, so web and app show and save the
same thing. GET endpoints write no user data. Settings and spends writes need the session CSRF token
in X-CSRF-Token. No response carries the salary or the salary-derived «مانده»: those stay behind
GET /api/salary, fetched on tap.
"""
from __future__ import annotations

from decimal import Decimal

import jdatetime
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import debt_schedule as ds
from app.assets_page import assets_context
from app.category_style import group_badge
from app.daily_spend import _color_for, categories_for_user, ensure_spend_categories, picker_categories
from app.db import get_db
from app.debts import debt_rows, expense_rows, expense_unpaid_total
from app.firebase_push import device_counts, firebase_admin_ready
from app.formatting import format_toman, format_when, tehran_today
from app.models import Debt, MonthlyExpense
from app.number_input import to_latin_digits
from app.security import get_authenticated_user, is_admin, require_csrf

router = APIRouter(prefix="/api")

NO_STORE = {"Cache-Control": "no-store, private", "Pragma": "no-cache", "Vary": "Cookie"}


def _json(data: dict, status_code: int = 200, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(data, status_code=status_code, headers={**NO_STORE, **(headers or {})})


def _login_required() -> JSONResponse:
    return _json({"error": "login required"}, status_code=401)


def _plain(value) -> str:
    """Exact stored value as plain Latin text for edit fields ('0' for zero)."""
    text = format(Decimal(value or 0), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _input_to_plain(text: str) -> str:
    """A form input value («۲٬۵۰۰٬۰۰۰», «۱٫۵») back to plain Latin text."""
    latin = to_latin_digits(text).replace("٬", "").replace("٫", ".")
    return latin or "0"


def _stored_quantities(user) -> dict[str, str]:
    from app.profile import HOLDING_FORM_FIELDS, holdings_form

    form = holdings_form(user)
    return {name: form[name] for name in HOLDING_FORM_FIELDS}


@router.get("/assets")
async def api_assets(request: Request, db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    form = _stored_quantities(user)
    ctx = assets_context(user, db, form)
    groups = []
    for group in ctx["asset_groups"]:
        rows = []
        for row in group["rows"]:
            rows.append({
                "key": row["key"],
                "field": row["field"],
                "name": row["name"],
                "symbol": row["symbol"],
                "unit": row["unit"],
                "held": row["held"],
                "quantity": _plain(getattr(user, row["field"])),
                "quantity_label": row["value"],
                "unit_price": row["price_plain"] or None,
                "has_price": row["value_label"] is not None,
                "value": row["value_plain"] or "0",
                "value_label": row["value_label"],
                "manual": row["manual"],
                "buy_total_toman": row.get("buy_plain") or None,
                "buy_total_toman_label": row.get("buy_label"),
                "gain_toman": row.get("gain_plain") or None,
                "gain_toman_label": row.get("gain_label"),
                "gain_sign": row.get("gain_sign"),
            })
        held = [r for r in rows if r["held"]]
        groups.append({
            "key": group["key"],
            "title": group["title"],
            "count": len(held),
            "subtotal": group["subtotal_plain"] or "0",
            "subtotal_label": group["subtotal_label"],
            "rows": rows,
        })
    from app.car_routes import car_api

    car_value = Decimal(user.car_toman or 0)
    car_shown = bool(user.sanjeh_token) or ctx["car_state"] == "manual"
    custom = [{
        "id": c["id"], "key": f"custom:{c['id']}", "name": c["name"], "group_key": c["group_key"],
        "group_fa": c["group_fa"], "value": c["value_plain"] or "0", "value_label": c["value_label"],
        "meta": c["meta"], "stale": c["stale"], "manual": True,
        "buy_total_toman": c.get("buy_plain") or None,
        "gain_toman_label": c.get("gain_label"),
        "gain_sign": c.get("gain_sign"),
    } for c in ctx["custom_rows"]]
    return _json({
        "total": ctx["assets_total_plain"] or "0",
        "total_label": ctx["assets_total_label"],
        "groups": groups,
        "custom": custom,
        "custom_total": ctx["custom_total_plain"] or "0",
        "custom_total_label": ctx["custom_total_label"],
        "custom_groups": [{"key": k, "label": label} for k, label in ctx["custom_groups"]],
        "car": {
            "state": ctx["car_state"],
            "value": _plain(car_value) if car_shown else None,
            "value_label": ctx["car_value_label"],
            "count_label": ctx["car_count_label"],
            "ago": ctx["car_ago"],
            "meta": ctx["car_manual_meta"],
            "stale": ctx["car_stale"],
            **{k: v for k, v in car_api(user).items()
               if k in ("source", "count", "updated_at", "buy_total_toman", "gain_toman", "gain_sign")},
        },
        "missing": ctx["missing_names"],
        "empty": not any(g["count"] for g in groups) and not car_shown and not custom,
    })


@router.post("/assets")
async def api_assets_save(request: Request, db: Session = Depends(get_db)):
    """JSON qty/buy save for the native دارایی‌ها screen; same rules as POST /profile (assets form)."""
    from app.number_input import FIELD_ERROR_SHORT_FA, field_error_message, quantity_error
    from app.jobs import snapshot_user_with_stored_prices
    from app.profile import BUY_PRICE_KEYS, HOLDING_FORM_FIELDS, parse_decimal, parse_decimal_text

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    data = await _json_body(request)
    quantities = data.get("quantities") if isinstance(data.get("quantities"), dict) else {}
    buy = data.get("buy") if isinstance(data.get("buy"), dict) else {}
    reasons: dict[str, str] = {}
    cleaned: dict[str, str] = {}
    cleaned_buy: dict[str, str] = {}
    for name in HOLDING_FORM_FIELDS:
        if name not in quantities:
            continue
        raw = _text(quantities, name)
        reason = quantity_error(raw, 2 if name == "cash_toman" else 8)
        if reason:
            reasons[name] = reason
        else:
            cleaned[name] = raw
    for name in BUY_PRICE_KEYS:
        if name not in buy:
            continue
        raw = _text(buy, name)
        reason = quantity_error(raw, 2)
        if reason:
            reasons[f"{name}_buy"] = reason
        else:
            cleaned_buy[name] = raw
    if reasons:
        fields = {
            k: field_error_message(r, 2 if k == "cash_toman" or k.endswith("_buy") else 8)
            for k, r in reasons.items()
        }
        return _json(
            {
                "ok": False,
                "error": "یکی از مقادیر وارد شده نامعتبر است",
                "fields": fields,
                "reasons": reasons,
                "field_short": {k: FIELD_ERROR_SHORT_FA[r] for k, r in reasons.items()},
            },
            status_code=422,
        )
    for name, raw in cleaned.items():
        setattr(user, name, parse_decimal(raw, field=name))
    for name, raw in cleaned_buy.items():
        user.set_holding_buy(name, parse_decimal_text(raw))
    db.commit()
    snapshot_at = snapshot_user_with_stored_prices(db, user)
    return _json({
        "ok": True,
        "title": "ذخیره شد",
        "snapshot_at": snapshot_at.isoformat() if snapshot_at else None,
    })


def _category_rows(db: Session, user, keep_id: int | None = None) -> list[dict]:
    parents, children = categories_for_user(db, user)
    index = {row.id: i for i, row in enumerate(parents)}
    shown_parents, shown_children = picker_categories(parents, children, keep_id)
    out = []
    for parent in shown_parents:
        out.append({
            "id": parent.id,
            "name": parent.name,
            "slug": parent.slug or "",
            "icon": group_badge(parent.icon, parent.name),
            "color": _color_for(parent, index[parent.id]),
            "children": [{"id": c.id, "name": c.name, "slug": c.slug or ""}
                         for c in shown_children if c.parent_id == parent.id],
        })
    return out


@router.get("/categories")
async def api_categories(request: Request, db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    ensure_spend_categories(db, user)
    return _json({"categories": _category_rows(db, user)})


def _month_param(request: Request) -> tuple[str | None, str | None]:
    """?month=YYYY-MM (Jalali), or the web's ?jy=&jm=; anything else means this month."""
    raw = (request.query_params.get("month") or "").strip()
    if raw:
        year, _, month = raw.partition("-")
        return year, month
    return request.query_params.get("jy"), request.query_params.get("jm")


@router.get("/spends")
async def api_spends(request: Request, db: Session = Depends(get_db)):
    from app.spends import daily_view

    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    jy, jm = _month_param(request)
    view = daily_view(db, user, request, jy=jy or "", jm=jm or "")
    groups = []
    for group in view["daily_groups"]:
        groups.append({
            "date": group["date"].isoformat(),
            "label": group["label"],
            "total_label": group["total_label"],
            "rows": [{
                "id": row["id"],
                "date": row["spent_on"].isoformat(),
                "jalali": [row["year"], row["month"], row["day"]],
                "day_label": row["rel_label"],
                "category_id": row["category_id"],
                "parent_id": row["parent_id"] or None,
                "parent_name": row["parent_name"],
                "name": row["name"],
                "icon": row["initial"],
                "color": row["color"],
                "amount": _input_to_plain(row["amount_raw"]),
                "amount_label": row["amount_label"],
                "note": row["note_display"],
                "from_sms": bool(row["from_sms"]),
                "is_sms_bank": bool(row["is_sms_bank"]),
                "category_source": row["category_source"],
            } for row in group["rows"]],
        })
    top = [{"name": s["label"], "parent_id": s["parent_id"], "color": s.get("color"), "share": s["share"], "share_label": s["share_label"],
            "amount_label": s["amount_label"]} for s in view["daily_top"]]
    return _json({
        "year": view["daily_year"],
        "month": view["daily_month"],
        "month_title": view["daily_month_title"],
        "is_current_month": view["daily_is_current_month"],
        "prev": {"year": view["daily_prev_year"], "month": view["daily_prev_month"]},
        "next": {"year": view["daily_next_year"], "month": view["daily_next_month"]},
        "today_label": view["daily_today_label"],
        "month_label": view["daily_month_label"],
        "top": top,
        "rest_count": len(view["daily_rest"]),
        "groups": groups,
        "count_label": view["daily_count_label"],
        "total_count": view["daily_total_count"],
        "page": view["daily_page"],
        "page_count": view["daily_page_count"],
        "has_more": view["daily_has_more"],
        "has_any": view["daily_has_any"],
        "today": view["daily_today_parts"],
        "yesterday": view["daily_yesterday_parts"],
        "month_name": view["daily_month_name"],
        "is_future_month": view["daily_is_future_month"],
        "more_label": view["daily_more_label"],
    })


def _spend_write_fields(data: dict) -> dict[str, str]:
    return {
        "amount_toman": _text(data, "amount_toman"),
        "year": _text(data, "year"),
        "month": _text(data, "month"),
        "day": _text(data, "day"),
        "category_id": _text(data, "category_id"),
        "note": _text(data, "note"),
        "parent_id": _text(data, "parent_id"),
    }


async def _api_spend_write(request: Request, db: Session, spend_id: int | None) -> JSONResponse:
    """JSON create/edit for the native خرج‌ها screen; same validation as POST /profile/spends."""
    from app.spends import apply_spend_write

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    fields = _spend_write_fields(await _json_body(request))
    payload, status, _ = apply_spend_write(
        db, user, spend_id,
        fields["amount_toman"], fields["year"], fields["month"], fields["day"],
        fields["category_id"], fields["note"], fields["parent_id"],
    )
    return _json(payload, status_code=status)


@router.post("/spends")
async def api_spends_create(request: Request, db: Session = Depends(get_db)):
    return await _api_spend_write(request, db, None)


@router.post("/spends/{spend_id}")
async def api_spends_update(spend_id: int, request: Request, db: Session = Depends(get_db)):
    return await _api_spend_write(request, db, spend_id)


@router.post("/spends/{spend_id}/delete")
async def api_spends_delete(spend_id: int, request: Request, db: Session = Depends(get_db)):
    from app.spends import soft_delete_spend

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    payload, status = soft_delete_spend(db, user, spend_id)
    return _json(payload, status_code=status)


def _next_strip(nearest: dict | None) -> dict | None:
    if not nearest:
        return None
    return {
        "date": nearest["date"].togregorian().isoformat(),
        "date_label": nearest["date_label"],
        "days": nearest["days"],
        "chip": nearest["chip"],
        "title": nearest["title"],
        "amount_label": nearest["amount_label"],
        "overdue_count": nearest["overdue_count"],
        "overdue_label": nearest["overdue_label"],
    }


def _debt_json(row: dict) -> dict:
    return {
        "id": row["id"],
        "title": row["display_title"],
        "active": row["active"],
        "months_left": row["months_left"],
        "months_label": row["months_label"],
        "monthly": row["monthly_orig"],
        "monthly_label": row["monthly_label"],
        "remaining_label": row["total_label"],
        "due": [int(row["due_year"]), int(row["due_month"]), int(row["due_day"])],
        "next_label": row["next_label"],
        "next_short": row["next_short"],
        "days": row["days"],
        "end_label": row["end_label"],
        "overdue": row["overdue"],
        "overdue_label": row["overdue_label"],
        "missed": row["missed"],
        "badge": row["badge"],
        "badge_label": row["badge_label"],
        "reminder_days_before": int(row["reminder_days_before"]),
    }


def _expense_json(row: dict) -> dict:
    return {
        "id": row["id"],
        "title": row["display_title"],
        "amount": row["amount_orig"],
        "amount_label": row["amount_label"],
        "due_day": int(row["due_day"]),
        "day_label": row["day_label"],
        "next_label": row["next_label"],
        "paid_this_month": row["paid_this_month"],
        "overdue": row["overdue"],
    }


@router.get("/debts")
async def api_debts(request: Request, db: Session = Depends(get_db)):
    """Summary «این ماه» and the loans. The salary «مانده» tile is not here: it comes from /api/salary."""
    from app.formatting import tehran_today

    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    today = tehran_today()
    debts = db.query(Debt).filter(Debt.user_id == user.id, Debt.deleted_at.is_(None)).all()
    items = db.query(MonthlyExpense).filter(MonthlyExpense.user_id == user.id).all()
    rows, total, _ = debt_rows(debts, today)
    installment, installment_overdue = ds.month_due(debts, today)
    expense_total = sum((Decimal(i.amount_toman) for i in items), Decimal("0"))
    return _json({
        "summary": {
            "installments_label": format_toman(installment),
            "installments_overdue_label": format_toman(installment_overdue) if installment_overdue else None,
            "month_installments_label": format_toman(ds.this_month_installments(debts, today)),
            "expenses_label": format_toman(expense_total),
            "total_label": format_toman(total),
        },
        "next": _next_strip(ds.soonest(debts, today)),
        "active_count": sum(1 for r in rows if r["active"]),
        "debts": [_debt_json(r) for r in rows],
        "empty": not rows and not items,
    })


@router.get("/expenses")
async def api_expenses(request: Request, db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    today = tehran_today()
    items = db.query(MonthlyExpense).filter(MonthlyExpense.user_id == user.id).all()
    total = sum((Decimal(i.amount_toman) for i in items), Decimal("0"))
    unpaid = expense_unpaid_total(items, today)
    rows = expense_rows(items, today)
    return _json({
        "total_label": format_toman(total),
        "unpaid_this_month_label": format_toman(unpaid),
        "all_paid": bool(rows) and all(r["paid_this_month"] for r in rows),
        "expenses": [_expense_json(r) for r in rows],
    })


@router.get("/settings")
async def api_settings(request: Request, db: Session = Depends(get_db)):
    """Account fields and switches. Nothing about the salary, not even whether one is saved."""
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    return _json({
        "account": {"full_name": user.full_name or "", "username": user.username, "mobile": user.mobile or ""},
        "has_mcp_token": bool(user.mcp_token_hash),
        "is_admin": is_admin(user),
        "car_connected": bool(user.sanjeh_token),
        "car_fetched_label": format_when(user.car_fetched_at) if user.sanjeh_token else None,
        "push": {"server": firebase_admin_ready(), "devices": device_counts(db, user.id)},
    })


async def _json_body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _text(data: dict, key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ("" if value is None else str(value))


async def _settings_write(request: Request, db: Session, section: str) -> JSONResponse:
    """Same validation, error copy and saved columns as POST /profile/account for that section.
    The request body is never logged and the response never echoes a password or the salary."""
    from app.profile import SAVED_FA, CurrentPasswordLocked, settings_section_changes
    from app.security import rotate_session

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    data = await _json_body(request)
    full_name = _text(data, "full_name").strip()[:80] if section == "account" else ""
    try:
        errors, changes = settings_section_changes(
            db, user, section,
            full_name=full_name,
            username=_text(data, "username"),
            mobile=_text(data, "mobile"),
            salary_toman=_text(data, "salary_toman"),
            current_password=_text(data, "current_password"),
            new_password=_text(data, "new_password"),
        )
    except CurrentPasswordLocked as locked:
        return _json(
            {"ok": False, "errors": {"current_password": locked.message}, "retry_after": locked.retry_after},
            status_code=429, headers={"Retry-After": str(locked.retry_after)},
        )
    if errors:
        return _json({"ok": False, "errors": errors}, status_code=422)
    for key, value in changes.items():
        setattr(user, key, value)
    db.commit()
    if "password_hash" in changes:
        rotate_session(request, user)
    title, detail = SAVED_FA[section]
    body = {"ok": True, "title": title, "detail": detail}
    if section == "account":
        body["account"] = {"full_name": user.full_name or "", "username": user.username, "mobile": user.mobile or ""}
    return _json(body)


@router.api_route("/settings/account", methods=["PATCH", "POST"])
async def api_settings_account(request: Request, db: Session = Depends(get_db)):
    return await _settings_write(request, db, "account")


@router.post("/settings/password")
async def api_settings_password(request: Request, db: Session = Depends(get_db)):
    return await _settings_write(request, db, "password")


@router.api_route("/settings/salary", methods=["PATCH", "POST"])
async def api_settings_salary(request: Request, db: Session = Depends(get_db)):
    return await _settings_write(request, db, "salary")
