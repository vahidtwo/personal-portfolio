"""Profile holdings, account, and MCP token."""

from __future__ import annotations

import json
import logging
import secrets
from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import PUBLIC_BASE_URL
from app.db import get_db
from app.debts import debt_rows, page_context_for_get
from app.spends import learned_merchant_rows
from app.expenses import expense_form_for_request
from app.formatting import format_amount_input, format_qty_input, format_toman, format_when, persian_digits
from app.jobs import refresh_prices_and_snapshot_user, refresh_user_sanjeh_car, snapshot_user_with_stored_prices
from app import rate_limit
from app.firebase_push import firebase_admin_ready, send_push_to_user
from app.mcp_http import hash_mcp_token
from app.models import BUY_PRICE_KEYS, Debt, User, utcnow
from app.sanjeh import SanjehAuthError
from app.push_routes import TEST_BODY as PUSH_TEST_BODY
from app.push_routes import TEST_LIMIT as PUSH_TEST_LIMIT
from app.push_routes import TEST_WINDOW_SECONDS as PUSH_TEST_WINDOW_SECONDS
from app.number_input import (
    FIELD_ERROR_SHORT_FA,
    field_error_message,
    parse_decimal_text,
    quantity_error,
    to_latin_digits,
)
from app.security import (
    get_authenticated_user,
    redirect_to_login,
    hash_password,
    admin_name_change_error,
    normalize_username,
    parse_decimal,
    require_csrf,
    rotate_session,
    validate_password,
    validate_username,
    verify_password,
)
from app.web import flash, pop_flash, render

logger = logging.getLogger(__name__)
router = APIRouter()

@router.get("/profile", response_class=HTMLResponse)
async def profile_form(request: Request, db: Session = Depends(get_db)):
    tab = request.query_params.get("tab", "settings")
    if tab == "assets":
        # Phase 1: assets moved to their own page. Old links keep working (session cookie untouched).
        return RedirectResponse("/assets", status_code=303)
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    if tab != "debts":
        tab = "settings"
    debts, debt_total, next_debt_label = debt_rows(
        db.query(Debt).filter(Debt.user_id == user.id, Debt.deleted_at.is_(None)).order_by(Debt.id.asc()).all()
    )
    edit_raw = request.query_params.get("edit", "")
    editing = next((row for row in debts if edit_raw.isdigit() and row["id"] == int(edit_raw)), None)
    debt_form = (
        {
            "title": editing["title"],
            "monthly_toman": editing["monthly_raw"],
            "months_left": editing["months_raw"],
            "due_year": editing["due_year"],
            "due_month": editing["due_month"],
            "due_day": editing["due_day"],
            "reminder_days_before": editing["reminder_days_before"],
        }
        if editing
        else {"title": "", "monthly_toman": "", "months_left": "", "due_year": "", "due_month": "", "due_day": "",
              "reminder_days_before": "1"}
    )
    flash_message, flash_error = pop_flash(request)
    mcp_token = request.session.pop("mcp_token_once", None)
    mcp_cursor_config = None
    # Display only: /mcp is served by this same app (public at <site>/mcp).
    mcp_url = (PUBLIC_BASE_URL or str(request.base_url).rstrip("/")) + "/mcp"
    if mcp_token:
        mcp_cursor_config = json.dumps(
            {
                "mcpServers": {
                    "daraiito": {
                        "url": mcp_url,
                        "headers": {"Authorization": f"Bearer {mcp_token}"},
                    }
                }
            },
            indent=2,
            ensure_ascii=False,
        )
    return render(
        request,
        "profile.html",
        db,
        mcp_token=mcp_token,
        mcp_cursor_config=mcp_cursor_config,
        mcp_url=mcp_url,
        error=None,
        flash=flash_message,
        flash_error=flash_error,
        form=holdings_form(user),
        has_sanjeh_token=bool(user.sanjeh_token),
        car_fetched_label=format_when(user.car_fetched_at),
        car_value_label=format_toman(Decimal(user.car_toman or 0)) if user.sanjeh_token else None,
        tab=tab,
        dv=page_context_for_get(db, user, request) if tab == "debts" else None,
        debts=debts,
        debt_total_label=format_toman(debt_total),
        next_debt_label=next_debt_label,
        editing_id=editing["id"] if editing else None,
        debt_form=debt_form,
        account=_account_form(user),
        account_error=None,
        account_errors={},
        has_salary=Decimal(user.salary_toman or 0) > 0,
        learned_merchants=learned_merchant_rows(db, user),
        **expense_form_for_request(db, user, request),
    )


