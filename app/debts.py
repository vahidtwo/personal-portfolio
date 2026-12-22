"""Debts v2 (/profile?tab=debts): instalment debts and monthly expenses.

Backend for the v2 page: sorted rows, per-field errors (JSON 422 for fetch), and the manual
«پرداخت شد» route with its undo. months_left is decremented in place and (due_year, due_month)
moves a month on; last_paid_on is set to today's Tehran date and restored on undo.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import jdatetime
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app import debt_schedule as ds
from app.daily_spend import JALALI_MONTHS
from app.db import get_db
from app.debt_validation import FIELD_SHORT, reminder_error, summary_fa, validate_debt, validate_expense
from app.formatting import format_amount_input, format_jalali_date, format_toman, format_when, persian_digits, tehran_today
from app.models import Debt, DebtPayment, DueReminder, MonthlyExpense, User, utcnow
from app.security import get_authenticated_user, redirect_to_login, require_csrf
from app.web import flash, pop_flash, render

router = APIRouter()
DEBTS_URL = "/profile?tab=debts"
NO_STORE = {"Cache-Control": "no-store, private", "Pragma": "no-cache", "Vary": "Cookie"}
DEBT_HISTORY_RELEASE_AT = datetime(2026, 11, 25, 0, 0, tzinfo=timezone.utc)
DEBT_HISTORY_NOTE_BEFORE = "پرداخت‌های قبل از ۴ آذر ۱۴۰۵ ثبت نشده‌اند."
EMPTY_DEBT_FORM = {"title": "", "monthly_toman": "", "months_left": "", "due_year": "", "due_month": "", "due_day": "",
                   "reminder_days_before": "1"}
# «یادآوری قسط» options (value, label); NULL in the database shows as the default «۱ روز قبل».
REMINDER_OPTIONS = (("-1", "خاموش"), ("0", "همان روز"), ("1", "۱ روز قبل"), ("2", "۲ روز قبل"), ("3", "۳ روز قبل"),
                    ("7", "۱ هفته قبل"))


def reminder_value(debt) -> str:
    value = getattr(debt, "reminder_days_before", None)
    return "1" if value is None else str(int(value))


def reminder_master_on(user) -> bool:
    return getattr(user, "loan_reminders_enabled", True) is not False


def reminder_chip_text(debt, *, master_on: bool = True) -> tuple[str, bool]:
    """Exact B7.3 card copy: (label, is_off). NULL is the default «۱ روز قبل»."""
    if master_on is False:
        return "یادآوری خاموش", True
    value = reminder_value(debt)
    if value == "-1":
        return "یادآوری خاموش", True
    labels = dict(REMINDER_OPTIONS)
    return f"یادآوری: {labels.get(value, '۱ روز قبل')}", False


EMPTY_EXPENSE_FORM = {"title": "", "amount_toman": "", "due_day": ""}


def _holdings_form(user):
    from app.profile import holdings_form

    return holdings_form(user)


def _monthly_view(db, user, **kwargs):
    from app.expenses import monthly_view

    return monthly_view(db, user, **kwargs)


def _edit_date(debt) -> jdatetime.date | None:
    try:
        return ds.clamp(debt.due_year, debt.due_month, debt.due_day)
    except (TypeError, ValueError):
        return None


def debt_rows(debts: list[Debt], today: jdatetime.date | None = None, *, master_on: bool = True) -> tuple[list[dict], Decimal, str]:
    """(rows sorted by nearest instalment, remaining total of ACTIVE debts, soonest date label).

    Debts with months_left == 0 are listed last and excluded from the total.
    """
    today = today or tehran_today()
    rows = []
    for debt in sorted(debts, key=lambda d: ds.sort_key(d, today)):
        months = int(debt.months_left or 0)
        active = months > 0
        nxt = ds.next_due(debt, today)
        end = ds.end_due(debt, today)
        amount = ds.remaining(debt)
        stored = _edit_date(debt)
        late = bool(nxt and nxt < today)
        kind, badge_label = (None, None) if late else ds.badge(months)
        title = (debt.title or "").strip()
        chip, chip_off = reminder_chip_text(debt, master_on=master_on)
        rows.append(
            {
                "id": debt.id,
                "title": title,
                "display_title": title or "قسط",
                "active": active,
                "months_left": months,
                "monthly_raw": format_amount_input(Decimal(debt.monthly_toman)),
                "monthly_orig": format(Decimal(debt.monthly_toman).normalize(), "f"),
                "months_raw": str(months),
                "due_year": str(stored.year if stored else debt.due_year),
                "due_month": str(stored.month if stored else debt.due_month),
                "due_day": str(stored.day if stored else debt.due_day),
                "reminder_days_before": reminder_value(debt),
                "monthly_label": format_toman(debt.monthly_toman),
                "months_label": persian_digits(str(months)),
                "entered_label": format_jalali_date(stored) if stored else "—",
                "total_label": format_toman(amount),
                "next_label": format_jalali_date(nxt) if nxt else "—",
                "next_short": ds.day_month(nxt) if nxt else None,
                "days": (nxt.togregorian() - today.togregorian()).days if nxt else None,
                "end_label": ds.month_year(end) if end else None,
                "overdue": late,
                "overdue_label": ds.days_chip((nxt.togregorian() - today.togregorian()).days) if nxt and nxt < today else None,
                "missed": ds.missed_count(debt, today),
                "badge": kind,
                "badge_label": badge_label,
                "reminder_chip": chip,
                "reminder_off": chip_off,
            }
        )
    nearest = ds.soonest(debts, today)
    return rows, ds.active_total(debts), format_jalali_date(nearest["date"]) if nearest else "—"


def is_expense_paid(item: MonthlyExpense, today: jdatetime.date) -> bool:
    """True only when marked paid for today's Jalali year and month."""
    return (item.paid_jy, item.paid_jm) == (today.year, today.month)


