"""Read-only comparison of selected Jalali expense months."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func

from app.daily_spend import JALALI_MONTHS, jalali_month_bounds, shift_jalali_month
from app.formatting import format_number, persian_digits
from app.models import DailySpend


def monthly_review(db, user_id, year, month, today, spends, parents, children, budget):
    if (year, month) > (today.year, today.month):
        return None

    start, end = jalali_month_bounds(year, month)
    prev_year, prev_month = shift_jalali_month(year, month, -1)
    if prev_year < 1:
        return None
    prev_start, prev_end = jalali_month_bounds(prev_year, prev_month)
    elapsed = (year, month) == (today.year, today.month)
    days = None
    if elapsed:
        days = min(today.day, (end - start).days, (prev_end - prev_start).days)
        end = start + timedelta(days=days)
        prev_end = prev_start + timedelta(days=days)

    parent_ids = {row.id: row.id for row in parents}
    parent_ids.update({row.id: row.parent_id for row in children})
    current = defaultdict(Decimal)
    previous = defaultdict(Decimal)
    month_by_category = defaultdict(Decimal)
    for spend in spends:
        key = parent_ids.get(spend.category_id)
        month_by_category[key] += spend.amount_toman
        if spend.spent_on < end:
            current[key] += spend.amount_toman
    grouped = (
        db.query(DailySpend.category_id, func.sum(DailySpend.amount_toman))
        .filter(DailySpend.user_id == user_id, DailySpend.deleted_at.is_(None),
                DailySpend.spent_on >= prev_start, DailySpend.spent_on < prev_end)
        .group_by(DailySpend.category_id)
    )
    for category_id, amount in grouped:
        previous[parent_ids.get(category_id)] += amount

    def labels(present, past):
        return {
            "current": format_number(present, 2),
            "previous": format_number(past, 2),
            "delta": format_number(present - past, 2),
        }

    limits = {int(row["scope"]): row["over"] for row in budget["rows"] if row["scope"] != "total"}
    ranked = sorted(
        (p for p in parents if p.id in current or p.id in previous or p.id in month_by_category or p.id in limits),
        key=lambda p: (-abs(current[p.id] - previous[p.id]), p.id),
    )
    return {
        "previous_title": f"{JALALI_MONTHS[prev_month - 1]} {persian_digits(str(prev_year))}",
        "days": persian_digits(str(days)) if days is not None else None,
        "total": labels(sum(current.values(), Decimal(0)), sum(previous.values(), Decimal(0))),
        "within": persian_digits(str(sum(not over for over in limits.values()))),
        "over": persian_digits(str(sum(limits.values()))),
        "unbudgeted": format_number(sum((v for k, v in month_by_category.items() if k not in limits), Decimal(0)), 2),
        "categories": [
            {
                "id": p.id, "label": p.name, "has_spends": p.id in month_by_category,
                "budget_status": ("بیش از بودجه" if limits[p.id] else "در بودجه") if p.id in limits else "بدون سقف",
                **labels(current[p.id], previous[p.id]),
            }
            for p in ranked
        ],
    }
