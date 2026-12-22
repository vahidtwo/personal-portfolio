"""JSON mirrors of the signed-in tabs for the native Android screens.

Each endpoint calls the same functions the HTML pages and forms use, so web and app show and save the
same thing. GET endpoints write no user data. Settings and spends writes need the session CSRF token
in X-CSRF-Token. No response carries the salary or the salary-derived «مانده»: those stay behind
GET /api/salary, fetched on tap.
"""
from __future__ import annotations

import json
import secrets
from decimal import Decimal

import jdatetime
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import debt_schedule as ds
from app.assets_page import assets_context
from app.category_style import group_badge
from app.config import PUBLIC_BASE_URL
from app.daily_spend import _color_for, categories_for_user, ensure_spend_categories, picker_categories
from app.db import get_db
from app.debts import debt_rows, expense_rows, expense_unpaid_total
from app.firebase_android import android_push_config
from app.firebase_push import device_counts, firebase_admin_ready
from app.formatting import format_toman, format_when, tehran_today
from app.mcp_http import hash_mcp_token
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


@router.get("/assets/chart")
async def api_assets_chart(request: Request, db: Session = Depends(get_db)):
    """Per-asset unit-price OHLC for the native asset detail chart (same payload as the web sheet)."""
    from app import dashboard as dash
    from app.portfolio import build_portfolio, load_prices

    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    prices = load_prices(db)
    view = build_portfolio(user, prices)
    return _json(dash.build_asset_detail_chart_data(db, user.id, view))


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

    def category_bars(rows):
        return [
            {
                "name": row["label"],
                "parent_id": row["parent_id"],
                "color": row.get("color"),
                "share": row["share"],
                "share_label": row["share_label"],
                "amount_label": row["amount_label"],
            }
            for row in rows
        ]

    return _json({
        "year": view["daily_year"],
        "month": view["daily_month"],
        "month_title": view["daily_month_title"],
        "is_current_month": view["daily_is_current_month"],
        "prev": {"year": view["daily_prev_year"], "month": view["daily_prev_month"]},
        "next": {"year": view["daily_next_year"], "month": view["daily_next_month"]},
        "today_label": view["daily_today_label"],
        "month_label": view["daily_month_label"],
        "budget": view["daily_budget"],
        "review": view["daily_review"],
        "category_label": view["daily_category"].name if view["daily_category"] else None,
        "top": category_bars(view["daily_top"]),
        "rest": category_bars(view["daily_rest"]),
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


@router.post("/spends/budget")
async def api_spend_budget(request: Request, db: Session = Depends(get_db)):
    from app.spend_budgets import budget_month, write_budget

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    data = await _json_body(request)
    try:
        year, month = budget_month(_text(data, "year"), _text(data, "month"))
        write_budget(db, user.id, year, month, _text(data, "scope"), _text(data, "amount_toman"), _text(data, "action"))
    except ValueError as exc:
        return _json({"ok": False, "error": str(exc)}, status_code=422)
    return _json({"ok": True})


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
    """Merged بدهی‌ها tab for native: summary, loans, monthly expenses. Salary «مانده» stays on GET /api/salary."""
    from app.debts import REMINDER_OPTIONS, month_installments
    from app.formatting import tehran_today

    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    today = tehran_today()
    debts = db.query(Debt).filter(Debt.user_id == user.id, Debt.deleted_at.is_(None)).all()
    items = db.query(MonthlyExpense).filter(MonthlyExpense.user_id == user.id).all()
    rows, total, _ = debt_rows(debts, today)
    exp_rows = expense_rows(items, today)
    installment, installment_overdue = ds.month_due(debts, today)
    expense_total = sum((Decimal(i.amount_toman) for i in items), Decimal("0"))
    unpaid = expense_unpaid_total(items, today)
    return _json({
        "summary": {
            "installments_label": format_toman(installment),
            "installments_overdue_label": format_toman(installment_overdue) if installment_overdue else None,
            "month_installments_label": format_toman(month_installments(db, debts, today)),
            "expenses_label": format_toman(expense_total),
            "total_label": format_toman(total),
        },
        "unpaid_this_month_label": format_toman(unpaid),
        "all_expenses_paid": bool(exp_rows) and all(r["paid_this_month"] for r in exp_rows),
        "next": _next_strip(ds.soonest(debts, today)),
        "active_count": sum(1 for r in rows if r["active"]),
        "debts": [_debt_json(r) for r in rows],
        "expenses": [_expense_json(r) for r in exp_rows],
        "empty": not rows and not items,
        "empty_debts": not rows,
        "empty_expenses": not items,
        "reminder_options": [[value, label] for value, label in REMINDER_OPTIONS],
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


def _owned_debt_api(db: Session, user, debt_id: int) -> Debt | None:
    debt = db.get(Debt, debt_id)
    return debt if debt is not None and debt.user_id == user.id and debt.deleted_at is None else None


def _owned_expense_api(db: Session, user, expense_id: int) -> MonthlyExpense | None:
    item = db.get(MonthlyExpense, expense_id)
    return item if item is not None and item.user_id == user.id else None


async def _api_debt_write(request: Request, db: Session, debt_id: int | None) -> JSONResponse:
    """JSON create/edit for native بدهی‌ها; same validation as POST /profile/debts."""
    from app.debt_validation import reminder_error, summary_fa, validate_debt
    from app.debts import _debt_form

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    data = await _json_body(request)
    title = _text(data, "title")
    monthly = _text(data, "monthly_toman")
    months = _text(data, "months_left")
    due_year = _text(data, "due_year")
    due_month = _text(data, "due_month")
    due_day = _text(data, "due_day")
    reminder_raw = data.get("reminder_days_before")
    reminder_sent = "reminder_days_before" in data
    form = _debt_form(
        title, monthly, months, due_year, due_month, due_day,
        "" if reminder_raw is None else _text(data, "reminder_days_before"),
    )
    existing = None
    debt = None
    if debt_id is not None:
        debt = _owned_debt_api(db, user, debt_id)
        if debt is None:
            return _json({"ok": False, "error": "بدهی پیدا نشد.", "fields": {}}, status_code=404)
        existing = Decimal(debt.monthly_toman)
    errors, v = validate_debt(monthly, months, due_year, due_month, due_day, existing)
    reminder = None
    if reminder_sent:
        rem_err, reminder = reminder_error("" if reminder_raw is None else _text(data, "reminder_days_before"))
        if rem_err:
            errors = {**errors, "reminder_days_before": rem_err}
    if errors:
        return _json(
            {"ok": False, "error": summary_fa(len(errors)), "fields": errors},
            status_code=422,
        )
    if debt is None:
        debt = Debt(
            user_id=user.id, title=form["title"], monthly_toman=v["monthly"], months_left=v["months"],
            due_year=v["year"], due_month=v["month"], due_day=v["day"],
            reminder_days_before=reminder if reminder_sent else None,
        )
        db.add(debt)
        title_msg = "قسط اضافه شد"
    else:
        debt.title = form["title"]
        debt.monthly_toman = v["monthly"]
        debt.months_left = v["months"]
        debt.due_year, debt.due_month, debt.due_day = v["year"], v["month"], v["day"]
        if reminder_sent:
            debt.reminder_days_before = reminder
        title_msg = "تغییرات ذخیره شد"
    db.commit()
    return _json({"ok": True, "id": debt.id, "title": title_msg})


@router.post("/debts")
async def api_debts_create(request: Request, db: Session = Depends(get_db)):
    return await _api_debt_write(request, db, None)


@router.post("/debts/{debt_id}")
async def api_debts_update(debt_id: int, request: Request, db: Session = Depends(get_db)):
    return await _api_debt_write(request, db, debt_id)


@router.post("/debts/{debt_id}/delete")
async def api_debts_delete(debt_id: int, request: Request, db: Session = Depends(get_db)):
    from app.models import DueReminder, utcnow

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    debt = _owned_debt_api(db, user, debt_id)
    if debt is None:
        return _json({"ok": False, "error": "بدهی پیدا نشد.", "fields": {}}, status_code=404)
    db.query(DueReminder).filter(DueReminder.debt_id == debt.id).delete(synchronize_session=False)
    debt.deleted_at = utcnow()
    db.commit()
    return _json({"ok": True, "id": debt.id, "title": "قسط حذف شد"})


@router.post("/debts/{debt_id}/paid")
async def api_debts_paid(debt_id: int, request: Request, db: Session = Depends(get_db)):
    """JSON «پرداخت شد، یک قسط کم کن»; body.expect must match months_left the user saw."""
    from app.debts import _state
    from app.models import DebtPayment

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    debt = _owned_debt_api(db, user, debt_id)
    if debt is None:
        return _json({"ok": False, "error": "بدهی پیدا نشد.", "fields": {}}, status_code=404)
    data = await _json_body(request)
    expect = _text(data, "expect").strip()
    months = int(debt.months_left or 0)
    if not expect.isdigit() or int(expect) != months or months <= 0:
        return _json({"ok": False, "error": "این پرداخت قبلاً ثبت شده بود؛ چیزی تغییر نکرد.", "fields": {}}, status_code=409)
    today = tehran_today()
    paid_date = today.togregorian()
    nxt = ds.next_due(debt, today)
    previous_paid_date = debt.last_paid_on
    payment = DebtPayment(
        debt_id=debt.id, user_id=user.id, paid_on=paid_date, amount_toman=Decimal(debt.monthly_toman),
        kind="full", period_jy=nxt.year, period_jm=nxt.month, before_months_left=months,
        before_due_year=int(debt.due_year), before_due_month=int(debt.due_month),
        before_due_day=int(debt.due_day), before_last_paid_on=previous_paid_date,
    )
    y, m = ds.after_payment(debt, today)
    debt.months_left = months - 1
    debt.due_year, debt.due_month = y, m
    debt.last_paid_on = paid_date
    db.add(payment)
    db.commit()
    from app.daily_spend import JALALI_MONTHS
    loan_title = (debt.title or "").strip() or "قسط"
    period_label = f"قسط {JALALI_MONTHS[int(payment.period_jm) - 1]}"
    toast = f"«{period_label}» از «{loan_title}» کم شد. قسط بعدی به ماه بعد رفت."
    return _json({
        "ok": True, "id": debt.id, "payment_id": payment.id,
        "period_label": period_label, "title": toast, "after": _state(debt),
    })


@router.post("/debts/{debt_id}/unpaid")
async def api_debts_unpaid(debt_id: int, request: Request, db: Session = Depends(get_db)):
    """Undo newest payment this Jalali month (same rules as profile unpaid)."""
    from app.debts import _payment_matches_debt_after, _same_jalali_month
    from app.models import DebtPayment

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    debt = _owned_debt_api(db, user, debt_id)
    if debt is None:
        return _json({"ok": False, "error": "بدهی پیدا نشد.", "fields": {}}, status_code=404)
    data = await _json_body(request)
    payment_id = _text(data, "payment_id").strip()
    newest = (
        db.query(DebtPayment)
        .filter(DebtPayment.debt_id == debt.id, DebtPayment.user_id == user.id)
        .order_by(DebtPayment.id.desc())
        .first()
    )
    if payment_id:
        if not payment_id.isdigit() or newest is None or int(payment_id) != newest.id:
            return _json({"ok": False, "error": "فقط آخرین پرداخت این ماه قابل برگرداندن است.", "fields": {}}, status_code=409)
    if newest is None:
        return _json({"ok": False, "error": "چیزی برای برگرداندن نیست.", "fields": {}}, status_code=409)
    today = tehran_today()
    if not _same_jalali_month(newest.paid_on, today):
        return _json({"ok": False, "error": "برگرداندن فقط برای پرداخت‌های همین ماه ممکن است.", "fields": {}}, status_code=409)
    if not _payment_matches_debt_after(debt, newest):
        return _json({"ok": False, "error": "چیزی برای برگرداندن نیست.", "fields": {}}, status_code=409)
    debt.months_left = int(newest.before_months_left)
    debt.due_year = int(newest.before_due_year)
    debt.due_month = int(newest.before_due_month)
    debt.due_day = int(newest.before_due_day)
    before_last_paid = newest.before_last_paid_on
    db.delete(newest)
    db.flush()
    remaining_latest = (
        db.query(DebtPayment)
        .filter(DebtPayment.debt_id == debt.id, DebtPayment.user_id == user.id)
        .order_by(DebtPayment.id.desc())
        .first()
    )
    debt.last_paid_on = remaining_latest.paid_on if remaining_latest is not None else before_last_paid
    db.commit()
    title = (debt.title or "").strip() or "قسط"
    return _json({"ok": True, "id": debt.id, "title": f"پرداخت «{title}» برگردانده شد."})


async def _api_expense_write(request: Request, db: Session, expense_id: int | None) -> JSONResponse:
    from app.debt_validation import summary_fa, validate_expense
    from app.expenses import _expense_form

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    data = await _json_body(request)
    title = _text(data, "title")
    amount = _text(data, "amount_toman")
    due_day = _text(data, "due_day")
    form = _expense_form(title, amount, due_day)
    existing = None
    item = None
    if expense_id is not None:
        item = _owned_expense_api(db, user, expense_id)
        if item is None:
            return _json({"ok": False, "error": "هزینهٔ ماهانه پیدا نشد.", "fields": {}}, status_code=404)
        existing = Decimal(item.amount_toman)
    errors, v = validate_expense(amount, due_day, existing)
    if errors:
        return _json({"ok": False, "error": summary_fa(len(errors)), "fields": errors}, status_code=422)
    if item is None:
        item = MonthlyExpense(user_id=user.id, title=form["title"], amount_toman=v["amount"], due_day=v["day"])
        db.add(item)
        title_msg = "هزینهٔ ماهانه اضافه شد"
    else:
        item.title = form["title"]
        item.amount_toman = v["amount"]
        item.due_day = v["day"]
        title_msg = "تغییرات ذخیره شد"
    db.commit()
    return _json({"ok": True, "id": item.id, "title": title_msg})


@router.post("/expenses")
async def api_expenses_create(request: Request, db: Session = Depends(get_db)):
    return await _api_expense_write(request, db, None)


@router.post("/expenses/{expense_id}")
async def api_expenses_update(expense_id: int, request: Request, db: Session = Depends(get_db)):
    return await _api_expense_write(request, db, expense_id)


@router.post("/expenses/{expense_id}/delete")
async def api_expenses_delete(expense_id: int, request: Request, db: Session = Depends(get_db)):
    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    item = _owned_expense_api(db, user, expense_id)
    if item is None:
        return _json({"ok": False, "error": "هزینهٔ ماهانه پیدا نشد.", "fields": {}}, status_code=404)
    db.delete(item)
    db.commit()
    return _json({"ok": True, "id": expense_id, "title": "هزینهٔ ماهانه حذف شد"})


@router.post("/expenses/{expense_id}/paid")
async def api_expenses_paid(expense_id: int, request: Request, db: Session = Depends(get_db)):
    from app.daily_spend import JALALI_MONTHS

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    item = _owned_expense_api(db, user, expense_id)
    if item is None:
        return _json({"ok": False, "error": "هزینهٔ ماهانه پیدا نشد.", "fields": {}}, status_code=404)
    today = tehran_today()
    item.paid_jy = today.year
    item.paid_jm = today.month
    db.commit()
    title = (item.title or "").strip() or "هزینه"
    return _json({"ok": True, "id": item.id, "title": f"{title} {JALALI_MONTHS[today.month - 1]} پرداخت شد"})


@router.post("/expenses/{expense_id}/unpaid")
async def api_expenses_unpaid(expense_id: int, request: Request, db: Session = Depends(get_db)):
    from app.debts import is_expense_paid

    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    item = _owned_expense_api(db, user, expense_id)
    if item is None:
        return _json({"ok": False, "error": "هزینهٔ ماهانه پیدا نشد.", "fields": {}}, status_code=404)
    today = tehran_today()
    if not is_expense_paid(item, today):
        return _json({"ok": False, "error": "این هزینه در این ماه پرداخت نشده بود.", "fields": {}}, status_code=409)
    item.paid_jy = None
    item.paid_jm = None
    db.commit()
    return _json({"ok": True, "id": item.id, "title": "پرداخت این ماه برداشته شد"})


def _mcp_url(request: Request) -> str:
    return (PUBLIC_BASE_URL or str(request.base_url).rstrip("/")) + "/mcp"


def _mcp_cursor_config(mcp_url: str, token: str) -> str:
    return json.dumps(
        {
            "mcpServers": {
                "daraiito": {
                    "url": mcp_url,
                    "headers": {"Authorization": f"Bearer {token}"},
                }
            }
        },
        indent=2,
        ensure_ascii=False,
    )


@router.get("/settings")
async def api_settings(request: Request, db: Session = Depends(get_db)):
    """Account fields and switches. Nothing about the salary, not even whether one is saved."""
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    return _json({
        "account": {"full_name": user.full_name or "", "username": user.username, "mobile": user.mobile or ""},
        "has_mcp_token": bool(user.mcp_token_hash),
        "mcp_url": _mcp_url(request),
        "is_admin": is_admin(user),
        "car_connected": bool(user.sanjeh_token),
        "car_fetched_label": format_when(user.car_fetched_at) if user.sanjeh_token else None,
        "push": {
            "server": firebase_admin_ready(),
            "android": android_push_config() is not None,
            "notifications_enabled": bool(user.push_notifications_enabled),
            "devices": device_counts(db, user.id),
        },
    })


@router.post("/settings/mcp-token")
async def api_issue_mcp_token(request: Request, db: Session = Depends(get_db)):
    """Create or rotate the MCP bearer token. The raw token is returned once in this response."""
    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    raw = secrets.token_urlsafe(32)
    user.mcp_token_hash = hash_mcp_token(raw)
    db.commit()
    mcp_url = _mcp_url(request)
    return _json({
        "ok": True,
        "has_mcp_token": True,
        "token": raw,
        "mcp_url": mcp_url,
        "cursor_config": _mcp_cursor_config(mcp_url, raw),
        "title": "توکن MCP ساخته شد",
        "detail": "فقط همین یک بار نمایش داده می‌شود. همین حالا کپی کنید.",
    })


@router.delete("/settings/mcp-token")
async def api_revoke_mcp_token(request: Request, db: Session = Depends(get_db)):
    require_csrf(request, request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_required()
    user.mcp_token_hash = None
    db.commit()
    return _json({
        "ok": True,
        "has_mcp_token": False,
        "title": "توکن MCP غیرفعال شد",
        "detail": "دستیارهایی که با این توکن وصل‌اند دیگر به حسابتان دسترسی ندارند.",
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