def expense_unpaid_total(items: list[MonthlyExpense], today: jdatetime.date | None = None) -> Decimal:
    today = today or tehran_today()
    return sum((Decimal(i.amount_toman) for i in items if not is_expense_paid(i, today)), Decimal("0"))


def expense_next(day: int, today: jdatetime.date, *, paid_this_month: bool = False) -> jdatetime.date:
    """Due date for the cost: next month when already paid this month, else this month's date."""
    if paid_this_month:
        y, m = ds.add_months(today.year, today.month, 1)
        return ds.clamp(y, m, day)
    return ds.clamp(today.year, today.month, day)


def expense_rows(items: list[MonthlyExpense], today: jdatetime.date | None = None) -> list[dict]:
    today = today or tehran_today()
    month_name = ds.JALALI_MONTHS[today.month - 1]
    rows = []
    for item in sorted(items, key=lambda e: (e.due_day, e.id)):
        amount = Decimal(item.amount_toman)
        title = (item.title or "").strip()
        display_title = title or "هزینه"
        paid = is_expense_paid(item, today)
        this_due = ds.clamp(today.year, today.month, item.due_day)
        overdue = (not paid) and this_due < today
        nxt = expense_next(item.due_day, today, paid_this_month=paid)
        rows.append(
            {
                "id": item.id,
                "title": title,
                "display_title": display_title,
                "amount_raw": format_amount_input(amount),
                "amount_orig": format(amount.normalize(), "f"),
                "due_day": str(item.due_day),
                "amount_label": format_toman(amount),
                "day_label": persian_digits(str(item.due_day)),
                "next_label": ds.day_month(nxt),
                "paid_this_month": paid,
                "overdue": overdue,
                "month_name": month_name,
                "paid_toast": f"{display_title} {month_name} پرداخت شد",
            }
        )
    return rows


HISTORY_VISIBLE = 6


