"""Daily spend list, form, and save routes."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import jdatetime
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.daily_spend import (
    JALALI_MONTHS,
    _color_for,
    categories_for_user,
    ensure_spend_categories,
    jalali_month_bounds,
    month_chart,
    next_sort_order,
    picker_categories,
    shift_jalali_month,
)
from app.category_style import group_badge
from app.db import get_db
from app.formatting import tehran_today, format_amount_input, format_jalali_date, format_toman, parse_jalali_parts, persian_digits
from app.models import DailySpend, SpendCategory, SpendMerchantCategory, User, merchant_name_key, utcnow
from app.number_input import parse_int_required
from app.spend_review import monthly_review
from app.spend_budgets import budget_month, budget_view, write_budget
from app.spend_validation import CATEGORY_MSG, FIELD_ORDER, FIELD_SHORT, month_length, summary_fa, validate_spend
from app.security import get_authenticated_user, parse_decimal, redirect_to_login, require_csrf
from app.web import flash, render

import re as _re

# A spend saved by the Android app from an SMS: an SMS category and the note carries the app's
# idempotency key «[<64 hex>]» (see api_sms_spend). Older notes start with the key; newer ones are
# «<merchant> [key] <SMS text>» so the merchant survives the 120-character cut. No DB column needed.
_SMS_KEY = _re.compile(r"\s*\[[0-9a-f]{64}\]\s*")
SMS_NOTE_MAX = 120
SMS_MERCHANT_MAX = 40

def _sms_merchant(body: str) -> str:
    """Merchant or description in an SMS text (see sms_note_text), cut to SMS_MERCHANT_MAX."""
    return sms_note_text(body)[:SMS_MERCHANT_MAX].strip()


def sms_note_for_storage(raw_note: str, idem: str) -> str:
    """Stored note for a new SMS spend: merchant first, then the key, then as much SMS text as fits."""
    raw_note = (raw_note or "").strip()
    if not idem:
        return raw_note[:SMS_NOTE_MAX]
    key = f"[{idem}]"
    merchant = _sms_merchant(raw_note) if _re.fullmatch(r"[0-9a-f]{64}", idem) else ""
    head = f"{merchant} {key}" if merchant else key
    return f"{head} {raw_note}".strip()[:SMS_NOTE_MAX]


def sms_note_key(note: str | None) -> tuple[str, str] | None:
    """(merchant, SMS text) around the key in a stored SMS note, old or new layout.

    None without a key, or when the text before the key could not be a stored merchant (digits, bank words).
    """
    note = note or ""
    m = _SMS_KEY.search(note)
    if m is None:
        return None
    merchant = note[:m.start()].strip()
    if merchant and (len(merchant) > SMS_MERCHANT_MAX or sms_note_text(merchant) != merchant):
        return None
    return merchant, note[m.end():].strip()


_SMS_KEY_ANY = _re.compile(r"\[[0-9a-fA-F]{64}\]")


_D = "0-9۰-۹٠-٩"
_SMS_DROP = [
    _re.compile(r"\[[0-9a-fA-F]{64}\]"),
    _re.compile(rf"(?:مانده|موجودی|موجود|بالانس)\s*[:：]?[^{_D}]{{0,20}}[{_D}][{_D},٬.]*\s*(?:ریال|تومان)?"),
    _re.compile(rf"[{_D}]{{1,4}}[/\-.][{_D}]{{1,2}}(?:[/\-.][{_D}]{{1,4}})?"),
    _re.compile(rf"[{_D}]{{1,2}}[:：][{_D}]{{2}}(?::[{_D}]{{2}})?"),
    _re.compile(rf"[-+]?[{_D}*][{_D}*,٬.\-]*[{_D}*]\s*[-+]?|\*+|[{_D}]"),
]
_SMS_WORDS = set("""بانک ملت ملی صادرات تجارت سامان پاسارگاد رسالت مسکن سپه کشاورزی پارسیان آینده شهر رفاه اقتصاد نوین
بلو بلوبانک توسعه تعاون پست سینا کارآفرین دی خاورمیانه گردشگری ایران زمین قوامین مهر انصار حکمت
برداشت برداشت: واریز انتقال کارت حساب حساو شبا مبلغ ریال تومان تاریخ ساعت پایانه کد پیگیری مرجع شماره
خرید پرداخت مانده موجودی بابت به از در با و ـ : - — + / . ، , ؛ ; ( ) ATM POS پوز خودپرداز""".split())
_SMS_EDGE = {"به", "از", "در", "با", "و", "بابت"}


def sms_note_text(body: str) -> str:
    """Merchant or description left in an SMS body once bank boilerplate, digits, dates, times and balance go."""
    s = body or ""
    for rx in _SMS_DROP:
        s = rx.sub(" ", s)
    tokens = [t.strip("،,:;؛()[]-_") for t in s.split()]
    kept = [t for t in tokens if t and t not in _SMS_WORDS]
    if not kept:
        return ""
    words = [t for t in tokens if t]
    first = words.index(kept[0])
    last = len(words) - 1 - words[::-1].index(kept[-1])
    span = [t for t in words[first:last + 1] if t not in _SMS_WORDS or t in _SMS_EDGE]
    while span and span[0] in _SMS_EDGE:
        span.pop(0)
    while span and span[-1] in _SMS_EDGE:
        span.pop()
    return " ".join(span)


SMS_COMMISSION_MAX_TOMAN = Decimal("50000")
SMS_COMMISSION_NAME = "کارمزد"
SMS_COMMISSION_SLUG = "sms_fee"


def is_sms_commission(amount_toman) -> bool:
    """An SMS spend strictly below SMS_COMMISSION_MAX_TOMAN toman is a bank fee; exactly the limit is not."""
    return Decimal(amount_toman) < SMS_COMMISSION_MAX_TOMAN


def _normalize_category_name(name: str | None) -> str:
    """Arabic ك/ي to Persian ک/ی, no ZWNJ, no whitespace."""
    text = (name or "").replace("\u0643", "\u06a9").replace("\u064a", "\u06cc").replace("\u200c", "")
    return "".join(text.split())


def commission_category(db: Session, user: User | None = None) -> SpendCategory:
    """The global «کارمزد» subcategory: the row with slug sms_fee; else one named «کارمزد» (an active one first),
    else created once under «پیامک». Found by slug first, so a renamed row keeps getting the fees."""
    by_slug = db.query(SpendCategory).filter(SpendCategory.slug == SMS_COMMISSION_SLUG).one_or_none()
    if by_slug is not None:
        return by_slug
    target = _normalize_category_name(SMS_COMMISSION_NAME)
    subcategories = (
        db.query(SpendCategory)
        .filter(SpendCategory.parent_id.isnot(None))
        .order_by(SpendCategory.archived.asc(), SpendCategory.id.asc())
        .all()
    )
    found = next((row for row in subcategories if _normalize_category_name(row.name) == target), None)
    if found is not None:
        return found
    parent = db.query(SpendCategory).filter(SpendCategory.slug == "sms").one()
    slug_taken = db.query(SpendCategory.id).filter(SpendCategory.slug == SMS_COMMISSION_SLUG).first() is not None
    row = SpendCategory(
        parent_id=parent.id,
        name=SMS_COMMISSION_NAME,
        slug=None if slug_taken else SMS_COMMISSION_SLUG,
        is_seed=False,
        sort_order=next_sort_order(db, parent.id),
    )
    db.add(row)
    db.flush()
    return row


def sms_spend_category_with_source(
    db: Session, user: User | None, amount_toman, raw_note: str = ""
) -> tuple[SpendCategory | None, str | None]:
    """Category and category_source for a new SMS spend.

    Commission (< 50,000 toman) always wins over merchant memory; otherwise use learned
    merchant memory if present for this user, else fall back to «بانک» (sms_bank).
    """
    if is_sms_commission(amount_toman):
        return commission_category(db, user), None
    if user is not None and raw_note:
        merchant = _sms_merchant(raw_note)
        m_key = merchant_name_key(merchant)
        if m_key:
            mem = (
                db.query(SpendMerchantCategory)
                .filter(SpendMerchantCategory.user_id == user.id, SpendMerchantCategory.merchant_key == m_key)
                .one_or_none()
            )
            if mem is not None:
                cat = db.get(SpendCategory, mem.category_id)
                if cat is not None and cat.parent_id is not None and not cat.archived:
                    parent = db.get(SpendCategory, cat.parent_id)
                    if parent is not None and not parent.archived:
                        return cat, "learned"
    return db.query(SpendCategory).filter(SpendCategory.slug == "sms_bank").one_or_none(), None


def sms_spend_category(db: Session, user: User | None, amount_toman) -> SpendCategory | None:
    """Category for a new SMS spend: «کارمزد» below the limit, otherwise «بانک»."""
    cat, _source = sms_spend_category_with_source(db, user, amount_toman)
    return cat


SOFT_DELETE_TTL_HOURS = 24
_NO_STORE = {"Cache-Control": "no-store, private", "Pragma": "no-cache", "Vary": "Cookie"}


def cleanup_deleted_spends(db: Session, now: datetime | None = None) -> int:
    """Hard-delete spends whose soft-delete timestamp is older than 24 hours."""
    cutoff = (now or utcnow()) - timedelta(hours=SOFT_DELETE_TTL_HOURS)
    removed = (
        db.query(DailySpend)
        .filter(DailySpend.deleted_at.isnot(None), DailySpend.deleted_at <= cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return int(removed or 0)


def learned_merchant_rows(db: Session, user: User) -> list[dict]:
    """Return learned merchant -> category pairs for settings (newest updated first)."""
    ensure_spend_categories(db, user)
    rows = (
        db.query(SpendMerchantCategory)
        .filter(SpendMerchantCategory.user_id == user.id)
        .order_by(SpendMerchantCategory.updated_at.desc(), SpendMerchantCategory.id.desc())
        .all()
    )
    if not rows:
        return []
    cats = {c.id: c for c in db.query(SpendCategory).all()}
    out: list[dict] = []
    for row in rows:
        child = cats.get(row.category_id)
        parent = cats.get(child.parent_id) if child and child.parent_id else None
        out.append({
            "id": row.id,
            "merchant_label": row.merchant_label,
            "category_id": row.category_id,
            "category_name": child.name if child else "سایر",
            "parent_name": parent.name if parent else (child.name if child else "سایر"),
        })
    return out


def sms_spend_parts(
    note: str | None, category_slug: str | None, category_name: str | None = None
) -> tuple[bool, str]:
    """(from_sms, note shown to the user) for one spend.

    A note that carries the app's SMS key (at the start, or after the merchant in newer notes) marks an SMS
    spend in any category (bank, «کارمزد» or one the user picked later): only its merchant or description
    part is shown (see sms_note_text), a stored merchant once and as is; when nothing is left, the
    «از پیامک» tag alone stands for it.
    Any other note is shown as saved, minus a stray key. Stored notes are not changed.
    """
    note = note or ""
    parts = sms_note_key(note)
    if parts:
        merchant, text = parts
        return True, merchant or sms_note_text(text)
    return False, _re.sub(r"\s{2,}", " ", _SMS_KEY_ANY.sub("", note)).strip()

router = APIRouter()


def _day_label(spent, today, yesterday) -> str:
    base = f"{persian_digits(str(spent.day))} {JALALI_MONTHS[spent.month - 1]}"
    if spent == today:
        return f"امروز، {base}"
    if spent == yesterday:
        return f"دیروز، {base}"
    return base


def _rel_label(spent, today, yesterday) -> str:
    if spent == today:
        return "امروز"
    if spent == yesterday:
        return "دیروز"
    return f"{persian_digits(str(spent.day))} {JALALI_MONTHS[spent.month - 1]}"

def _viewed_jalali_month(request: Request, jy: str | None = None, jm: str | None = None) -> tuple[int, int]:
    today = tehran_today()
    year_raw = jy if jy is not None else request.query_params.get("jy", "")
    month_raw = jm if jm is not None else request.query_params.get("jm", "")
    try:
        year = parse_int_required(str(year_raw))
        month = parse_int_required(str(month_raw))
        jdatetime.date(year, month, 1)
    except (TypeError, ValueError):
        return today.year, today.month
    return year, month


def daily_view(
    db: Session,
    user: User,
    request: Request,
    *,
    spend_form: dict | None = None,
    jy: str | None = None,
    jm: str | None = None,
    editing_spend_id: int | None = None,
    spend_errors: dict | None = None,
) -> dict:
    ensure_spend_categories(db, user)
    has_any = (
        db.query(DailySpend.id)
        .filter(DailySpend.user_id == user.id, DailySpend.deleted_at.is_(None))
        .first()
        is not None
    )
    year, month = _viewed_jalali_month(request, jy, jm)
    parents, children = categories_for_user(db, user)
    parent_by_id = {row.id: row for row in parents}
    child_by_id = {row.id: row for row in children}
    start, end = jalali_month_bounds(year, month)
    spends = (
        db.query(DailySpend)
        .filter(
            DailySpend.user_id == user.id,
            DailySpend.deleted_at.is_(None),
            DailySpend.spent_on >= start,
            DailySpend.spent_on < end,
        )
        .order_by(DailySpend.spent_on.desc(), DailySpend.id.desc())
        .all()
    )
    today_g = tehran_today().togregorian()
    today_total = sum(
        (
            Decimal(row.amount_toman)
            for row in db.query(DailySpend)
            .filter(DailySpend.user_id == user.id, DailySpend.deleted_at.is_(None), DailySpend.spent_on == today_g)
            .all()
        ),
        Decimal("0"),
    )
    slices, month_total = month_chart(db, user, year, month)
    parent_index = {row.id: i for i, row in enumerate(parents)}
    today_j = tehran_today()
    yesterday_j = today_j - timedelta(days=1)
    day_totals: dict = {}
    category_totals: dict[int, Decimal] = {}
    for row in spends:
        day_totals[row.spent_on] = day_totals.get(row.spent_on, Decimal("0")) + Decimal(row.amount_toman)
    rows = []
    for row in spends:
        child = child_by_id.get(row.category_id)
        parent = parent_by_id.get(child.parent_id) if child and child.parent_id else None
        if child is None and row.category_id in parent_by_id:
            parent = parent_by_id[row.category_id]  # stored on the parent itself: show the parent, never «—»
        if parent is not None:
            category_totals[parent.id] = category_totals.get(parent.id, Decimal(0)) + row.amount_toman
        spent = jdatetime.date.fromgregorian(date=row.spent_on)
        name = child.name if child else (parent.name if parent else "سایر")
        parent_name = parent.name if parent else name
        from_sms, note_display = sms_spend_parts(row.note, child.slug if child else None, child.name if child else None)
        is_sms_bank = bool(from_sms and child is not None and child.slug == "sms_bank")
        merchant_label = (note_display if from_sms else "")[:80].strip()
        rows.append(
            {
                "id": row.id,
                "date_label": format_jalali_date(spent),
                "spent_on": row.spent_on,
                "day_label": _day_label(spent, today_j, yesterday_j),
                "rel_label": _rel_label(spent, today_j, yesterday_j),
                "parent_name": parent_name,
                "child_name": name,
                "name": name,
                "color": _color_for(parent, parent_index.get(parent.id, 0)) if parent else "#475569",
                "initial": group_badge(parent.icon if parent else None, parent_name),
                "amount_label": format_toman(Decimal(row.amount_toman)),
                "note": row.note or "",
                "from_sms": from_sms,
                "is_sms_bank": is_sms_bank,
                "category_source": row.category_source,
                "merchant_label": merchant_label,
                "note_display": note_display,
                "year": spent.year,
                "month": spent.month,
                "day": spent.day,
                "parent_id": parent.id if parent else "",
                "category_id": row.category_id,
                "amount_raw": format_amount_input(Decimal(row.amount_toman)),
            }
        )
    edit_raw = request.query_params.get("edit_spend", "")
    if editing_spend_id is None and edit_raw.isdigit():
        editing_spend_id = int(edit_raw)
    editing = next((row for row in rows if editing_spend_id and row["id"] == editing_spend_id), None)
    full_month_total = sum(day_totals.values(), Decimal(0))
    category = request.query_params.get("category", "")
    try:
        selected_category = parent_by_id.get(parse_int_required(category))
    except ValueError:
        selected_category = None
    if selected_category is not None:
        rows = [row for row in rows if row["parent_id"] == selected_category.id]
        day_totals = {}
        for row in spends:
            child = child_by_id.get(row.category_id)
            if (child.parent_id if child else row.category_id) == selected_category.id:
                day_totals[row.spent_on] = day_totals.get(row.spent_on, Decimal(0)) + row.amount_toman
    page_size = 15
    page_count = max(1, (len(rows) + page_size - 1) // page_size)
    page_raw = request.query_params.get("page", "1")
    try:
        page = parse_int_required(str(page_raw))
    except ValueError:
        page = 1
    page = min(max(page, 1), page_count)
    visible = rows[: page * page_size]  # «نمایش ۱۵ خرج بیشتر» grows the list instead of replacing it
    groups: list[dict] = []
    for row in visible:
        if not groups or groups[-1]["date"] != row["spent_on"]:
            groups.append({"date": row["spent_on"], "label": row["day_label"],
                           "total_label": format_toman(day_totals[row["spent_on"]]), "rows": []})
        groups[-1]["rows"].append(row)
    month_name = JALALI_MONTHS[month - 1]
    sorted_slices = sorted(slices, key=lambda x: -x["amount"])
    for item in sorted_slices:
        item["share"] = round(item["amount"] * 100 / float(month_total)) if month_total else 0
        item["share_label"] = persian_digits(str(item["share"])) + "٪"
        item["amount_label"] = format_toman(Decimal(str(item["amount"])))
    if spend_form is None and editing:
        spend_form = {
            "amount_toman": editing["amount_raw"],
            "year": str(editing["year"]),
            "month": str(editing["month"]),
            "day": str(editing["day"]),
            "parent_id": str(editing["parent_id"]),
            "category_id": str(editing["category_id"]),
            "note": editing["note_display"],
        }
    keep_id = editing["category_id"] if editing else None
    picker_parents, picker_children = picker_categories(parents, children, keep_id)
    if spend_form is None:
        today = tehran_today()
        if (year, month) < (today.year, today.month):
            fy, fm, fd = year, month, month_length(year, month)
        else:
            fy, fm, fd = today.year, today.month, today.day
        spend_form = {
            "amount_toman": "",
            "year": str(fy),
            "month": str(fm),
            "day": str(fd),
            "parent_id": "",
            "category_id": "",
            "note": "",
        }
    prev_year, prev_month = shift_jalali_month(year, month, -1)
    next_year, next_month = shift_jalali_month(year, month, 1)
    budget = budget_view(
        db, user.id, year, month, parents, {child.parent_id for child in children if not child.archived},
        full_month_total, category_totals,
    )
    return {
        "daily_rows": visible,
        "daily_page": page,
        "daily_page_count": page_count,
        "daily_page_label": persian_digits(str(page)),
        "daily_page_count_label": persian_digits(str(page_count)),
        "daily_parents": [
            {"id": row.id, "name": row.name, "color": _color_for(row, parent_index[row.id]), "slug": row.slug or ""}
            for row in picker_parents
        ],
        "daily_children": [
            {"id": row.id, "name": row.name, "parent_id": row.parent_id} for row in picker_children
        ],
        "daily_today_label": format_toman(today_total),
        "daily_month_label": format_toman(month_total),
        "daily_budget": budget,
        "daily_review": monthly_review(db, user.id, year, month, today_j, spends, parents, children, budget),
        "daily_category": selected_category,
        "daily_month_title": f"{JALALI_MONTHS[month - 1]} {persian_digits(str(year))}",
        "daily_slices": slices,
        "daily_top": sorted_slices[:4],
        "daily_rest": sorted_slices[4:],
        "daily_rest_label": persian_digits(str(len(sorted_slices) - 4)),
        "daily_groups": groups,
        "daily_total_count": len(rows),
        "daily_count_label": f"{persian_digits(str(len(visible)))} از {persian_digits(str(len(rows)))} خرج در {month_name}",
        "daily_more_label": f"نمایش {persian_digits(str(min(page_size, len(rows) - len(visible))))} خرج بیشتر",
        "daily_has_more": len(visible) < len(rows),
        "daily_month_name": month_name,
        "daily_is_current_month": (year, month) == (today_j.year, today_j.month),
        "daily_is_future_month": (year, month) > (today_j.year, today_j.month),
        "daily_month_kind": (
            "current" if (year, month) == (today_j.year, today_j.month)
            else "future" if (year, month) > (today_j.year, today_j.month)
            else "past"
        ),
        "daily_last_day_parts": [year, month, month_length(year, month)],
        "daily_today_chip": f"امروز، {persian_digits(str(today_j.day))} {JALALI_MONTHS[today_j.month - 1]}",
        "daily_today_parts": [today_j.year, today_j.month, today_j.day],
        "daily_yesterday_parts": [yesterday_j.year, yesterday_j.month, yesterday_j.day],
        "daily_has_any": has_any,
        "spend_errors": spend_errors or {},
        "spend_error_summary": summary_fa(len(spend_errors)) if spend_errors else "",
        "spend_error_links": [(f, FIELD_SHORT[f]) for f in FIELD_ORDER if spend_errors and f in spend_errors],
        "daily_prev_year": prev_year,
        "daily_prev_month": prev_month,
        "daily_next_year": next_year,
        "daily_next_month": next_month,
        "daily_year": year,
        "daily_month": month,
        "spend_form": spend_form,
        "editing_spend_id": editing["id"] if editing else editing_spend_id,
        "spend_orig_amount": _orig_amount(db, user, editing["id"] if editing else editing_spend_id),
        "spend_open_add": request.query_params.get("add") == "1",
    }


def _orig_amount(db: Session, user: User, spend_id: int | None) -> str:
    """Stored amount (Latin, no grouping) of the row being edited; lets an unchanged legacy fraction save again."""
    if not spend_id:
        return ""
    row = db.get(DailySpend, spend_id)
    if row is None or row.user_id != user.id or row.deleted_at is not None:
        return ""
    return format(Decimal(row.amount_toman).normalize(), "f")


def _spend_form_dict(amount, year, month, day, category_id, note, parent_id: str = "") -> dict:
    return {
        "amount_toman": amount,
        "year": year,
        "month": month,
        "day": day,
        "parent_id": parent_id,
        "category_id": category_id,
        "note": (note or "").strip()[:120],
    }


def apply_spend_write(
    db: Session,
    user: User,
    spend_id: int | None,
    amount_toman: str,
    year: str,
    month: str,
    day: str,
    category_id: str,
    note: str,
    parent_id: str = "",
) -> tuple[dict, int, dict | None]:
    """Shared create/edit for the HTML form and the native JSON API.

    Returns (payload, status, form_on_error). form_on_error is set only when status is 422 so the
    HTML path can re-render the same fields the user typed.
    """
    ensure_spend_categories(db, user)
    form = _spend_form_dict(amount_toman, year, month, day, category_id, note, parent_id)
    existing_amount = None
    current_category_id = None
    if spend_id is not None:
        current = db.get(DailySpend, spend_id)
        if current is not None and current.user_id == user.id and current.deleted_at is None:
            existing_amount = Decimal(current.amount_toman)
            current_category_id = current.category_id
    errors, amount, spent = validate_spend(amount_toman, year, month, day, existing_amount)
    child = None
    if category_id.isdigit():
        child = db.get(SpendCategory, int(category_id))
    kept_archived = child is not None and current_category_id == child.id
    if child is None or child.parent_id is None or (child.archived and not kept_archived):
        errors["category_id"] = CATEGORY_MSG
        child = None
    if errors or amount is None or spent is None or child is None:
        ordered = {f: errors[f] for f in FIELD_ORDER if f in errors}
        first = next(iter(ordered.values()), "خرج ذخیره نشد")
        return {"ok": False, "error": first, "fields": ordered}, 422, form
    if spend_id is None:
        row = DailySpend(
            user_id=user.id,
            category_id=child.id,
            amount_toman=amount,
            spent_on=spent.togregorian(),
            note=form["note"],
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        title = "خرج روزانه ذخیره شد."
        spend_id_out = row.id
    else:
        item = db.get(DailySpend, spend_id)
        if item is None or item.user_id != user.id or item.deleted_at is not None:
            return {"ok": False, "error": "خرج پیدا نشد.", "redirect": "/dashboard?tab=daily"}, 404, None
        item.category_id = child.id
        item.amount_toman = amount
        item.spent_on = spent.togregorian()
        if form["note"] != sms_spend_parts(item.note, None)[1]:
            item.note = form["note"]
        db.commit()
        title = "خرج روزانه به‌روز شد."
        spend_id_out = item.id
    target = f"/dashboard?tab=daily&jy={spent.year}&jm={spent.month}"
    return {
        "ok": True,
        "id": spend_id_out,
        "title": title,
        "redirect": target,
        "year": spent.year,
        "month": spent.month,
    }, 200, None


def soft_delete_spend(db: Session, user: User, spend_id: int) -> tuple[dict, int]:
    item = db.get(DailySpend, spend_id)
    if item is None or item.user_id != user.id or item.deleted_at is not None:
        return {"ok": False, "error": "not_found"}, 404
    item.deleted_at = utcnow()
    db.commit()
    return {"ok": True, "id": item.id}, 200


def _save_daily_spend(
    request: Request,
    db: Session,
    user: User,
    spend_id: int | None,
    amount_toman: str,
    year: str,
    month: str,
    day: str,
    category_id: str,
    note: str,
    parent_id: str,
    jy: str,
    jm: str,
) -> HTMLResponse | RedirectResponse:
    payload, status, form = apply_spend_write(
        db, user, spend_id, amount_toman, year, month, day, category_id, note, parent_id,
    )
    wants_json = "application/json" in request.headers.get("accept", "")
    if status == 422:
        if wants_json:
            return JSONResponse(payload, status_code=422)
        return _render_daily_error(
            request,
            db,
            user,
            None,
            form or _spend_form_dict(amount_toman, year, month, day, category_id, note, parent_id),
            jy=jy,
            jm=jm,
            editing_spend_id=spend_id,
            spend_errors=payload.get("fields") or {},
        )
    if status == 404:
        if wants_json:
            return JSONResponse(payload, status_code=404)
        from app.errors import html_error_response
        return html_error_response(request, 404)
    if wants_json:
        # Web AJAX still expects only ok + redirect; native /api/spends returns the fuller payload.
        return JSONResponse({"ok": True, "redirect": payload["redirect"]})
    flash(request, payload["title"])
    return RedirectResponse(payload["redirect"], status_code=303)


def _render_daily_error(
    request: Request,
    db: Session,
    user: User,
    error: str | None,
    spend_form: dict,
    *,
    jy: str,
    jm: str,
    editing_spend_id: int | None,
    spend_errors: dict | None = None,
):
    return render(
        request,
        "dashboard.html",
        db,
        error=error,
        flash=None,
        flash_error=False,
        tab="daily",
        **daily_view(
            db,
            user,
            request,
            spend_form=spend_form,
            jy=jy,
            jm=jm,
            editing_spend_id=editing_spend_id,
            spend_errors=spend_errors,
        ),
    )


@router.post("/profile/spend-budget")
async def profile_spend_budget(
    request: Request,
    jy: str = Form(""),
    jm: str = Form(""),
    scope: str = Form(""),
    amount_toman: str = Form(""),
    action: str = Form("save"),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    year = month = None
    try:
        year, month = budget_month(jy, jm)
        write_budget(db, user.id, year, month, scope, amount_toman, action)
    except ValueError as exc:
        response = render(
            request, "dashboard.html", db, tab="daily",
            budget_error=str(exc), budget_scope=scope, budget_amount=amount_toman[:40],
            **daily_view(db, user, request, jy=str(year or ""), jm=str(month or "")),
        )
        response.status_code = 422
        return response
    return RedirectResponse(f"/dashboard?tab=daily&jy={year}&jm={month}#monthly-budget", status_code=303)


@router.post("/profile/spends")
async def profile_add_spend(
    request: Request,
    amount_toman: str = Form(""),
    year: str = Form(""),
    month: str = Form(""),
    day: str = Form(""),
    parent_id: str = Form(""),
    category_id: str = Form(""),
    note: str = Form(""),
    jy: str = Form(""),
    jm: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    return _save_daily_spend(
        request, db, user, None, amount_toman, year, month, day, category_id, note, parent_id, jy, jm
    )


@router.post("/profile/spends/{spend_id}")
async def profile_edit_spend(
    spend_id: int,
    request: Request,
    amount_toman: str = Form(""),
    year: str = Form(""),
    month: str = Form(""),
    day: str = Form(""),
    parent_id: str = Form(""),
    category_id: str = Form(""),
    note: str = Form(""),
    jy: str = Form(""),
    jm: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    user = get_authenticated_user(request, db)
    if user is None:
        return redirect_to_login(request)
    return _save_daily_spend(
        request, db, user, spend_id, amount_toman, year, month, day, category_id, note, parent_id, jy, jm
    )


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


async def _json_body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _submitted_csrf(request: Request, body: dict | None = None, form_csrf: str = "") -> str | None:
    return request.headers.get("x-csrf-token") or (body.get("csrf") if body else None) or form_csrf


@router.post("/profile/spends/{spend_id}/delete")
async def profile_delete_spend(
    spend_id: int,
    request: Request,
    jy: str = Form(""),
    jm: str = Form(""),
    page: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    wants_json = _wants_json(request)
    body = await _json_body(request) if "application/json" in request.headers.get("content-type", "") else {}
    require_csrf(request, _submitted_csrf(request, body, csrf))
    user = get_authenticated_user(request, db)
    if user is None:
        if wants_json:
            return JSONResponse({"ok": False, "error": "login"}, status_code=401, headers=_NO_STORE)
        return redirect_to_login(request)
    payload, status = soft_delete_spend(db, user, spend_id)
    if status != 200:
        if wants_json:
            return JSONResponse(payload, status_code=status, headers=_NO_STORE)
        from app.errors import html_error_response
        return html_error_response(request, 404)
    if wants_json:
        return JSONResponse(payload, headers=_NO_STORE)
    flash(request, "خرج روزانه حذف شد.")
    target = f"/dashboard?tab=daily&jy={jy}&jm={jm}"
    if page.isdigit() and int(page) > 1:
        target += f"&page={int(page)}"
    return RedirectResponse(target, status_code=303)


@router.post("/profile/spends/{spend_id}/restore")
async def profile_restore_spend(spend_id: int, request: Request, db: Session = Depends(get_db)):
    body = await _json_body(request)
    require_csrf(request, _submitted_csrf(request, body))
    user = get_authenticated_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "error": "login"}, status_code=401, headers=_NO_STORE)
    item = db.get(DailySpend, spend_id)
    if item is None or item.user_id != user.id or item.deleted_at is None:
        return JSONResponse({"ok": False, "error": "gone"}, status_code=409, headers=_NO_STORE)
    item.deleted_at = None
    db.commit()
    return JSONResponse({"ok": True, "id": item.id}, headers=_NO_STORE)


@router.api_route("/profile/spends/{spend_id}/category", methods=["POST", "PATCH"])
async def profile_spend_category(spend_id: int, request: Request, db: Session = Depends(get_db)):
    body = await _json_body(request)
    require_csrf(request, _submitted_csrf(request, body))
    user = get_authenticated_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "error": "login"}, status_code=401, headers=_NO_STORE)
    item = db.get(DailySpend, spend_id)
    if item is None or item.user_id != user.id or item.deleted_at is not None:
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404, headers=_NO_STORE)

    raw_cid = body.get("category_id")
    if not (isinstance(raw_cid, int) or (isinstance(raw_cid, str) and raw_cid.isdigit())):
        return JSONResponse({"ok": False, "error": "category"}, status_code=422, headers=_NO_STORE)
    child = db.get(SpendCategory, int(raw_cid))
    is_undo = bool(body.get("undo")) or ("category_source" in body)
    if child is None or child.parent_id is None:
        return JSONResponse({"ok": False, "error": "category"}, status_code=422, headers=_NO_STORE)
    parent = db.get(SpendCategory, child.parent_id)
    if parent is None:
        return JSONResponse({"ok": False, "error": "category"}, status_code=422, headers=_NO_STORE)
    if not is_undo and (child.archived or parent.archived or parent.slug == "sms"):
        return JSONResponse({"ok": False, "error": "category"}, status_code=422, headers=_NO_STORE)

    prev_category_id = item.category_id
    prev_category_source = item.category_source

    item.category_id = child.id
    if "category_source" in body:
        src = body.get("category_source")
        item.category_source = "learned" if src == "learned" else None
    else:
        item.category_source = None

    undo_memory_id = None
    restore_memory_id = None
    restore_memory_category_id = None

    if bool(body.get("remember_merchant")) and not is_undo:
        from_sms, note_display = sms_spend_parts(item.note, child.slug, child.name)
        merchant_label = (note_display if from_sms else "")[:80].strip()
        m_key = merchant_name_key(merchant_label)
        if m_key:
            existing_mem = (
                db.query(SpendMerchantCategory)
                .filter(SpendMerchantCategory.user_id == user.id, SpendMerchantCategory.merchant_key == m_key)
                .one_or_none()
            )
            if existing_mem is not None:
                restore_memory_id = existing_mem.id
                restore_memory_category_id = existing_mem.category_id
                existing_mem.category_id = child.id
                existing_mem.merchant_label = merchant_label
                existing_mem.updated_at = utcnow()
            else:
                mem = SpendMerchantCategory(
                    user_id=user.id,
                    merchant_key=m_key,
                    merchant_label=merchant_label,
                    category_id=child.id,
                )
                db.add(mem)
                db.flush()
                undo_memory_id = mem.id

    if is_undo:
        del_mem_id = body.get("undo_memory_id")
        if isinstance(del_mem_id, int) or (isinstance(del_mem_id, str) and del_mem_id.isdigit()):
            mem = db.get(SpendMerchantCategory, int(del_mem_id))
            if mem is not None and mem.user_id == user.id:
                db.delete(mem)
        rest_mem_id = body.get("restore_memory_id")
        rest_cat_id = body.get("restore_memory_category_id")
        if (isinstance(rest_mem_id, int) or (isinstance(rest_mem_id, str) and rest_mem_id.isdigit())) and (
            isinstance(rest_cat_id, int) or (isinstance(rest_cat_id, str) and rest_cat_id.isdigit())
        ):
            mem = db.get(SpendMerchantCategory, int(rest_mem_id))
            old_cat = db.get(SpendCategory, int(rest_cat_id))
            if mem is not None and mem.user_id == user.id and old_cat is not None and old_cat.parent_id is not None:
                mem.category_id = old_cat.id
                mem.updated_at = utcnow()

    db.commit()
    parents, _ = categories_for_user(db, user)
    parent_index = {row.id: i for i, row in enumerate(parents)}
    from_sms, note_display = sms_spend_parts(item.note, child.slug, child.name)
    return JSONResponse(
        {
            "ok": True,
            "id": item.id,
            "category_id": child.id,
            "parent_id": parent.id,
            "child_name": child.name,
            "parent_name": parent.name,
            "color": _color_for(parent, parent_index.get(parent.id, 0)),
            "initial": group_badge(parent.icon, parent.name),
            "from_sms": from_sms,
            "is_sms_bank": bool(from_sms and child.slug == "sms_bank"),
            "category_source": item.category_source,
            "note_display": note_display,
            "prev_category_id": prev_category_id,
            "prev_category_source": prev_category_source,
            "undo_memory_id": undo_memory_id,
            "restore_memory_id": restore_memory_id,
            "restore_memory_category_id": restore_memory_category_id,
        },
        headers=_NO_STORE,
    )


@router.get("/api/merchant-categories")
async def api_list_merchant_categories(request: Request, db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "error": "login"}, status_code=401, headers=_NO_STORE)
    return JSONResponse({"items": learned_merchant_rows(db, user)}, headers=_NO_STORE)


@router.delete("/api/merchant-categories/{mem_id}")
async def api_delete_merchant_category(mem_id: int, request: Request, db: Session = Depends(get_db)):
    body = await _json_body(request)
    require_csrf(request, _submitted_csrf(request, body))
    user = get_authenticated_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "error": "login"}, status_code=401, headers=_NO_STORE)
    mem = db.get(SpendMerchantCategory, mem_id)
    if mem is None or mem.user_id != user.id:
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404, headers=_NO_STORE)
    db.delete(mem)
    db.commit()
    return JSONResponse({"ok": True, "id": mem_id}, headers=_NO_STORE)


SMS_QUEUE_MAX_AGE_DAYS = 7


def sms_spent_on(sms_at, today):
    """A spend queued on the phone while logged out keeps the SMS's own Tehran date (sms_at = epoch ms).

    Missing, invalid, future or older than SMS_QUEUE_MAX_AGE_DAYS -> today, as before.
    """
    from datetime import datetime, timezone

    from app.formatting import TEHRAN

    try:
        ms = int(sms_at)
        day = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).astimezone(TEHRAN).date()
    except (TypeError, ValueError, OverflowError, OSError):
        return today
    if day > today or (today - day).days > SMS_QUEUE_MAX_AGE_DAYS:
        return today
    return day


@router.post("/api/sms-spend")
async def api_sms_spend(request: Request, db: Session = Depends(get_db)):
    user = get_authenticated_user(request, db)
    if user is None:
        return JSONResponse({"ok": False, "error": "login"}, status_code=401)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "invalid"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"ok": False, "error": "invalid"}, status_code=400)
    try:
        amount = parse_decimal(str(payload.get("amount_toman", "")), field="مبلغ")
    except Exception:
        return JSONResponse({"ok": False, "error": "amount"}, status_code=400)
    if amount <= 0:
        return JSONResponse({"ok": False, "error": "amount"}, status_code=400)
    raw_note = str(payload.get("note") or "").strip()
    idem = str(payload.get("idempotency_key") or "").strip()[:64]
    note = sms_note_for_storage(raw_note, idem)
    ensure_spend_categories(db, user)
    child, category_source = sms_spend_category_with_source(db, user, amount, raw_note)
    if child is None:
        return JSONResponse({"ok": False, "error": "category"}, status_code=500)
    spent_on = sms_spent_on(payload.get("sms_at"), tehran_today().togregorian())
    duplicate_query = db.query(DailySpend).filter(DailySpend.user_id == user.id, DailySpend.deleted_at.is_(None))
    if idem:
        duplicate = duplicate_query.filter(func.instr(DailySpend.note, f"[{idem}]") > 0).first()
    else:
        duplicate = duplicate_query.filter(
            DailySpend.category_id == child.id,
            DailySpend.amount_toman == amount,
            DailySpend.spent_on == spent_on,
            DailySpend.note == note,
        ).first()
    if duplicate is not None:
        return JSONResponse({"ok": True, "id": duplicate.id, "duplicate": True})
    item = DailySpend(
        user_id=user.id,
        category_id=child.id,
        amount_toman=amount,
        spent_on=spent_on,
        note=note,
        category_source=category_source,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return JSONResponse({"ok": True, "id": item.id})
