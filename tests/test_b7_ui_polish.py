"""B7 items 1–3: RTL arrows, row ⋯ menu clearance, loan reminder chip."""
import re
from types import SimpleNamespace
from pathlib import Path

from app.debts import REMINDER_OPTIONS, reminder_chip_text, reminder_master_on
from tests.test_debts_display_fixes import _rows
from tests.test_debts_v2 import P, _seed, clock  # noqa: F401
from tests.test_holdings import _register, no_network  # noqa: F401

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
CSS = (STATIC / "style.css").read_text()
CHEV_LEFT = "M14.5 6 8.5 12l6 6"
CHEV_RIGHT = "M9 6l6 6-6 6"
CHEV_LEFT_MONTH = "M15 6l-6 6 6 6"
CHIP = {
    None: "یادآوری: ۱ روز قبل",
    -1: "یادآوری خاموش",
    0: "یادآوری: همان روز",
    1: "یادآوری: ۱ روز قبل",
    2: "یادآوری: ۲ روز قبل",
    3: "یادآوری: ۳ روز قبل",
    7: "یادآوری: ۱ هفته قبل",
}


def _debt(days=None):
    return SimpleNamespace(reminder_days_before=days)


def test_reminder_chip_text_every_option_and_null():
    for days, label in CHIP.items():
        text, off = reminder_chip_text(_debt(days))
        assert text == label
        assert off == (label == "یادآوری خاموش")
    assert dict(REMINDER_OPTIONS) == {
        "-1": "خاموش", "0": "همان روز", "1": "۱ روز قبل", "2": "۲ روز قبل",
        "3": "۳ روز قبل", "7": "۱ هفته قبل",
    }


def test_reminder_chip_master_off_overrides_setting():
    text, off = reminder_chip_text(_debt(7), master_on=False)
    assert text == "یادآوری خاموش" and off is True
    assert reminder_master_on(SimpleNamespace()) is True
    assert reminder_master_on(SimpleNamespace(loan_reminders_enabled=None)) is True
    assert reminder_master_on(SimpleNamespace(loan_reminders_enabled=True)) is True
    assert reminder_master_on(SimpleNamespace(loan_reminders_enabled=False)) is False


def _set_reminders(pairs):
    from app.db import SessionLocal
    from app.models import Debt

    db = SessionLocal()
    for debt_id, days in pairs:
        db.get(Debt, debt_id).reminder_days_before = days
    db.commit()
    db.close()


def test_loan_cards_render_chip_copy_and_are_not_tappable(client, no_network, clock):
    _register(client)
    ids = _seed([
        ("وام صفر", 100000, 6, 1405, 8, 10),
        ("وام یک", 100000, 6, 1405, 8, 11),
        ("وام دو", 100000, 6, 1405, 8, 12),
        ("وام سه", 100000, 6, 1405, 8, 13),
        ("وام هفته", 100000, 6, 1405, 8, 14),
        ("وام خاموش", 100000, 6, 1405, 8, 15),
        ("وام پیش‌فرض", 100000, 6, 1405, 8, 16),
        ("وام تمام", 900000, 0, 1405, 5, 1),
    ])
    _set_reminders([
        (ids[0], 0), (ids[1], 1), (ids[2], 2), (ids[3], 3),
        (ids[4], 7), (ids[5], -1), (ids[6], None), (ids[7], 1),
    ])
    html = client.get(P).text
    expect = {
        "وام صفر": "یادآوری: همان روز",
        "وام یک": "یادآوری: ۱ روز قبل",
        "وام دو": "یادآوری: ۲ روز قبل",
        "وام سه": "یادآوری: ۳ روز قبل",
        "وام هفته": "یادآوری: ۱ هفته قبل",
        "وام خاموش": "یادآوری خاموش",
        "وام پیش‌فرض": "یادآوری: ۱ روز قبل",
        "وام تمام": "یادآوری: ۱ روز قبل",
    }
    rows = {re.search(r"<div class=\"t\"><b>([^<]+)</b>", r).group(1): r for r in _rows(html)}
    assert set(rows) == set(expect)
    for title, label in expect.items():
        row = rows[title]
        chips = re.findall(r'<span class="dv-remind(?: is-off)?">.*?</span>', row, re.S)
        assert len(chips) == 1 and label in chips[0]
        assert ("is-off" in chips[0]) == (label == "یادآوری خاموش")
        assert 'href=' not in chips[0] and "<button" not in chips[0]
        if label == "یادآوری خاموش":
            assert "M3 3l18 18" in chips[0]
        else:
            assert "M6 8a6 6 0 1 1 12 0" in chips[0]
        if title != "وام تمام":
            assert "قسط بعدی:" in row and label in row.split("قسط بعدی:", 1)[1]
    assert re.search(r"class=\"dv-remind[^\"]*\"[^>]*href", html) is None