def _history_by_debt(db: Session, user: User, debts: list[Debt], today: jdatetime.date, just_paid_id: int | None = None) -> dict[int, dict]:
    """Per-loan payment history for the page: newest first, the newest row flagged when it can still be undone."""
    by_id = {int(d.id): d for d in debts}
    out = {debt_id: {"payments": [], "count": 0, "note_before": _note_before_for(debt)} for debt_id, debt in by_id.items()}
    if not by_id:
        return out
    rows = (
        db.query(DebtPayment)
        .filter(DebtPayment.user_id == user.id, DebtPayment.debt_id.in_(list(by_id)))
        .order_by(DebtPayment.id.desc())
        .all()
    )
    for row in rows:
        bucket = out[int(row.debt_id)]
        debt = by_id[int(row.debt_id)]
        month = JALALI_MONTHS[int(row.period_jm) - 1]
        newest = not bucket["payments"]
        bucket["payments"].append({
            "id": int(row.id),
            "period_label": f"قسط {month}",
            "month": month,
            "amount_label": format_toman(Decimal(row.amount_toman)),
            "paid_on_jalali": _format_paid_on_jalali(row.paid_on),
            "can_undo": newest and _same_jalali_month(row.paid_on, today) and _payment_matches_debt_after(debt, row),
            "just_paid": just_paid_id is not None and int(row.id) == just_paid_id,
        })
    for bucket in out.values():
        bucket["count"] = len(bucket["payments"])
        bucket["count_label"] = persian_digits(str(bucket["count"]))
        bucket["has_more"] = bucket["count"] > HISTORY_VISIBLE
    return out

def month_installments(db: Session, debts: list[Debt], today) -> Decimal:
    """Count recorded current-period payments even when the next due date moved several months ahead."""
    if not debts:
        return Decimal(0)
    paid = {}
    payments = (
        db.query(DebtPayment)
        .filter(
            DebtPayment.debt_id.in_([debt.id for debt in debts]),
            DebtPayment.period_jy == today.year,
            DebtPayment.period_jm == today.month,
        )
        .order_by(DebtPayment.id)
    )
    for payment in payments:
        paid[payment.debt_id] = Decimal(payment.amount_toman)
    unpaid_or_legacy = (debt for debt in debts if debt.id not in paid)
    return sum(paid.values(), Decimal(0)) + ds.this_month_installments(unpaid_or_legacy, today)



def debts_page(
    db: Session,
    user: User,
    request: Request,
    *,
    debt_form: dict | None = None,
    debt_errors: dict | None = None,
    editing_id: int | None = None,
    expense_form: dict | None = None,
    expense_errors: dict | None = None,
    editing_expense_id: int | None = None,
) -> dict:
    """Context for the v2 debts partial (passed as `dv`)."""
    today = tehran_today()
    debts = db.query(Debt).filter(Debt.user_id == user.id, Debt.deleted_at.is_(None)).all()
    items = db.query(MonthlyExpense).filter(MonthlyExpense.user_id == user.id).all()
    rows, total, _ = debt_rows(debts, today, master_on=reminder_master_on(user))
    exp_rows = expense_rows(items, today)
    installment, installment_overdue = ds.month_due(debts, today)
    expense_total = sum((Decimal(i.amount_toman) for i in items), Decimal("0"))
    unpaid_total = expense_unpaid_total(items, today)
    sheet = None
    if debt_errors or editing_id:
        sheet = "debt"
    elif expense_errors or editing_expense_id:
        sheet = "expense"
    undo = request.session.get("debt_undo") if hasattr(request, "session") else None
    banner = None
    if undo and undo.get("show"):
        banner = {"id": undo["id"], "title": undo.get("title") or "قسط", "expect": undo["after"][0],
                  "payment_id": undo.get("payment_id"),
                  "period_label": undo.get("period_label") or "قسط"}
        undo["show"] = False
        request.session["debt_undo"] = undo
    history = _history_by_debt(db, user, debts, today, banner["payment_id"] if banner else None)
    for r in rows:
        r["history"] = history.get(r["id"]) or {"payments": [], "count": 0, "count_label": "۰", "has_more": False, "note_before": None}
    nearest = ds.soonest(debts, today)
    errs = debt_errors or expense_errors or {}
    return {
        "rows": rows,
        "expenses": exp_rows,
        "has_debts": bool(rows),
        "active_rows": [r for r in rows if r["active"]],
        "settled_rows": [r for r in rows if not r["active"]],
        "has_expenses": bool(exp_rows),
        "active_count": sum(1 for r in rows if r["active"]),
        "total_label": format_toman(total),
        "installment_label": format_toman(installment),
        "month_total_label": format_toman(month_installments(db, debts, today)),
        "installment_overdue_label": format_toman(installment_overdue) if installment_overdue else None,
        "expense_label": format_toman(expense_total),
        "unpaid_this_month_label": format_toman(unpaid_total),
        "all_expenses_paid": bool(exp_rows) and all(r["paid_this_month"] for r in exp_rows),
        "next": nearest,
        "debt_form": debt_form or EMPTY_DEBT_FORM,
        "debt_errors": debt_errors or {},
        "editing_id": editing_id,
        "expense_form": expense_form or EMPTY_EXPENSE_FORM,
        "expense_errors": expense_errors or {},
        "editing_expense_id": editing_expense_id,
        "reminder_options": REMINDER_OPTIONS,
        "sheet": sheet,
        "summary": summary_fa(len(errs)) if errs else None,
        "summary_links": [(f, FIELD_SHORT.get(f, f)) for f in errs],
        "banner": banner,
        "today_year": today.year,
    }


