"""«دریافت داده‌های من»: one zip of UTF-8 (BOM) CSV files with the signed-in user's own data.

Every query is scoped to `user.id`. Columns are listed by hand per file, so tokens, the password hash, the MCP
token hash, push tokens and the session never reach the zip, and a column added to a model later is not exported
by accident. Soft-deleted spends and loans are left out. Salary is written only when the user asks for it.
"""
from __future__ import annotations

import csv
import io
import zipfile
from datetime import date, datetime, timezone
from decimal import Decimal

import jdatetime
from sqlalchemy.orm import Session

from app.formatting import TEHRAN
from app.models import (
    CustomAsset, DailySpend, Debt, DebtPayment, MonthlyExpense, MonthlySpendBudget, SpendCategory, SpendMerchantCategory, User,
)
from app.spends import sms_spend_parts

BOM = "\ufeff"
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")

HOLDING_LABELS = {
    "gold_grams": ("طلا ۱۸ عیار", "گرم"),
    "coin_emami": ("سکه امامی", "عدد"),
    "coin_bahar": ("سکه بهار آزادی", "عدد"),
    "coin_half": ("نیم سکه", "عدد"),
    "coin_quarter": ("ربع سکه", "عدد"),
    "coin_gram": ("سکه گرمی", "عدد"),
    "silver_grams": ("نقره", "گرم"),
    "btc": ("بیت‌کوین", "واحد"),
    "ada": ("کاردانو", "واحد"),
    "eth": ("اتریوم", "واحد"),
    "sol": ("سولانا", "واحد"),
    "doge": ("دوج‌کوین", "واحد"),
    "matic": ("پالیگان", "واحد"),
    "usd": ("دلار آمریکا", "دلار"),
    "eur": ("یورو", "یورو"),
    "usdt": ("تتر", "تتر"),
    "cash_toman": ("نقد", "تومان"),
    "car_count": ("خودرو", "عدد"),
}


def _text(value: str | None) -> str:
    """User-typed text safe to open in a spreadsheet: a leading formula character is neutralised."""
    value = value or ""
    if value.startswith(_FORMULA_START):
        return "'" + value
    return value


def _num(value) -> str:
    if value is None:
        return ""
    d = Decimal(value)
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def _greg(value: date | datetime | None) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(TEHRAN).date()
    return value.isoformat()


def _jal(value: date | datetime | None) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(TEHRAN).date()
    return jdatetime.date.fromgregorian(date=value).strftime("%Y/%m/%d")


def _ym(year: int | None, month: int | None) -> str:
    return "" if not year or not month else f"{year}/{month:02d}"


