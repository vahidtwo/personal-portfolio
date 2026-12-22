from datetime import datetime
from decimal import Decimal

import jdatetime

from tests.test_debts_v2 import clock  # noqa: F401
from tests.test_holdings import _csrf, _register


def test_current_review_compares_equal_days_and_filters_only_the_list(client, clock):
    from app.db import SessionLocal
    from app.formatting import TEHRAN
    from app.models import DailySpend, MonthlySpendBudget, User

    # Farvardin has 31 days. The previous Esfand is shorter, so compare only its number of days.
    last = jdatetime.date(1405, 1, 31).togregorian()
    clock["now"] = datetime(last.year, last.month, last.day, 12, tzinfo=TEHRAN)
    _register(client)
    first, second = client.get("/api/categories").json()["categories"][:2]
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="alice").one()
        for year, month, day, category, amount, deleted in (
            (1405, 1, 1, first["children"][0]["id"], 1300, False),
            (1405, 1, 2, second["id"], 300, False),
            (1405, 1, 31, first["id"], 900, False),
            (1405, 1, 1, second["id"], 5000, True),
            (1404, 12, 1, first["id"], 500, False),
        ):
            db.add(DailySpend(user_id=user.id, category_id=category, amount_toman=Decimal(amount),
                              spent_on=jdatetime.date(year, month, day).togregorian(), note="",
                              deleted_at=user.created_at if deleted else None))
        db.add(MonthlySpendBudget(user_id=user.id, jalali_year=1405, jalali_month=1,
                                  category_id=first["id"], amount_toman=2000))
        db.commit()

    base = "/api/spends?month=1405-01"
    data = client.get(base).json()
    review = data["review"]
    assert review["days"] in ("۲۹", "۳۰") and review["previous_title"] == "اسفند ۱۴۰۴"
    assert review["total"] == {"current": "۱٬۶۰۰", "previous": "۵۰۰", "delta": "۱٬۱۰۰"}
    assert review["categories"][0]["id"] == first["id"]
    assert review["categories"][0]["budget_status"] == "بیش از بودجه"
    assert review["over"] == "۱" and review["unbudgeted"] == "۳۰۰"

    filtered = client.get(base + f"&category={first['id']}").json()
    assert filtered["total_count"] == 2 and filtered["category_label"] == first["name"]
    assert filtered["review"] == review and filtered["budget"] == data["budget"]
    assert client.get("/api/spends?month=1404-12").json()["review"]["days"] is None
    assert client.get("/api/spends?month=1405-02").json()["review"] is None

    html = client.get(f"/dashboard?tab=daily&jy=1405&jm=1&category={first['id']}").text
    assert 'id="sp-review-title"' in html and "همهٔ دسته‌ها" in html
    assert 'data-amt="review-total-current"' in html

    row_id = next(row["id"] for group in filtered["groups"] for row in group["rows"] if row["jalali"][2] == 1)
    csrf = {"X-CSRF-Token": _csrf(client)}
    assert client.post(f"/api/spends/{row_id}", headers=csrf, json={
        "year":1405, "month":1, "day":1, "category_id":first["children"][0]["id"], "amount_toman":"1000",
    }).status_code == 200
    assert client.get(base).json()["review"]["total"]["current"] == "۱٬۳۰۰"
    assert client.post(f"/api/spends/{row_id}/delete", headers=csrf, json={}).status_code == 200
    assert client.get(base).json()["review"]["total"]["current"] == "۳۰۰"