def test_soft_deleted_loan_is_not_listed(client, no_network, clock):
    _register(client)
    live, gone = _seed([("زنده", 100000, 4, 1405, 8, 10), ("حذف‌شده", 200000, 4, 1405, 8, 11)])
    from app.db import SessionLocal
    from app.models import Debt, utcnow

    db = SessionLocal()
    db.get(Debt, gone).deleted_at = utcnow()
    db.commit()
    db.close()
    html = client.get(P).text
    titles = [re.search(r"<div class=\"t\"><b>([^<]+)</b>", r).group(1) for r in _rows(html)]
    assert titles == ["زنده"]
    assert "حذف‌شده" not in html and f'data-dv-row="{gone}"' not in html


def test_row_menu_is_separate_from_amount():
    assert ".dv-row{" in CSS and "grid-template-columns:minmax(0,1fr) auto 44px" in CSS
    assert "grid-template-areas:\"t dots\" \"a dots\" \"meta meta\"" in CSS
    assert ".dv-dots{width:44px;height:44px;min-width:44px;min-height:44px" in CSS
    assert ".dv-row .a{" in CSS and "min-width:min-content" in CSS
    assert "text-overflow:ellipsis" not in CSS[CSS.find(".dv-row .a{") : CSS.find(".dv-row .a{") + 400]
    assert "@media (max-width:599px){" in CSS
    assert "grid-template-areas:\"ic t dots\" \"ic a dots\"" in CSS
    assert ".sp-dots{width:44px;height:44px;min-width:44px;min-height:44px" in CSS
    assert ".dv-menu{top:100%}" in CSS and ".sp-menu{top:100%}" in CSS
    assert "display:flex;flex-wrap:wrap" in CSS[CSS.find(".dv-row .a{grid-area:a"):CSS.find(".dv-row .a{grid-area:a")+200]
    assert ".dv-row .a small{display:inline;white-space:nowrap}" in CSS
    assert ".dv-row .a small{white-space:nowrap}" in CSS


def test_loan_and_spend_rows_keep_separate_menu_markup(client, no_network, clock):
    _register(client)
    _seed([("قسط منو", 1_234_567_890_123, 8, 1405, 8, 10)], expenses=[("اجاره", 1_234_567_890_123, 1)])
    html = client.get(P).text
    row = next(r for r in _rows(html) if "قسط منو" in r)
    assert 'class="a"' in row and 'class="dv-dots"' in row and 'class="dv-menu"' in row
    assert row.index('class="a"') < row.index('class="dv-dots"') < row.index('class="dv-menu"')
    assert "۱٬۲۳۴٬۵۶۷٬۸۹۰٬۱۲۳" in row or "1234567890123" in row or "debt-monthly-" in row
    exp = re.search(r'data-dv-row="x\d+".*?</li>', html, re.S).group(0)
    assert 'class="a"' in exp and 'class="dv-dots"' in exp and "تومان" in exp


def test_rtl_arrow_markup_points_correct_way(client, no_network, clock):
    _register(client)
    settings = client.get("/profile?tab=settings").text
    daily = client.get("/dashboard?tab=daily").text
    assert 'class="rtl-arrow rtl-arrow-open"' in settings
    assert CHEV_LEFT in settings
    assert "border-inline-start:2px solid currentColor" not in CSS
    assert ".v2-adv[open] summary .main-nav-icon{transform:rotate(-90deg)}" in CSS
    assert "transform: rotate(-135deg)" in CSS
    prev = re.search(r'<a[^>]*aria-label="ماه قبل"[^>]*>.*?</a>', daily, re.S)
    nxt = re.search(r'<a[^>]*aria-label="ماه بعد"[^>]*>.*?</a>', daily, re.S)
    assert prev and 'rtl-arrow-back' in prev.group(0) and CHEV_RIGHT in prev.group(0)
    assert nxt and 'rtl-arrow-fwd' in nxt.group(0) and CHEV_LEFT_MONTH in nxt.group(0)
    icons = (STATIC.parent / "templates" / "partials" / "nav_icons.html").read_text()
    assert f'd="M14.5 6 8.5 12l6 6"' in icons or f'd="{CHEV_LEFT}"' in icons


def test_chip_css_wraps_and_is_not_a_control():
    block = CSS[CSS.find(".dv-remind{") : CSS.find(".dv-remind .dv-bell{") + 80]
    assert "pointer-events:none" in block and "overflow-wrap:anywhere" in block
    assert "font-size:12.5px" in block and "text-overflow" not in block
    assert "flex-basis:100%" in CSS
    assert "border:1px solid #7a8494" in block
    assert "[data-theme=light] .dv-remind{color:#4f5868;border-color:#6b7380}" in CSS
