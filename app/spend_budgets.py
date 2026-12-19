"""Monthly limits for daily expenses, shared by the PWA and Android."""

from decimal import Decimal

from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.daily_spend import jalali_month_bounds
from app.formatting import format_number, format_toman
from app.models import MonthlySpendBudget, SpendCategory
from app.number_input import parse_int_required

MAX_LIMIT = 999_999_999_999_999
TOTAL_SCOPE = "total"


def budget_view(
    db: Session,
    user_id: int,
    year: int,
    month: int,
    parents: list[SpendCategory],
    parents_with_active_children: set[int],
    total_spent: Decimal,
    category_spent: dict[int, Decimal],
) -> dict:
    by_category = {
        row.category_id: row.amount_toman
        for row in db.query(MonthlySpendBudget).filter_by(user_id=user_id, jalali_year=year, jalali_month=month)
    }
    options = [{"scope": TOTAL_SCOPE, "label": "کل خرج‌های ماه", "archived": False}]
    options.extend(
        {"scope": str(parent.id), "label": parent.name,
         "archived": parent.archived or parent.id not in parents_with_active_children}
        for parent in parents
        if parent.id in by_category or (not parent.archived and parent.id in parents_with_active_children)
    )
    rows = []
    for option in options:
        scope = option["scope"]
        category_id = None if scope == TOTAL_SCOPE else int(scope)
        limit = by_category.get(category_id)
        if limit is None:
            continue
        spent = total_spent if category_id is None else category_spent.get(category_id, Decimal(0))
        left = Decimal(limit) - spent
        rows.append({
            **option,
            "limit_label": format_toman(limit),
            "spent_label": format_number(spent, 2),
            "balance_label": format_number(abs(left), 2),
            "over": left < 0,
        })
    return {"options": options, "rows": rows}


def budget_month(raw_year: str, raw_month: str) -> tuple[int, int]:
    try:
        year = parse_int_required(raw_year)
        month = parse_int_required(raw_month)
        jalali_month_bounds(year, month)
    except (ValueError, OverflowError):
        raise ValueError("ماه بودجه نامعتبر است.") from None
    return year, month


def write_budget(
    db: Session,
    user_id: int,
    year: int,
    month: int,
    scope: str,
    raw_limit: str,
    action: str,
) -> None:
    if action not in ("save", "remove"):
        raise ValueError("عملیات بودجه نامعتبر است.")
    category_id = None
    if scope != TOTAL_SCOPE:
        try:
            category_id = parse_int_required(scope)
        except ValueError:
            raise ValueError("دستهٔ بودجه نامعتبر است.") from None
        parent = db.get(SpendCategory, category_id) if 0 < category_id < 2**63 else None
        if parent is None or parent.parent_id is not None:
            raise ValueError("دستهٔ بودجه نامعتبر است.")
        if action == "save" and (parent.archived or not db.query(SpendCategory.id)
                                 .filter_by(parent_id=parent.id, archived=False).first()):
            raise ValueError("دستهٔ بودجه فعال نیست.")
    keys = dict(user_id=user_id, jalali_year=year, jalali_month=month, category_id=category_id)
    if action == "remove":
        db.query(MonthlySpendBudget).filter_by(**keys).delete(synchronize_session=False)
    else:
        try:
            limit = parse_int_required(raw_limit)
        except ValueError:
            limit = 0
        if not 0 < limit <= MAX_LIMIT:
            raise ValueError("سقف بودجه را به تومان و با عدد صحیح بین ۱ تا ۱۵ رقم وارد کنید.")
        index = [MonthlySpendBudget.user_id, MonthlySpendBudget.jalali_year, MonthlySpendBudget.jalali_month]
        where = MonthlySpendBudget.category_id.is_(None)
        if category_id is not None:
            index.append(MonthlySpendBudget.category_id)
            where = MonthlySpendBudget.category_id.is_not(None)
        db.execute(insert(MonthlySpendBudget).values(**keys, amount_toman=limit).on_conflict_do_update(
            index_elements=index, index_where=where, set_={"amount_toman": limit},
        ))
    db.commit()
