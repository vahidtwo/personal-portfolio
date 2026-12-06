"""Loan payment history on /profile?tab=debts: accordion, rows, undo confirm, pay toast, settled group."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from tests.test_debt_payments import _set_tehran_date
from tests.test_debts_v2 import P, _csrf, _seed, clock  # noqa: F401
from tests.test_holdings import _register, no_network  # noqa: F401

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
JS = (STATIC / "debts-page.js").read_text()
CSS = (STATIC / "style.css").read_text()
TEMPLATE = (Path(__file__).resolve().parents[1] / "app" / "templates" / "partials" / "debts_v2.html").read_text()
AJAX = {"Accept": "application/json"}
SAME_ORIGIN = {"Accept": "application/json", "Sec-Fetch-Site": "same-origin"}


def _pay(client, debt_id, expect):
    csrf = _csrf(client, P)
    r = client.post(f"/profile/debts/{debt_id}/paid", data={"expect": str(expect), "csrf": csrf}, headers=AJAX)
    assert r.status_code == 200, r.text
    return r.json()["payment_id"]


def _page(client):
    r = client.get(P)
    assert r.status_code == 200
    return r.text


def _block(html: str, debt_id: int) -> str:
    start = html.index(f'data-dv-row="{debt_id}"')
    end = html.index("</li>", html.index("data-dv-menu", start))
    return html[start:end]


def _add_payments(debt_id: int, count: int, *, jy=1405, jm=6, user="alice"):
    from app.db import SessionLocal
    from app.models import Debt, DebtPayment, User

    with SessionLocal() as db:
        owner = db.query(User).filter_by(username=user).one()
        debt = db.get(Debt, debt_id)
        for i in range(count):
            db.add(DebtPayment(
                debt_id=debt.id, user_id=owner.id, paid_on=date(2026, 5, 1 + i), amount_toman=Decimal(debt.monthly_toman),
                kind="full", period_jy=jy, period_jm=(jm + i - 1) % 12 + 1, before_months_left=count + 1 - i,
                before_due_year=jy, before_due_month=jm, before_due_day=10, before_last_paid_on=None,
            ))
        db.commit()


def test_collapsed_header_empty_copy_and_pre_release_note(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام مسکن", 12_500_000, 5, 1405, 8, 10)])
    from app.db import SessionLocal
    from app.models import Debt

    with SessionLocal() as db:
        db.get(Debt, debt_id).created_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
        db.commit()
    html = _block(_page(client), debt_id)
    assert "سابقهٔ پرداخت (۰)" in html
    assert 'aria-expanded="false"' in html and f'aria-controls="dv-hist-{debt_id}"' in html
    assert re.search(rf'<div id="dv-hist-{debt_id}" hidden', html)
    assert "هنوز پرداختی ثبت نشده." in html
    assert "پرداخت‌های قبل از ۴ آذر ۱۴۰۵ ثبت نشده‌اند." in html
    assert "<ol" not in html


def test_new_loan_has_no_pre_release_note(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام تازه", 1_000_000, 5, 1405, 8, 10)])
    from app.db import SessionLocal
    from app.models import Debt

    with SessionLocal() as db:
        db.get(Debt, debt_id).created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        db.commit()
    html = _block(_page(client), debt_id)
    assert "ثبت نشده‌اند" not in html
    assert "هنوز پرداختی ثبت نشده." in html


def test_paid_rows_newest_first_with_month_date_and_amount_never_in_html(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام مسکن", 12_500_000, 5, 1405, 6, 20)])
    first = _pay(client, debt_id, 5)
    second = _pay(client, debt_id, 4)
    html = _page(client)
    block = _block(html, debt_id)
    assert "سابقهٔ پرداخت (۲)" in block
    assert block.index("قسط مهر") < block.index("قسط شهریور")
    assert block.count("۲۸ مهر ۱۴۰۵") == 2
    assert 'aria-label="سابقهٔ پرداخت وام مسکن، جدیدترین اول"' in block
    assert "۱۲٬۵۰۰٬۰۰۰" not in html
    assert f'data-amt="debt-pay-{first}"' in block and f'data-amt="debt-pay-{second}"' in block
    assert block.count('data-mask="portfolio"') >= 3  # monthly amount + each history amount
    values = _client_amounts(client)
    assert values[f"debt-pay-{first}"] == "۱۲٬۵۰۰٬۰۰۰"
    assert values[f"debt-pay-{second}"] == "۱۲٬۵۰۰٬۰۰۰"


def _client_amounts(client):
    r = client.get("/api/amounts", params={"path": P}, headers=SAME_ORIGIN)
    assert r.status_code == 200
    return r.json()["v"]


def test_only_newest_row_offers_undo_with_confirm_payload(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام مسکن", 12_500_000, 5, 1405, 6, 20)])
    _pay(client, debt_id, 5)
    newest = _pay(client, debt_id, 4)
    block = _block(_page(client), debt_id)
    assert block.count("data-dv-undo-pay") == 1
    undo = re.search(r"<button[^>]*data-dv-undo-pay[^>]*>", block).group(0)
    assert f'data-action="/profile/debts/{debt_id}/unpaid"' in undo
    assert f'data-payment="{newest}"' in undo
    assert "قسط مهر از سابقه برداشته می‌شود و به مانده برمی‌گردد." in undo
    assert block.index("data-dv-undo-pay") < block.index("قسط شهریور")
    sheet = _page(client)
    assert 'data-dv-sheet="undo"' in sheet
    assert "بازگرداندن این پرداخت؟" in sheet
    assert 'name="payment_id"' in sheet and "انصراف" in sheet


def test_no_undo_when_payment_is_from_an_earlier_month(client, no_network, monkeypatch):
    _set_tehran_date(monkeypatch, 1405, 7, 28)
    _register(client)
    (debt_id,) = _seed([("وام مسکن", 1_000_000, 5, 1405, 6, 20)])
    _pay(client, debt_id, 5)
    assert "data-dv-undo-pay" in _block(_page(client), debt_id)
    _set_tehran_date(monkeypatch, 1405, 8, 3)
    block = _block(_page(client), debt_id)
    assert "قسط شهریور" in block and "data-dv-undo-pay" not in block


def test_no_undo_when_loan_was_edited_after_payment(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام مسکن", 1_000_000, 5, 1405, 6, 20)])
    _pay(client, debt_id, 5)
    from app.db import SessionLocal
    from app.models import Debt

    with SessionLocal() as db:
        db.get(Debt, debt_id).months_left = 9
        db.commit()
    assert "data-dv-undo-pay" not in _block(_page(client), debt_id)


def test_show_all_button_only_past_six_rows(client, no_network, clock):
    _register(client)
    many, few = _seed([("وام خودرو", 4_800_000, 9, 1405, 8, 10), ("اسنپ‌پی", 890_000, 4, 1405, 8, 12)])
    _add_payments(many, 9)
    _add_payments(few, 6)
    html = _page(client)
    big, small = _block(html, many), _block(html, few)
    assert "سابقهٔ پرداخت (۹)" in big
    assert big.count("data-dv-hist-extra") == 3
    assert big.count("<li") == 9 and "نمایش همه" in big
    assert "data-dv-hist-all" in big
    assert "سابقهٔ پرداخت (۶)" in small
    assert "data-dv-hist-extra" not in small and "نمایش همه" not in small


def test_pay_shows_undo_toast_once_with_payment_id_and_highlights_new_row(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام مسکن", 12_500_000, 5, 1405, 6, 20)])
    csrf = _csrf(client, P)
    r = client.post(f"/profile/debts/{debt_id}/paid", data={"expect": "5", "csrf": csrf}, follow_redirects=False)
    assert r.status_code == 303
    html = _page(client)
    assert 'class="p6-toast"' in html and "data-dv-banner" in html
    assert "«قسط شهریور» از «وام مسکن» کم شد. قسط بعدی به ماه بعد رفت." in html
    assert 'data-dv-banner-undo>بازگرداندن</button>' in html
    assert 'برگردان</button>' not in html.replace("بازگرداندن", "")
    assert f'action="/profile/debts/{debt_id}/unpaid"' in html
    assert re.search(r'<li class="p6-new"[^>]*><b>قسط شهریور</b>', html)
    assert "data-dv-banner" not in _page(client)  # shown once


def test_toast_undo_removes_the_row_and_restores_the_loan(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام مسکن", 12_500_000, 5, 1405, 6, 20)])
    payment_id = _pay(client, debt_id, 5)
    csrf = _csrf(client, P)
    r = client.post(f"/profile/debts/{debt_id}/unpaid", data={"payment_id": str(payment_id), "csrf": csrf}, headers=AJAX)
    assert r.status_code == 200
    block = _block(_page(client), debt_id)
    assert "سابقهٔ پرداخت (۰)" in block and "<ol" not in block
    assert "۵ قسط مانده" in block


def test_stale_undo_conflict_is_reported_not_applied(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام مسکن", 12_500_000, 5, 1405, 6, 20)])
    older = _pay(client, debt_id, 5)
    _pay(client, debt_id, 4)
    csrf = _csrf(client, P)
    r = client.post(f"/profile/debts/{debt_id}/unpaid", data={"payment_id": str(older), "csrf": csrf}, headers=AJAX)
    assert r.status_code == 409
    assert r.json()["error"] == "فقط آخرین پرداخت این ماه قابل برگرداندن است."
    assert "سابقهٔ پرداخت (۲)" in _block(_page(client), debt_id)


def test_settled_loan_sits_under_its_group_and_keeps_history(client, no_network, clock):
    _register(client)
    active, settled = _seed([("وام مسکن", 12_500_000, 5, 1405, 8, 10), ("وام دانشجویی", 1_500_000, 0, 1405, 6, 10)])
    _add_payments(settled, 4)
    html = _page(client)
    assert 'aria-label="تسویه‌شده"' in html and '<h3 class="dv-group-h">تسویه‌شده</h3>' in html
    assert html.index('data-dv-row="%d"' % active) < html.index("تسویه‌شده</h3>") < html.index('data-dv-row="%d"' % settled)
    block = _block(html, settled)
    assert "سابقهٔ پرداخت (۴)" in block and "data-dv-settled" in block


def test_no_settled_heading_without_settled_loans(client, no_network, clock):
    _register(client)
    _seed([("وام مسکن", 12_500_000, 5, 1405, 8, 10)])
    assert "dv-group-h" not in _page(client)


def test_history_is_private_to_the_owner_and_hides_soft_deleted_loans(client, no_network, clock):
    _register(client, "alice")
    (alice_debt,) = _seed([("وام آلیس", 1_000_000, 5, 1405, 8, 10)], username="alice")
    _add_payments(alice_debt, 2)
    client.post("/logout", data={"csrf": _csrf(client, P)})
    _register(client, "bob")
    html = _page(client)
    assert "وام آلیس" not in html and "قسط شهریور" not in html
    csrf = _csrf(client, P)
    r = client.post(f"/profile/debts/{alice_debt}/unpaid", data={"csrf": csrf}, headers=AJAX)
    assert r.status_code == 404
    assert client.get(f"/api/debts/{alice_debt}/payments").status_code == 404


def test_deleted_loan_leaves_the_page_but_keeps_its_rows(client, no_network, clock):
    _register(client)
    (debt_id,) = _seed([("وام حذفی", 1_000_000, 5, 1405, 8, 10)])
    _add_payments(debt_id, 2)
    csrf = _csrf(client, P)
    assert client.post(f"/profile/debts/{debt_id}/delete", data={"csrf": csrf}, headers=AJAX).status_code == 200
    html = _page(client)
    assert "وام حذفی" not in html and "سابقهٔ پرداخت" not in html
    from app.db import SessionLocal
    from app.models import DebtPayment

    with SessionLocal() as db:
        assert db.query(DebtPayment).filter(DebtPayment.debt_id == debt_id).count() == 2


def test_logged_out_page_redirects_and_history_api_is_401(client):
    assert client.get(P, follow_redirects=False).status_code in (302, 303, 307)
    assert client.get("/api/debts/1/payments").status_code == 401


def test_script_and_styles_wire_history_undo_and_toast():
    for needle in ("data-dv-hist-toggle", "data-dv-hist-all", "data-dv-undo-pay", "data-dv-banner", "applyHist", "armBanner",
                   "histState", "body > [data-dv-banner]", "data-dv-undo-form", "status === 409",
                   '/delete$/.test(form.action)', 'data-dv-row="x'):
        assert needle in JS
    assert JS.index("applyHist();\n        armBanner();") > JS.index("function refresh()")
    for selector in (".p6-hist-t", ".p6-hist li", ".p6-undo-row", ".p6-all", ".p6-hist-note", ".p6-hist-empty", ".dv-group-h",
                     ".p6-hist li.p6-new", ".p6-hist [hidden]"):
        assert selector in CSS
    assert ".dv-banner" not in CSS and "class=\"dv-banner\"" not in TEMPLATE
    for token in ("min-height:44px",):
        assert token in CSS[CSS.index(".p6-hist-t"):]


def test_static_asset_version_bumped_for_history_assets():
    from app.config import STATIC_ASSET_VERSION

    assert STATIC_ASSET_VERSION >= "20261206e"