def _edit_form_from_query(rows: list[dict], exp_rows: list[dict], request: Request):
    edit_raw = request.query_params.get("edit", "")
    spend_raw = request.query_params.get("spend", "")
    debt = next((r for r in rows if edit_raw.isdigit() and r["id"] == int(edit_raw)), None)
    exp = next((r for r in exp_rows if spend_raw.isdigit() and r["id"] == int(spend_raw)), None)
    return debt, exp


def page_context_for_get(db: Session, user: User, request: Request) -> dict:
    """GET /profile?tab=debts: honours ?edit=<debt id> and ?spend=<expense id> (no-JS edit links)."""
    base = debts_page(db, user, request)
    debt, exp = _edit_form_from_query(base["rows"], base["expenses"], request)
    if debt:
        base.update(sheet="debt", editing_id=debt["id"], debt_form={
            "title": debt["title"], "monthly_toman": debt["monthly_raw"], "months_left": debt["months_raw"],
            "due_year": debt["due_year"], "due_month": debt["due_month"], "due_day": debt["due_day"],
            "reminder_days_before": debt["reminder_days_before"]})
        base["debt_orig"] = debt["monthly_orig"]
    elif exp:
        base.update(sheet="expense", editing_expense_id=exp["id"], expense_form={
            "title": exp["title"], "amount_toman": exp["amount_raw"], "due_day": exp["due_day"]})
        base["expense_orig"] = exp["amount_orig"]
    return base


def render_debts(request: Request, db: Session, user: User, *, status_code: int = 200, **kwargs):
    """Server-rendered debts page with errors at their fields (the no-JS path)."""
    debts_rows, debt_total, next_debt_label = debt_rows(db.query(Debt).filter(Debt.user_id == user.id, Debt.deleted_at.is_(None)).all())
    dv = debts_page(db, user, request, **kwargs)
    response = render(
        request,
        "profile.html",
        db,
        error=None,
        flash=None,
        form=_holdings_form(user),
        has_sanjeh_token=bool(user.sanjeh_token),
        car_fetched_label=format_when(user.car_fetched_at),
        car_value_label=format_toman(Decimal(user.car_toman or 0)) if user.sanjeh_token else None,
        tab="debts",
        debts=debts_rows,
        debt_total_label=format_toman(debt_total),
        next_debt_label=next_debt_label,
        editing_id=kwargs.get("editing_id"),
        debt_form=dv["debt_form"],
        dv=dv,
        **_monthly_view(db, user),
    )
    response.status_code = status_code
    return response


def wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


def invalid_response(request, db, user, errors: dict, **kwargs):
    first = next(iter(errors.values()), "ذخیره نشد")
    if wants_json(request):
        return JSONResponse({"ok": False, "error": first, "fields": errors}, status_code=422)
    return render_debts(request, db, user, **kwargs)


def saved_response(request, message: str):
    flash(request, message)
    if wants_json(request):
        return JSONResponse({"ok": True, "redirect": DEBTS_URL})
    return RedirectResponse(DEBTS_URL, status_code=303)