@router.post("/profile/mcp-token")
async def issue_mcp_token(
    request: Request,
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    raw = secrets.token_urlsafe(32)
    user.mcp_token_hash = hash_mcp_token(raw)
    db.commit()
    request.session["mcp_token_once"] = raw
    flash(request, "توکن MCP ساخته شد. همین حالا کپی کنید.")
    return RedirectResponse("/profile", status_code=303)


@router.post("/profile/push-test")
async def push_test_notification(
    request: Request,
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    if not firebase_admin_ready():
        flash(request, "Firebase پیکربندی نشده است.", error=True)
        return RedirectResponse("/profile", status_code=303)
    key = f"push-test:{user.id}"
    if rate_limit.is_limited(key, PUSH_TEST_LIMIT, PUSH_TEST_WINDOW_SECONDS):
        flash(request, "چند ثانیه دیگر دوباره امتحان کنید.", error=True)
        return RedirectResponse("/profile", status_code=303)
    rate_limit.record(key, PUSH_TEST_WINDOW_SECONDS)
    sent = send_push_to_user(
        db,
        user.id,
        title="دارایی‌تو",
        body=PUSH_TEST_BODY,
        data={"type": "test", "url": "/profile#push-settings"},
    )
    if sent:
        flash(request, f"اعلان به {sent} دستگاه ارسال شد.")
    else:
        flash(request, "توکن push ثبت نشده یا ارسال ناموفق بود.", error=True)
    return RedirectResponse("/profile", status_code=303)


@router.post("/profile/mcp-token/revoke")
async def revoke_mcp_token(
    request: Request,
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    require_csrf(request, csrf)
    user.mcp_token_hash = None
    db.commit()
    flash(request, "توکن MCP غیرفعال شد.")
    return RedirectResponse("/profile", status_code=303)
def _account_form(user: User, **overrides: str) -> dict[str, str]:
    # Privacy mode: the stored salary is never put in the form; the input starts empty.
    data = {
        "full_name": user.full_name or "",
        "username": user.username,
        "mobile": user.mobile or "",
        "salary_toman": "",
    }
    data.update(overrides)
    return data


def _parse_mobile(raw: str) -> tuple[str | None, str | None]:
    text = to_latin_digits(raw).strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    if digits == "":
        return "", None
    if not 10 <= len(digits) <= 15:
        return None, MOBILE_ERROR
    return digits, None


# Settings v2 copy (copy-table.md). Registration keeps its own wording in app.security.
USERNAME_ERROR = "نام کاربری باید با حرف انگلیسی شروع شود و ۳ تا ۳۲ نویسه باشد"
MOBILE_ERROR = "شماره موبایل ۱۰ تا ۱۵ رقم است؛ مثلاً ۰۹۱۲۳۴۵۶۷۸۹"
PASSWORD_ERROR = "رمز جدید دست‌کم ۸ نویسه باشد"
CURRENT_PW_MISSING_USER = "برای تغییر نام کاربری، رمز فعلی را وارد کنید"
CURRENT_PW_MISSING_PW = "برای تغییر رمز، رمز فعلی را وارد کنید"
CURRENT_PW_WRONG = "رمز فعلی درست نیست"
SECTIONS = ("account", "salary", "password")
SAVED_FA = {
    "account": ("حساب ذخیره شد", "نام و موبایل به‌روز شد."),
    "salary": ("حقوق ذخیره شد", "مبلغ همچنان پنهان است."),
    "password": ("رمز عبور تغییر کرد", "دفعهٔ بعد با رمز جدید وارد شوید."),
}


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


def _render_account_error(request, db, user, errors: dict[str, str], account: dict, section: str = "account"):
    """Every error at its field (settings v2); the first one is kept in account_error for old callers."""
    return render(
        request,
        "profile.html",
        db,
        error=None,
        flash=None,
        form=holdings_form(user),
        has_sanjeh_token=bool(user.sanjeh_token),
        car_fetched_label=format_when(user.car_fetched_at),
        car_value_label=format_toman(Decimal(user.car_toman or 0)) if user.sanjeh_token else None,
        tab="settings",
        account=account,
        account_error=next(iter(errors.values()), None),
        account_errors=errors,
        error_section=section,
        has_salary=Decimal(user.salary_toman or 0) > 0,
        mcp_url=(PUBLIC_BASE_URL or str(request.base_url).rstrip("/")) + "/mcp",
    )


SALARY_WHOLE = "حقوق را بدون ممیز و به تومان کامل بنویسید؛ مثلاً ۴۵٬۰۰۰٬۰۰۰"
SALARY_INVALID = "حقوق ماهانه نامعتبر است"


def parse_salary(raw: str, existing: Decimal | None = None) -> tuple[Decimal | None, str | None]:
    """Whole toman only, like spending (#22): a new value with a fraction is rejected with a field error,
    while a legacy stored fractional salary re-sent unchanged is accepted. Never rounds."""
    from app.number_input import normalize_number_text

    try:
        text = normalize_number_text(raw or "")
    except ValueError:
        return None, SALARY_INVALID
    if text == "":
        return None, None  # nothing typed: keep the stored salary (the form never shows it)
    if text.startswith("-"):
        return None, SALARY_INVALID
    try:
        value = Decimal(text)
    except Exception:
        return None, SALARY_INVALID
    if "." in text and not (existing is not None and value == Decimal(existing)):
        return None, SALARY_WHOLE
    return value, None


CURRENT_PW_LOCKED = "چند بار پشت سر هم اشتباه شد. برای امنیت، تا حدود {n} دقیقهٔ دیگر دوباره امتحان کنید."


class CurrentPasswordLocked(Exception):
    """Too many wrong current passwords for this account; nothing was checked or saved."""

    def __init__(self, retry_after: int):
        super().__init__("current password locked")
        self.retry_after = retry_after

    @property
    def message(self) -> str:
        return CURRENT_PW_LOCKED.format(n=persian_digits(str(max(1, -(-self.retry_after // 60)))))


def _current_pw_key(user: User) -> str:
    return f"settings-pw:user:{user.id}"


def _current_password_ok(user: User, password: str) -> bool:
    """The settings forms' current-password check, with the login limit (shared by web and app, per account).
    A wrong password counts; a right one resets the count; while locked nothing is checked."""
    key, window = _current_pw_key(user), rate_limit.LOGIN_WINDOW_SECONDS
    wait = rate_limit.retry_after(key, rate_limit.LOGIN_FAILS_PER_USER, window)
    if wait:
        raise CurrentPasswordLocked(wait)
    if verify_password(password, user.password_hash):
        rate_limit.clear(key)
        return True
    rate_limit.record(key, window, rate_limit.LOGIN_FAILS_PER_USER)
    return False


def settings_section_changes(
    db: Session, user: User, section: str, *, full_name: str = "", username: str = "", mobile: str = "",
    salary_toman: str = "", current_password: str = "", new_password: str = "",
) -> tuple[dict[str, str], dict]:
    """Validate one settings section and return ({field: error}, {column: new value}). Writes no user columns.
    full_name must already be stripped and cut to 80 characters. Raises CurrentPasswordLocked when the
    current-password check is over its attempt limit."""
    errors: dict[str, str] = {}
    changes: dict = {}
    if section == "account":
        name = normalize_username(username)
        admin_error = admin_name_change_error(user.username, name)
        if validate_username(name):
            errors["username"] = USERNAME_ERROR
        elif admin_error:
            errors["username"] = admin_error
        elif db.query(User).filter(User.username == name, User.id != user.id).first() is not None:
            errors["username"] = "این نام کاربری قبلاً ثبت شده"
        phone, phone_error = _parse_mobile(mobile)
        if phone_error:
            errors["mobile"] = phone_error
        if name != user.username and "username" not in errors:
            if current_password == "":
                errors["current_password"] = CURRENT_PW_MISSING_USER
            elif not _current_password_ok(user, current_password):
                errors["current_password"] = CURRENT_PW_WRONG
        changes = {"full_name": full_name, "username": name, "mobile": phone or ""}
    elif section == "salary":
        salary, salary_error = parse_salary(salary_toman, Decimal(user.salary_toman or 0))
        if salary_error:
            errors["salary_toman"] = salary_error
        changes = {"salary_toman": salary} if salary is not None else {}
    else:  # password
        if validate_password(new_password):
            errors["new_password"] = PASSWORD_ERROR
        if current_password == "":
            errors["current_password"] = CURRENT_PW_MISSING_PW
        elif not _current_password_ok(user, current_password):
            errors["current_password"] = CURRENT_PW_WRONG
        if not errors:
            changes = {"password_hash": hash_password(new_password)}
    return errors, changes


@router.post("/profile/account")
async def profile_account(
    request: Request,
    full_name: str = Form(""),
    username: str = Form(""),
    mobile: str = Form(""),
    salary_toman: str = Form(""),
    current_password: str = Form(""),
    new_password: str = Form(""),
    section: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    """One route for every settings section. Only the posted `section`'s fields are read, validated and
    saved (account: name/username/mobile; salary: salary_toman; password: current + new password);
    every other column is left exactly as stored. Fetch callers (Accept: application/json) get 422 JSON."""
    require_csrf(request, csrf)
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    section = section if section in SECTIONS else "account"
    account = {
        "full_name": full_name.strip()[:80] if section == "account" else (user.full_name or ""),
        "username": username if section == "account" else user.username,
        "mobile": mobile if section == "account" else (user.mobile or ""),
        "salary_toman": "",  # never echoed back into the page
    }
    try:
        errors, changes = settings_section_changes(
            db, user, section, full_name=account["full_name"], username=username, mobile=mobile,
            salary_toman=salary_toman, current_password=current_password, new_password=new_password,
        )
    except CurrentPasswordLocked as locked:
        retry = {"Retry-After": str(locked.retry_after)}
        errors = {"current_password": locked.message}
        if _wants_json(request):
            return JSONResponse({"errors": errors, "retry_after": locked.retry_after}, status_code=429, headers=retry)
        page = _render_account_error(request, db, user, errors, account, section)
        page.status_code = 429
        page.headers.update(retry)
        return page
    if errors:
        if _wants_json(request):
            return JSONResponse({"errors": errors}, status_code=422)
        return _render_account_error(request, db, user, errors, account, section)
    for key, value in changes.items():
        setattr(user, key, value)
    db.commit()
    if "password_hash" in changes:
        rotate_session(request, user)
    title, detail = SAVED_FA[section]
    flash(request, f"{title}. {detail}")
    if _wants_json(request):
        return JSONResponse({"ok": True, "title": title, "detail": detail})
    return RedirectResponse("/profile", status_code=303)


@router.post("/profile")
async def profile_save(
    request: Request,
    background_tasks: BackgroundTasks,
    gold_grams: str | None = Form(None),
    coin_emami: str | None = Form(None),
    coin_bahar: str | None = Form(None),
    coin_half: str | None = Form(None),
    coin_quarter: str | None = Form(None),
    coin_gram: str | None = Form(None),
    silver_grams: str | None = Form(None),
    btc: str | None = Form(None),
    ada: str | None = Form(None),
    eth: str | None = Form(None),
    sol: str | None = Form(None),
    doge: str | None = Form(None),
    matic: str | None = Form(None),
    usd: str | None = Form(None),
    eur: str | None = Form(None),
    usdt: str | None = Form(None),
    cash_toman: str | None = Form(None),
    cash_toman_keep: str = Form(""),
    gold_grams_buy: str | None = Form(None),
    coin_emami_buy: str | None = Form(None),
    coin_bahar_buy: str | None = Form(None),
    coin_half_buy: str | None = Form(None),
    coin_quarter_buy: str | None = Form(None),
    coin_gram_buy: str | None = Form(None),
    silver_grams_buy: str | None = Form(None),
    btc_buy: str | None = Form(None),
    ada_buy: str | None = Form(None),
    eth_buy: str | None = Form(None),
    sol_buy: str | None = Form(None),
    doge_buy: str | None = Form(None),
    matic_buy: str | None = Form(None),
    usd_buy: str | None = Form(None),
    eur_buy: str | None = Form(None),
    usdt_buy: str | None = Form(None),
    next_url: str = Form("", alias="next"),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    cash_kept = cash_toman_keep == "1" and (cash_toman or "").strip() in ("", "0")
    if cash_kept:
        # the page sends cash empty until amounts.js fills it in: empty plus this marker means unchanged
        cash_toman = None
    posted = {
        "gold_grams": gold_grams,
        "coin_emami": coin_emami,
        "coin_bahar": coin_bahar,
        "coin_half": coin_half,
        "coin_quarter": coin_quarter,
        "coin_gram": coin_gram,
        "silver_grams": silver_grams,
        "btc": btc,
        "ada": ada,
        "eth": eth,
        "sol": sol,
        "doge": doge,
        "matic": matic,
        "usd": usd,
        "eur": eur,
        "usdt": usdt,
        "cash_toman": cash_toman,
    }
    posted_buy = {
        "gold_grams": gold_grams_buy, "coin_emami": coin_emami_buy, "coin_bahar": coin_bahar_buy,
        "coin_half": coin_half_buy, "coin_quarter": coin_quarter_buy, "coin_gram": coin_gram_buy,
        "silver_grams": silver_grams_buy, "btc": btc_buy, "ada": ada_buy, "eth": eth_buy, "sol": sol_buy,
        "doge": doge_buy, "matic": matic_buy, "usd": usd_buy, "eur": eur_buy, "usdt": usdt_buy,
    }
    # A field that is not in the post keeps its stored value; only the fields sent are validated and saved.
    # An empty value that is sent still means zero, as before.
    sent = [name for name in HOLDING_FORM_FIELDS if posted[name] is not None]
    # «قیمت خرید»: a field sent empty means «no cost basis» (clear it), unlike the quantity fields above.
    sent_buy = [name for name in BUY_PRICE_KEYS if posted_buy.get(name) is not None]
    stored = _stored_holdings(user)
    form = {name: (posted[name] if posted[name] is not None else stored[name]) for name in HOLDING_FORM_FIELDS}
    # the error page shows the same values as before this rule: what was typed, or «0» for a field not sent
    shown = {name: (posted[name] if posted[name] is not None else "0") for name in HOLDING_FORM_FIELDS}
    if cash_kept:
        shown["cash_toman"] = stored["cash_toman"] or "0"
    # Assets v2: validate every field first and collect {field: message}; nothing is assigned or committed
    # unless all of them are valid. A form post still gets the HTML page (now with inline errors);
    # a fetch() with Accept: application/json gets 422 {"ok": false, "error", "fields", "reasons"}.
    wants_json = "application/json" in (request.headers.get("accept") or "")
    reasons: dict[str, str] = {}
    for name in sent:
        reason = quantity_error(form[name], 2 if name == "cash_toman" else 8)
        if reason:
            reasons[name] = reason
    for name in sent_buy:
        reason = quantity_error(posted_buy[name], 2)
        if reason:
            reasons[f"{name}_buy"] = reason
    if reasons:
        from app.assets_page import render_assets

        summary = "یکی از مقادیر وارد شده نامعتبر است"
        fields = {k: field_error_message(r, 2 if k == "cash_toman" or k.endswith("_buy") else 8)
                 for k, r in reasons.items()}
        if wants_json:
            return JSONResponse({"ok": False, "error": summary, "fields": fields, "reasons": reasons}, status_code=422)
        return render_assets(request, db, user, form=shown, error=summary, field_errors=fields,
                             field_short={k: FIELD_ERROR_SHORT_FA[r] for k, r in reasons.items()})
    for name in sent:
        setattr(user, name, parse_decimal(form[name], field=name))
    for name in sent_buy:
        user.set_holding_buy(name, parse_decimal_text(posted_buy[name]))
    # the Sanjeh token is no longer part of this form: car card v2 uses /assets/car/* (app/car_routes.py)
    sanjeh_warning = None
    db.commit()
    # The chart gets its first point now, from stored prices; the background refresh adds a better-priced one.
    snapshot_at = snapshot_user_with_stored_prices(db, user)
    # Don't hold the redirect on chande.net (up to 20s): the next page renders with stored prices
    # (home v2 shows the stale/waiting line) and the fetch + snapshot run after the response is sent.
    background_tasks.add_task(refresh_prices_and_snapshot_user, user.id)
    # Only where we go next differs: the Assets page asks to come back to itself (exact internal path only).
    if next_url == "/assets":
        flash(request, sanjeh_warning or "ذخیره شد")
        if wants_json:
            return JSONResponse({"ok": True, "redirect": "/assets",
                                 "snapshot_at": snapshot_at.isoformat() if snapshot_at else None})
        return RedirectResponse("/assets", status_code=303)
    flash(request, sanjeh_warning or "موجودی ذخیره شد")
    return RedirectResponse("/dashboard", status_code=303)


HOLDING_FORM_FIELDS = (
    "gold_grams", "coin_emami", "coin_bahar", "coin_half", "coin_quarter", "coin_gram", "silver_grams",
    "btc", "ada", "eth", "sol", "doge", "matic", "usd", "eur", "usdt", "cash_toman",
)


def _stored_holdings(user: User) -> dict[str, str]:
    """Stored quantities as plain Latin text, exactly as saved ('' for zero)."""
    out = {}
    for name in HOLDING_FORM_FIELDS:
        value = Decimal(getattr(user, name) or 0)
        text = format(value, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        out[name] = "" if value == 0 else text
    return out


def holdings_form(user: User) -> dict[str, str]:
    return {
        "gold_grams": format_qty_input(Decimal(user.gold_grams or 0), 4),
        "coin_emami": format_qty_input(Decimal(user.coin_emami or 0), 2),
        "coin_bahar": format_qty_input(Decimal(user.coin_bahar or 0), 2),
        "coin_half": format_qty_input(Decimal(user.coin_half or 0), 2),
        "coin_quarter": format_qty_input(Decimal(user.coin_quarter or 0), 2),
        "coin_gram": format_qty_input(Decimal(user.coin_gram or 0), 2),
        "silver_grams": format_qty_input(Decimal(user.silver_grams or 0), 4),
        "btc": format_qty_input(Decimal(user.btc or 0), 8),
        "ada": format_qty_input(Decimal(user.ada or 0), 4),
        "eth": format_qty_input(Decimal(user.eth or 0), 8),
        "sol": format_qty_input(Decimal(user.sol or 0), 4),
        "doge": format_qty_input(Decimal(user.doge or 0), 4),
        "matic": format_qty_input(Decimal(user.matic or 0), 4),
        "usd": format_qty_input(Decimal(user.usd or 0), 2),
        "eur": format_qty_input(Decimal(user.eur or 0), 2),
        "usdt": format_qty_input(Decimal(user.usdt or 0), 2),
        "cash_toman": format_amount_input(Decimal(user.cash_toman or 0)),
    }


@router.get("/api/salary")
def salary_reveal(request: Request, db: Session = Depends(get_db)):
    """Salary and مانده for the signed-in user only, fetched when the eye button is tapped."""
    no_store = {"Cache-Control": "no-store, private", "Pragma": "no-cache", "Vary": "Cookie"}
    user = get_authenticated_user(request, db)
    if user is None:
        return JSONResponse({"error": "login"}, status_code=401, headers=no_store)
    from app.expenses import monthly_view

    monthly = monthly_view(db, user)
    return JSONResponse(
        {"salary": monthly["income_month_label"], "left": monthly["monthly_left_label"]},
        headers=no_store,
    )