def _csv(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    return (BOM + buf.getvalue()).encode("utf-8")


def _category_names(db: Session, ids: set[int]) -> dict[int, tuple[str, str]]:
    """category id -> (parent name, own name), only for categories the user's own rows point at."""
    if not ids:
        return {}
    rows = db.query(SpendCategory).filter(SpendCategory.id.in_(ids)).all()
    parent_ids = {r.parent_id for r in rows if r.parent_id}
    parents = {p.id: p.name for p in db.query(SpendCategory).filter(SpendCategory.id.in_(parent_ids)).all()} if parent_ids else {}
    return {r.id: (parents.get(r.parent_id, "") if r.parent_id else "", r.name) for r in rows}


def build_files(db: Session, user: User, *, include_salary: bool = False) -> dict[str, bytes]:
    uid = user.id
    files: dict[str, bytes] = {}

    files["account.csv"] = _csv(
        ["نام", "نام کاربری", "موبایل", "تاریخ ساخت حساب (میلادی)"],
        [[_text(user.full_name), _text(user.username), _text(user.mobile), _greg(user.created_at)]],
    )

    holding_rows = []
    for h in sorted(user.holdings.values(), key=lambda r: r.asset_key):
        if Decimal(h.quantity or 0) == 0:
            continue
        label, unit = HOLDING_LABELS.get(h.asset_key, (h.asset_key, ""))
        # «قیمت خرید» is optional cost basis (toman); empty when the user never set it.
        buy = "" if h.asset_key in ("cash_toman", "car_count") else _num(h.buy_total_toman)
        holding_rows.append([label, _num(h.quantity), unit, buy])
    if Decimal(user.car_toman or 0) > 0:
        label = "ارزش خودرو (دستی)" if (user.car_source or "none") == "manual" else "ارزش خودرو"
        car_buy = _num(user.car_buy_total_toman) if (user.car_source or "none") == "manual" else ""
        holding_rows.append([label, _num(user.car_toman), "تومان", car_buy])
    files["holdings.csv"] = _csv(["دارایی", "مقدار", "واحد", "قیمت خرید (تومان)"], holding_rows)

    from app.portfolio import CUSTOM_GROUP_LABEL_FA

    customs = db.query(CustomAsset).filter(CustomAsset.user_id == uid).order_by(CustomAsset.id).all()
    files["custom_assets.csv"] = _csv(
        ["نام", "گروه", "ارزش (تومان)", "قیمت خرید (تومان)", "آخرین به‌روزرسانی (میلادی)", "تاریخ ثبت (میلادی)"],
        [[_text(c.name), CUSTOM_GROUP_LABEL_FA.get(c.group_key, c.group_key), _num(c.value_toman),
          _num(c.buy_total_toman), _greg(c.updated_at), _greg(c.created_at)] for c in customs],
    )

    debts = db.query(Debt).filter(Debt.user_id == uid, Debt.deleted_at.is_(None)).order_by(Debt.id).all()
    files["debts.csv"] = _csv(
        ["وام", "قسط ماهانه (تومان)", "اقساط باقی‌مانده", "سررسید بعدی (شمسی)", "یادآوری (روز قبل)",
         "آخرین پرداخت (میلادی)", "تاریخ ثبت (میلادی)"],
        [[_text(d.title), _num(d.monthly_toman), d.months_left,
          f"{d.due_year}/{d.due_month:02d}/{d.due_day:02d}",
          "" if d.reminder_days_before is None else d.reminder_days_before,
          _greg(d.last_paid_on), _greg(d.created_at)] for d in debts],
    )

    titles = {d.id: d.title for d in debts}
    payments = (
        db.query(DebtPayment)
        .filter(DebtPayment.user_id == uid, DebtPayment.debt_id.in_(titles or [0]))
        .order_by(DebtPayment.id)
        .all()
    )
    files["debt_payments.csv"] = _csv(
        ["وام", "تاریخ پرداخت (میلادی)", "تاریخ پرداخت (شمسی)", "مبلغ (تومان)", "ماه قسط (شمسی)", "نوع"],
        [[_text(titles[p.debt_id]), _greg(p.paid_on), _jal(p.paid_on), _num(p.amount_toman),
          _ym(p.period_jy, p.period_jm), p.kind] for p in payments],
    )

    expenses = db.query(MonthlyExpense).filter(MonthlyExpense.user_id == uid).order_by(MonthlyExpense.id).all()
    files["monthly_costs.csv"] = _csv(
        ["عنوان", "مبلغ (تومان)", "روز سررسید", "پرداخت‌شده در ماه (شمسی)"],
        [[_text(e.title), _num(e.amount_toman), e.due_day, _ym(e.paid_jy, e.paid_jm)] for e in expenses],
    )

    spends = (
        db.query(DailySpend)
        .filter(DailySpend.user_id == uid, DailySpend.deleted_at.is_(None))
        .order_by(DailySpend.spent_on, DailySpend.id)
        .all()
    )
    merchants = (
        db.query(SpendMerchantCategory).filter(SpendMerchantCategory.user_id == uid)
        .order_by(SpendMerchantCategory.id).all()
    )
    budgets = (
        db.query(MonthlySpendBudget).filter_by(user_id=uid)
        .order_by(MonthlySpendBudget.jalali_year, MonthlySpendBudget.jalali_month, MonthlySpendBudget.id).all()
    )
    category_ids = {s.category_id for s in spends} | {m.category_id for m in merchants}
    category_ids |= {b.category_id for b in budgets if b.category_id is not None}
    names = _category_names(db, category_ids)
    files["spend_budgets.csv"] = _csv(
        ["ماه (شمسی)", "دسته", "سقف (تومان)"],
        [[_ym(b.jalali_year, b.jalali_month),
          _text(names.get(b.category_id, ("", ""))[1]) if b.category_id is not None else "کل خرج‌های ماه",
          _num(b.amount_toman)] for b in budgets],
    )
    spend_rows = []
    for s in spends:
        from_sms, note = sms_spend_parts(s.note, None)
        parent, own = names.get(s.category_id, ("", ""))
        spend_rows.append([_greg(s.spent_on), _jal(s.spent_on), _num(s.amount_toman), _text(parent), _text(own),
                           _text(note), "بله" if from_sms else "خیر"])
    files["spends.csv"] = _csv(
        ["تاریخ (میلادی)", "تاریخ (شمسی)", "مبلغ (تومان)", "دستهٔ اصلی", "دسته", "توضیح", "از پیامک"], spend_rows,
    )

    used = sorted(set(names.values()))
    files["categories.csv"] = _csv(["دستهٔ اصلی", "دسته"], [[_text(p), _text(n)] for p, n in used])

    files["merchant_memory.csv"] = _csv(
        ["فروشگاه", "دستهٔ اصلی", "دسته", "تاریخ ثبت (میلادی)"],
        [[_text(m.merchant_label), _text(names.get(m.category_id, ("", ""))[0]),
          _text(names.get(m.category_id, ("", ""))[1]), _greg(m.created_at)] for m in merchants],
    )

    if include_salary:
        files["salary.csv"] = _csv(["حقوق ماهانه (تومان)"], [[_num(user.salary_toman)]])
    return files


def build_zip(db: Session, user: User, *, include_salary: bool = False) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in build_files(db, user, include_salary=include_salary).items():
            zf.writestr(name, data)
    return out.getvalue()


def export_filename(now: datetime | None = None) -> str:
    local = (now or datetime.now(timezone.utc)).astimezone(TEHRAN)
    return f"daraiito-data-{local:%Y%m%d}.zip"