def _debt_form(title, monthly_toman, months_left, due_year, due_month, due_day, reminder="1") -> dict:
    return {"title": title.strip()[:64], "monthly_toman": monthly_toman, "months_left": months_left,
            "due_year": due_year, "due_month": due_month, "due_day": due_day,
            "reminder_days_before": "1" if reminder in (None, "") else reminder}


def _with_reminder(errors: dict, raw: str | None) -> tuple[dict, int | None]:
    """Adds the «یادآوری قسط» error (if any) after the other fields; returns the value to store."""
    if raw is None:
        return errors, None
    err, value = reminder_error(raw)
    if err:
        errors = {**errors, "reminder_days_before": err}
    return errors, value


def _owned_debt(db, user, debt_id) -> Debt | None:
    debt = db.get(Debt, debt_id)
    return debt if debt is not None and debt.user_id == user.id and debt.deleted_at is None else None


def _not_found(request, message="بدهی پیدا نشد."):
    if wants_json(request):
        return JSONResponse({"ok": False, "error": message, "fields": {}}, status_code=404)
    from app.errors import html_error_response
    return html_error_response(request, 404)


@router.post("/profile/debts")
async def profile_add_debt(
    request: Request,
    title: str = Form(""),
    monthly_toman: str = Form(""),
    months_left: str = Form(""),
    due_year: str = Form(""),
    due_month: str = Form(""),
    due_day: str = Form(""),
    reminder_days_before: str | None = Form(None),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    form = _debt_form(title, monthly_toman, months_left, due_year, due_month, due_day, reminder_days_before)
    errors, v = validate_debt(monthly_toman, months_left, due_year, due_month, due_day)
    errors, reminder = _with_reminder(errors, reminder_days_before)
    if errors:
        return invalid_response(request, db, user, errors, debt_form=form, debt_errors=errors)
    db.add(Debt(user_id=user.id, title=form["title"], monthly_toman=v["monthly"], months_left=v["months"],
                due_year=v["year"], due_month=v["month"], due_day=v["day"], reminder_days_before=reminder))
    db.commit()
    return saved_response(request, "قسط اضافه شد")


@router.post("/profile/debts/{debt_id}")
async def profile_update_debt(
    debt_id: int,
    request: Request,
    title: str = Form(""),
    monthly_toman: str = Form(""),
    months_left: str = Form(""),
    due_year: str = Form(""),
    due_month: str = Form(""),
    due_day: str = Form(""),
    reminder_days_before: str | None = Form(None),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    debt = _owned_debt(db, user, debt_id)
    if debt is None:
        return _not_found(request)
    form = _debt_form(title, monthly_toman, months_left, due_year, due_month, due_day,
                      reminder_value(debt) if reminder_days_before is None else reminder_days_before)
    errors, v = validate_debt(monthly_toman, months_left, due_year, due_month, due_day, Decimal(debt.monthly_toman))
    errors, reminder = _with_reminder(errors, reminder_days_before)
    if errors:
        return invalid_response(request, db, user, errors, debt_form=form, debt_errors=errors, editing_id=debt_id)
    debt.title = form["title"]
    debt.monthly_toman = v["monthly"]
    debt.months_left = v["months"]
    debt.due_year, debt.due_month, debt.due_day = v["year"], v["month"], v["day"]
    if reminder_days_before is not None:  # a client that does not send the field keeps the loan's setting
        debt.reminder_days_before = reminder
    db.commit()
    request.session.pop("debt_undo", None)  # an edit replaces whatever «برگردان» would restore
    return saved_response(request, "تغییرات ذخیره شد")


def _state(debt) -> list[int]:
    return [int(debt.months_left), int(debt.due_year), int(debt.due_month), int(debt.due_day)]


def _iso_date(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _parse_iso_date(value) -> date | None:
    if not value:
        return None
    return date.fromisoformat(str(value)[:10])


def _conflict(request: Request, message: str):
    if wants_json(request):
        return JSONResponse({"ok": False, "error": message, "fields": {}}, status_code=409)
    flash(request, message, error=True)
    return RedirectResponse(DEBTS_URL, status_code=303)


def _same_jalali_month(paid_on: date, today: jdatetime.date) -> bool:
    paid_j = jdatetime.date.fromgregorian(date=paid_on)
    return (paid_j.year, paid_j.month) == (today.year, today.month)


def _payment_matches_debt_after(debt: Debt, payment: DebtPayment) -> bool:
    after_y, after_m = ds.add_months(int(payment.period_jy), int(payment.period_jm), 1)
    return _state(debt) == [
        int(payment.before_months_left) - 1,
        after_y,
        after_m,
        int(payment.before_due_day),
    ]


def _format_paid_on_jalali(paid_on: date) -> str:
    j = jdatetime.date.fromgregorian(date=paid_on)
    return f"{persian_digits(str(j.day))} {JALALI_MONTHS[j.month - 1]} {persian_digits(str(j.year))}"


def _note_before_for(debt: Debt) -> str | None:
    created = getattr(debt, "created_at", None)
    if created is None:
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return DEBT_HISTORY_NOTE_BEFORE if created < DEBT_HISTORY_RELEASE_AT else None


@router.post("/profile/debts/{debt_id}/paid")
async def profile_debt_paid(
    debt_id: int,
    request: Request,
    expect: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    """«پرداخت شد، یک قسط کم کن»: months_left − 1, next due a month on, and record a DebtPayment row.

    Idempotent-safe: `expect` is the count the user saw; a repeated or stale POST (double tap,
    back button, second tab) no longer matches and changes nothing.
    """
    require_csrf(request, csrf or request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        if wants_json(request):
            return JSONResponse({"ok": False, "error": "login required"}, status_code=401, headers=NO_STORE)
        return redirect_to_login(request)
    debt = _owned_debt(db, user, debt_id)
    if debt is None:
        return _not_found(request)
    months = int(debt.months_left or 0)
    if not expect.strip().isdigit() or int(expect) != months or months <= 0:
        return _conflict(request, "این پرداخت قبلاً ثبت شده بود؛ چیزی تغییر نکرد.")
    today = tehran_today()
    paid_date = today.togregorian()
    nxt = ds.next_due(debt, today)
    before = _state(debt)
    previous_paid_date = debt.last_paid_on
    previous_paid = _iso_date(previous_paid_date)
    payment = DebtPayment(
        debt_id=debt.id,
        user_id=user.id,
        paid_on=paid_date,
        amount_toman=Decimal(debt.monthly_toman),
        kind="full",
        period_jy=nxt.year,
        period_jm=nxt.month,
        before_months_left=months,
        before_due_year=int(debt.due_year),
        before_due_month=int(debt.due_month),
        before_due_day=int(debt.due_day),
        before_last_paid_on=previous_paid_date,
    )
    y, m = ds.after_payment(debt, today)  # the oldest unpaid one is paid: exactly one month on, never skipped
    debt.months_left = months - 1
    debt.due_year, debt.due_month = y, m  # due_day kept: a day-31 loan stays day 31 (readers clamp)
    debt.last_paid_on = paid_date
    db.add(payment)
    db.commit()
    title = (debt.title or "").strip() or "قسط"
    period_label = f"قسط {JALALI_MONTHS[int(payment.period_jm) - 1]}"
    request.session["debt_undo"] = {
        "id": debt.id, "title": title, "before": before, "after": _state(debt),
        "last_paid_on": previous_paid, "show": True, "payment_id": payment.id,
        "period_label": period_label,
    }
    if wants_json(request):
        return JSONResponse({
            "ok": True, "redirect": DEBTS_URL, "payment_id": payment.id,
            "period_label": period_label, "title": title,
            "toast": f"«{period_label}» از «{title}» کم شد. قسط بعدی به ماه بعد رفت.",
        })
    return RedirectResponse(DEBTS_URL, status_code=303)


@router.post("/profile/debts/{debt_id}/unpaid")
async def profile_debt_unpaid(
    debt_id: int,
    request: Request,
    payment_id: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    """«بازگرداندن» / «برگردان»: undo the newest payment on this loan (same Jalali month only).

    Works across any device/session via `debt_payments`. Refuses (409) when:
    - no payment exists,
    - `payment_id` was given and is not the newest payment row,
    - the newest payment was not made in the current Tehran Jalali month, or
    - the loan was edited afterwards and no longer matches what that payment left.
    """
    require_csrf(request, csrf or request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        if wants_json(request):
            return JSONResponse({"ok": False, "error": "login required"}, status_code=401, headers=NO_STORE)
        return redirect_to_login(request)
    debt = _owned_debt(db, user, debt_id)
    if debt is None:
        return _not_found(request)
    newest = (
        db.query(DebtPayment)
        .filter(DebtPayment.debt_id == debt.id, DebtPayment.user_id == user.id)
        .order_by(DebtPayment.id.desc())
        .first()
    )
    if payment_id.strip():
        if not payment_id.strip().isdigit() or newest is None or int(payment_id.strip()) != newest.id:
            return _conflict(request, "فقط آخرین پرداخت این ماه قابل برگرداندن است.")
    if newest is None:
        return _conflict(request, "چیزی برای برگرداندن نیست.")
    today = tehran_today()
    if not _same_jalali_month(newest.paid_on, today):
        return _conflict(request, "برگرداندن فقط برای پرداخت‌های همین ماه ممکن است.")
    if not _payment_matches_debt_after(debt, newest):
        return _conflict(request, "چیزی برای برگرداندن نیست.")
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
    undo = request.session.get("debt_undo") or {}
    if undo.get("id") == debt_id:
        request.session.pop("debt_undo", None)
    title = (debt.title or "").strip() or "قسط"
    return saved_response(request, f"پرداخت «{title}» برگردانده شد.")


@router.post("/profile/debts/{debt_id}/delete")
async def profile_delete_debt(
    debt_id: int,
    request: Request,
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    """Soft-delete the loan (`deleted_at`) and clear its reminders; `debt_payments` rows stay for export."""
    require_csrf(request, csrf or request.headers.get("x-csrf-token"))
    user = get_authenticated_user(request, db)
    if user is None:
        if wants_json(request):
            return JSONResponse({"ok": False, "error": "login required"}, status_code=401, headers=NO_STORE)
        return redirect_to_login(request)
    debt = _owned_debt(db, user, debt_id)
    if debt is None:
        return _not_found(request)
    db.query(DueReminder).filter(DueReminder.debt_id == debt.id).delete(synchronize_session=False)
    debt.deleted_at = utcnow()
    db.commit()
    undo = request.session.get("debt_undo") or {}
    if undo.get("id") == debt_id:
        request.session.pop("debt_undo", None)
    return saved_response(request, "قسط حذف شد")


@router.get("/api/debts/{debt_id}/payments")
async def api_debt_payments(debt_id: int, request: Request, db: Session = Depends(get_db)):
    """Authenticated JSON payment history for one loan, newest first."""
    user = get_authenticated_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "error": "login required"}, status_code=401, headers=NO_STORE)
    debt = _owned_debt(db, user, debt_id)
    if debt is None:
        return JSONResponse({"ok": False, "error": "بدهی پیدا نشد.", "fields": {}}, status_code=404, headers=NO_STORE)
    today = tehran_today()
    rows = (
        db.query(DebtPayment)
        .filter(DebtPayment.debt_id == debt.id, DebtPayment.user_id == user.id)
        .order_by(DebtPayment.id.desc())
        .all()
    )
    payments = []
    for idx, row in enumerate(rows):
        can_undo = (
            idx == 0
            and _same_jalali_month(row.paid_on, today)
            and _payment_matches_debt_after(debt, row)
        )
        payments.append({
            "id": row.id,
            "period_jy": int(row.period_jy),
            "period_jm": int(row.period_jm),
            "period_label": f"قسط {JALALI_MONTHS[int(row.period_jm) - 1]}",
            "amount_toman": format(Decimal(row.amount_toman), "f"),
            "amount_label": format_toman(Decimal(row.amount_toman)),
            "paid_on": row.paid_on.isoformat(),
            "paid_on_jalali": _format_paid_on_jalali(row.paid_on),
            "kind": row.kind,
            "can_undo": can_undo,
        })
    return JSONResponse(
        {
            "ok": True,
            "debt_id": debt.id,
            "count": len(payments),
            "note_before": _note_before_for(debt),
            "payments": payments,
        },
        headers=NO_STORE,
    )
