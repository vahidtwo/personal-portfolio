"""Phase 6 item 12: export my data (zip of CSVs) and close account (7-day grace, purge, restore)."""

from __future__ import annotations

import asyncio
import csv
import io
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from tests.test_holdings import _csrf, _register, no_network  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
PW = "password123"

ALEMBIC_RUN = """
import sys
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
cfg = Config(); cfg.set_main_option("script_location", "app/migrations")
eng = create_engine("sqlite:///" + sys.argv[1])
with eng.begin() as conn:
    cfg.attributes["connection"] = conn
    getattr(command, sys.argv[2])(cfg, sys.argv[3])
"""


def _alembic(db: Path, action: str, rev: str) -> None:
    subprocess.run(
        [sys.executable, "-c", ALEMBIC_RUN, str(db), action, rev],
        check=True, cwd=str(ROOT), env={"DATA_DIR": str(db.parent), "PATH": "/usr/bin:/bin"},
    )


# ---- helpers -----------------------------------------------------------------------------------

def _user(username):
    from app.db import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        return db.query(User).filter_by(username=username).one().id


def _stamp(username):
    from app.db import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        return db.query(User).filter_by(username=username).one().close_requested_at


def _set_stamp(username, when):
    from app.db import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        db.query(User).filter_by(username=username).one().close_requested_at = when
        db.commit()


def _make_user(username):
    from app.db import SessionLocal
    from app.models import User
    from app.security import hash_password

    with SessionLocal() as db:
        u = User(username=username, password_hash=hash_password(PW))
        db.add(u)
        db.commit()
        return u.id


def _seed(username, tag):
    """Own rows for `username`, every text carrying `tag` so a leak into another user's zip is visible."""
    from app.db import SessionLocal
    from app.models import (DailySpend, Debt, DebtPayment, Holding, MonthlyExpense, PushDeviceToken, SpendCategory,
                            SpendMerchantCategory, User)

    with SessionLocal() as db:
        u = db.query(User).filter_by(username=username).one()
        u.full_name = f"نام-{tag}"
        u.salary_toman = Decimal("12345678")
        u.mcp_token_hash = f"mcphash-{tag}" + "0" * 40
        u.sanjeh_token = f"sanjeh-secret-{tag}"
        child = db.query(SpendCategory).filter(SpendCategory.parent_id.is_not(None)).order_by(SpendCategory.id).first()
        db.add_all([
            Holding(user_id=u.id, asset_key="btc", quantity=Decimal("0.5")),
            Holding(user_id=u.id, asset_key="usd", quantity=Decimal("0")),
            MonthlyExpense(user_id=u.id, title=f"اجاره-{tag}", amount_toman=Decimal("9000000"), due_day=5,
                           paid_jy=1405, paid_jm=8),
            PushDeviceToken(user_id=u.id, token=f"fcm-secret-{tag}", platform="android"),
        ])
        debt = Debt(user_id=u.id, title=f"وام-{tag}", monthly_toman=Decimal("5000000"), months_left=10,
                    due_year=1405, due_month=9, due_day=1)
        gone = Debt(user_id=u.id, title=f"وام-حذف-{tag}", monthly_toman=Decimal("1"), months_left=1,
                    due_year=1405, due_month=9, due_day=1, deleted_at=datetime.now(timezone.utc))
        db.add_all([debt, gone])
        db.flush()
        db.add_all([
            DebtPayment(debt_id=debt.id, user_id=u.id, paid_on=date(2026, 11, 20), amount_toman=Decimal("5000000"),
                        period_jy=1405, period_jm=8, before_months_left=11, before_due_year=1405,
                        before_due_month=8, before_due_day=1),
            DebtPayment(debt_id=gone.id, user_id=u.id, paid_on=date(2026, 11, 20), amount_toman=Decimal("1"),
                        period_jy=1405, period_jm=8, before_months_left=2, before_due_year=1405,
                        before_due_month=8, before_due_day=1),
            DailySpend(user_id=u.id, category_id=child.id, amount_toman=Decimal("250000"), spent_on=date(2026, 11, 25),
                       note=f"نان-{tag}"),
            DailySpend(user_id=u.id, category_id=child.id, amount_toman=Decimal("777"), spent_on=date(2026, 11, 26),
                       note=f"حذف‌شده-{tag}", deleted_at=datetime.now(timezone.utc)),
            DailySpend(user_id=u.id, category_id=child.id, amount_toman=Decimal("10"), spent_on=date(2026, 11, 27),
                       note="=HYPERLINK(\"http://x\")"),
            SpendMerchantCategory(user_id=u.id, merchant_key=f"shop {tag}", merchant_label=f"فروشگاه-{tag}",
                                  category_id=child.id),
        ])
        db.commit()


def _post_export(client, salary=False, **headers):
    t = _csrf(client, "/profile")
    data = {"csrf": t}
    if salary:
        data["include_salary"] = "1"
    return client.post("/profile/export", data=data, headers=headers)


def _zip(res):
    return zipfile.ZipFile(io.BytesIO(res.content))


def _read(zf, name):
    raw = zf.read(name)
    assert raw.startswith(b"\xef\xbb\xbf"), f"{name} has no UTF-8 BOM"
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))


def _login(client, username, password=PW):
    t = _csrf(client, "/auth")
    return client.post("/auth/continue", data={"username": username, "password": password, "csrf": t},
                       follow_redirects=False)


def _close(client, password=PW, confirm="حذف", path="/profile/close", csrf=None):
    t = csrf or _csrf(client, "/profile")
    return client.post(path, data={"csrf": t, "password": password, "confirm": confirm},
                       headers={"Accept": "application/json"}, follow_redirects=False)


@pytest.fixture()
def world(client, no_network):
    _register(client, "alice")
    _make_user("bob")
    _seed("alice", "ALI")
    _seed("bob", "BOB")
    return client


# ---- export ------------------------------------------------------------------------------------

def test_export_headers_and_file_set(world):
    res = _post_export(world)
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    assert res.headers["cache-control"] == "no-store"
    assert re.fullmatch(r'attachment; filename="daraiito-data-\d{8}\.zip"', res.headers["content-disposition"])
    assert res.headers["x-content-type-options"] == "nosniff"
    names = set(_zip(res).namelist())
    assert names == {"account.csv", "holdings.csv", "debts.csv", "debt_payments.csv", "monthly_costs.csv",
                     "spends.csv", "categories.csv", "merchant_memory.csv", "custom_assets.csv", "spend_budgets.csv"}


def test_every_csv_has_bom_and_persian_headers(world):
    zf = _zip(_post_export(world))
    for name in zf.namelist():
        rows = _read(zf, name)
        assert rows[0] and all(re.search(r"[\u0600-\u06ff]", h) for h in rows[0]), (name, rows[0])
    assert _read(zf, "holdings.csv")[0] == ["دارایی", "مقدار", "واحد", "قیمت خرید (تومان)"]
    assert _read(zf, "spends.csv")[0][:3] == ["تاریخ (میلادی)", "تاریخ (شمسی)", "مبلغ (تومان)"]


def test_export_content_for_own_data(world):
    zf = _zip(_post_export(world))
    assert ["بیت‌کوین", "0.5", "واحد", ""] in _read(zf, "holdings.csv")
    assert not any(r[0] == "دلار آمریکا" for r in _read(zf, "holdings.csv")), "zero holdings are skipped"
    debts = _read(zf, "debts.csv")
    assert [r[0] for r in debts[1:]] == ["وام-ALI"]
    pays = _read(zf, "debt_payments.csv")
    assert [r[0] for r in pays[1:]] == ["وام-ALI"]
    assert pays[1][1] == "2026-11-20" and pays[1][3] == "5000000" and pays[1][4] == "1405/08"
    costs = _read(zf, "monthly_costs.csv")
    assert costs[1][:4] == ["اجاره-ALI", "9000000", "5", "1405/08"]
    spends = _read(zf, "spends.csv")
    notes = [r[5] for r in spends[1:]]
    assert "نان-ALI" in notes and not any("حذف‌شده" in n for n in notes) and all(r[2] != "777" for r in spends[1:])
    merchants = _read(zf, "merchant_memory.csv")
    assert merchants[1][0] == "فروشگاه-ALI" and merchants[1][2]
    cats = _read(zf, "categories.csv")
    assert len(cats) >= 2 and cats[1][1]


def test_soft_deleted_loans_and_their_payments_are_left_out(world):
    zf = _zip(_post_export(world))
    text = b"".join(zf.read(n) for n in zf.namelist()).decode("utf-8-sig", "ignore")
    assert "وام-حذف" not in text


def test_salary_only_when_ticked(world):
    off = _zip(_post_export(world))
    assert "salary.csv" not in off.namelist()
    assert b"12345678" not in b"".join(off.read(n) for n in off.namelist())
    on = _zip(_post_export(world, salary=True))
    assert _read(on, "salary.csv") == [["حقوق ماهانه (تومان)"], ["12345678"]]


def test_no_secrets_and_no_other_user_in_zip(world):
    for salary in (False, True):
        zf = _zip(_post_export(world, salary=salary))
        blob = b"".join(zf.read(n) for n in zf.namelist())
        text = blob.decode("utf-8-sig", "ignore")
        from app.db import SessionLocal
        from app.models import User

        with SessionLocal() as db:
            pw_hash = db.query(User).filter_by(username="alice").one().password_hash
        for secret in (pw_hash, "mcphash-ALI", "sanjeh-secret-ALI", "fcm-secret-ALI", "bcrypt", "$2b$"):
            assert secret not in text, secret
        for other in ("BOB", "bob", "mcphash-BOB", "sanjeh-secret-BOB", "fcm-secret-BOB"):
            assert other not in text, other
        assert "ALI" in text


def test_export_ignores_any_user_id_in_the_request(world):
    t = _csrf(world, "/profile")
    bob = _user("bob")
    res = world.post("/profile/export", data={"csrf": t, "user_id": str(bob)}, params={"user_id": str(bob)})
    zf = _zip(res)
    assert b"BOB" not in b"".join(zf.read(n) for n in zf.namelist())


def test_spreadsheet_formulas_are_neutralised(world):
    spends = _read(_zip(_post_export(world)), "spends.csv")
    notes = [r[5] for r in spends[1:]]
    assert "'=HYPERLINK(\"http://x\")" in notes
    assert not any(n.startswith("=") for n in notes)


def test_export_needs_csrf_and_login(world):
    assert world.post("/profile/export", data={"csrf": "nope"}).status_code == 400
    assert world.post("/profile/export", data={}).status_code == 400
    t = _csrf(world, "/profile")
    world.post("/logout", data={"csrf": t})
    res = world.post("/profile/export", data={"csrf": t}, follow_redirects=False)
    assert res.status_code in (303, 400)
    assert res.headers.get("content-type", "") != "application/zip"


def test_export_is_a_post_only_route(world):
    assert world.get("/profile/export").status_code == 405


# ---- close -------------------------------------------------------------------------------------

def test_close_wrong_password_and_wrong_word_change_nothing(world):
    r = _close(world, password="wrong-password")
    assert r.status_code == 422 and r.json() == {"ok": False, "field": "password", "error": "رمز عبور نادرست است."}
    r = _close(world, confirm="delete")
    assert r.status_code == 422 and r.json()["field"] == "confirm"
    r = _close(world, confirm="")
    assert r.status_code == 422
    assert _stamp("alice") is None
    assert world.get("/profile", follow_redirects=False).status_code == 200


def test_close_check_validates_without_changing_anything(world):
    ok = _close(world, path="/profile/close/check")
    assert ok.status_code == 200 and ok.json() == {"ok": True}
    assert _stamp("alice") is None
    bad = _close(world, password="nope", path="/profile/close/check")
    assert bad.status_code == 422 and bad.json()["error"] == "رمز عبور نادرست است."


def test_close_needs_csrf(world):
    res = world.post("/profile/close", data={"csrf": "bad", "password": PW, "confirm": "حذف"},
                     headers={"Accept": "application/json"})
    assert res.status_code == 400
    assert _stamp("alice") is None


def test_close_sets_stamp_and_signs_out(world):
    r = _close(world)
    assert r.status_code == 200 and r.json() == {"ok": True, "redirect": "/account/closed"}
    assert r.headers["cache-control"] == "no-store" and r.headers["clear-site-data"] == '"cache"'
    assert _stamp("alice") is not None and _stamp("bob") is None
    assert world.get("/profile", follow_redirects=False).status_code == 303
    assert world.get("/dashboard", follow_redirects=False).status_code == 303


def test_close_without_json_redirects_to_notice(world):
    t = _csrf(world, "/profile")
    r = world.post("/profile/close", data={"csrf": t, "password": PW, "confirm": "حذف"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/account/closed"
    page = world.get("/account/closed")
    assert page.status_code == 200
    assert "حساب شما حذف شد" in page.text
    assert "حساب شما حذف شد. تا ۷ روز با ورود دوباره می‌توانید برگردانید." in page.text
    assert "ورود دوباره" in page.text


def test_close_password_attempts_are_rate_limited(world):
    for _ in range(10):
        assert _close(world, password="wrong-password").status_code == 422
    r = _close(world, password="wrong-password")
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    # even the right password is refused while locked, and nothing changed
    assert _close(world).status_code == 429
    assert _stamp("alice") is None


def test_admin_account_cannot_be_closed(world, monkeypatch):
    monkeypatch.setattr("app.security.ADMIN_USERNAMES", frozenset({"alice"}))
    r = _close(world)
    assert r.status_code == 403 and r.json()["error"] == "حساب ادمین حذف نمی‌شود."
    assert _stamp("alice") is None


def test_already_closed_account_is_refused(world):
    from app import account_close as ac
    from app.db import SessionLocal
    from app.models import User

    other_device = dict(world.cookies)
    assert _close(world).status_code == 200
    with SessionLocal() as db:
        user = db.query(User).filter_by(username="alice").one()
        with pytest.raises(ac.CloseRefused) as exc:
            ac.request_close(db, user)
        assert exc.value.status == 409
    first = _stamp("alice")
    for k, v in other_device.items():
        world.cookies.set(k, v)
    res = world.post("/profile/close", data={"csrf": "x", "password": PW, "confirm": "حذف"},
                     headers={"Accept": "application/json"}, follow_redirects=False)
    assert res.status_code in (400, 401)
    assert _stamp("alice") == first


def test_close_only_touches_the_closing_user(world):
    from app.db import SessionLocal
    from app.models import DailySpend, Debt, User

    before = {}
    with SessionLocal() as db:
        for name in ("alice", "bob"):
            uid = db.query(User).filter_by(username=name).one().id
            before[name] = (db.query(DailySpend).filter_by(user_id=uid).count(), db.query(Debt).filter_by(user_id=uid).count())
    assert _close(world).status_code == 200
    with SessionLocal() as db:
        for name in ("alice", "bob"):
            uid = db.query(User).filter_by(username=name).one().id
            assert (db.query(DailySpend).filter_by(user_id=uid).count(), db.query(Debt).filter_by(user_id=uid).count()) == before[name]


# ---- grace: blocked reads, sign-in offers restore ------------------------------------------------

def test_closed_account_is_blocked_everywhere(world):
    cookies = dict(world.cookies)
    assert _close(world).status_code == 200
    for k, v in cookies.items():  # another device still holding the old session cookie
        world.cookies.set(k, v)
    for path in ("/dashboard", "/profile", "/assets", "/api/home"):
        res = world.get(path, follow_redirects=False)
        assert res.status_code in (303, 401), (path, res.status_code)
    for k, v in cookies.items():
        world.cookies.set(k, v)
    res = world.post("/profile/export", data={"csrf": "x"}, follow_redirects=False)
    assert res.status_code in (303, 400, 401) and res.headers.get("content-type") != "application/zip"


def test_closed_account_mcp_token_is_rejected(world):
    from app.db import SessionLocal
    from app.mcp_http import hash_mcp_token
    from app.models import User

    with SessionLocal() as db:
        db.query(User).filter_by(username="alice").one().mcp_token_hash = hash_mcp_token("tok-alice")
        db.commit()
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    hdr = {"Authorization": "Bearer tok-alice"}
    assert world.post("/mcp", json=body, headers=hdr).status_code == 200
    _set_stamp("alice", datetime.now(timezone.utc))
    assert world.post("/mcp", json=body, headers=hdr).status_code == 401


def test_signin_during_grace_offers_restore_not_the_app(world):
    assert _close(world).status_code == 200
    res = _login(world, "alice")
    assert res.status_code == 303 and res.headers["location"] == "/auth/restore"
    page = world.get("/auth/restore")
    assert page.status_code == 200
    assert "حساب در صف حذف است" in page.text
    assert "بازگرداندن حساب" in page.text and ">خروج<" in page.text
    assert "۷ روز تا حذف همیشگی باقی مانده" in page.text
    assert "alice" in page.text
    assert world.get("/dashboard", follow_redirects=False).status_code == 303


def test_restore_days_left_counts_down(world):
    _set_stamp("alice", datetime.now(timezone.utc) - timedelta(days=2, hours=1))
    _login(world, "alice")
    assert "۵ روز تا حذف همیشگی" in world.get("/auth/restore").text


def test_wrong_password_never_reaches_restore(world):
    assert _close(world).status_code == 200
    res = _login(world, "alice", "wrong-password")
    assert res.status_code == 200 and "/auth/restore" not in (res.headers.get("location") or "")
    t = _csrf(world, "/auth")
    res = world.post("/auth/restore-account", data={"csrf": t}, follow_redirects=False)
    assert res.status_code == 303 and res.headers["location"] == "/auth"
    assert _stamp("alice") is not None


def test_restore_clears_stamp_and_keeps_data(world):
    from app.db import SessionLocal
    from app.models import DailySpend, Debt, User

    with SessionLocal() as db:
        uid = db.query(User).filter_by(username="alice").one().id
        counts = (db.query(DailySpend).filter_by(user_id=uid).count(), db.query(Debt).filter_by(user_id=uid).count())
    assert _close(world).status_code == 200
    _login(world, "alice")
    t = _csrf(world, "/auth/restore")
    res = world.post("/auth/restore-account", data={"csrf": t}, follow_redirects=False)
    assert res.status_code == 303 and res.headers["location"] == "/dashboard"
    assert _stamp("alice") is None
    assert world.get("/profile", follow_redirects=False).status_code == 200
    with SessionLocal() as db:
        assert (db.query(DailySpend).filter_by(user_id=uid).count(), db.query(Debt).filter_by(user_id=uid).count()) == counts


def test_restore_needs_csrf(world):
    assert _close(world).status_code == 200
    _login(world, "alice")
    res = world.post("/auth/restore-account", data={"csrf": "bad"}, follow_redirects=False)
    assert res.status_code == 400 and _stamp("alice") is not None


def test_restore_refused_after_grace_even_with_a_fresh_password_proof(world):
    from app import account_close as ac

    assert _close(world).status_code == 200
    _login(world, "alice")
    t = _csrf(world, "/auth/restore")
    _set_stamp("alice", datetime.now(timezone.utc) - timedelta(days=8))
    res = world.post("/auth/restore-account", data={"csrf": t}, follow_redirects=False)
    assert res.status_code == 200 and ac.NOT_FOUND_OR_EXPIRED in res.text
    assert _stamp("alice") is not None


def test_signin_after_grace_shows_not_found_copy(world):
    _set_stamp("alice", datetime.now(timezone.utc) - timedelta(days=8))
    res = _login(world, "alice")
    assert res.status_code == 200
    assert "حسابی با این نام کاربری پیدا نشد یا مهلت ۷ روزهٔ بازگردانی تمام شده است." in res.text
    assert world.get("/dashboard", follow_redirects=False).status_code == 303


def test_restore_marker_expires(world, monkeypatch):
    import time as _time

    assert _close(world).status_code == 200
    _login(world, "alice")
    real = _time.time()
    monkeypatch.setattr("app.account_close.time.time", lambda: real + 11 * 60)
    assert world.get("/auth/restore", follow_redirects=False).status_code == 303


def test_username_stays_reserved_during_grace(world):
    assert _close(world).status_code == 200
    t = _csrf(world, "/register")
    res = world.post("/register", data={"username": "alice", "password": PW, "password_confirm": PW, "csrf": t})
    assert "قبلاً ثبت شده" in res.text


def test_legacy_login_and_native_login_also_hold_closed_accounts(world):
    assert _close(world).status_code == 200
    t = _csrf(world, "/auth")
    res = world.post("/login", data={"username": "alice", "password": PW, "csrf": t}, follow_redirects=False)
    assert res.status_code == 303 and res.headers["location"] == "/auth/restore"
    world.post("/logout", data={"csrf": _csrf(world, "/auth/restore")})
    csrf = world.get("/api/auth/csrf").json()["csrf"]
    res = world.post("/api/auth/continue", json={"username": "alice", "password": PW}, headers={"X-CSRF-Token": csrf})
    assert res.status_code == 403 and res.json()["result"] == "closed"
    assert world.get("/api/auth/session").status_code == 401


def test_due_reminders_skip_closed_accounts(world):
    from app.db import SessionLocal
    from app.due_reminders import send_due_reminders
    from app.models import Debt

    _set_stamp("alice", datetime.now(timezone.utc))
    with SessionLocal() as db:
        db.query(Debt).update({Debt.due_year: 1405, Debt.due_month: 1, Debt.due_day: 1, Debt.deleted_at: None})
        db.commit()
    calls = []

    def push(db, user_id, **kw):
        calls.append(user_id)
        return 1

    with SessionLocal() as db:
        send_due_reminders(db, now=datetime(2026, 12, 2, 17, 30, tzinfo=timezone.utc), push=push)
    assert _user("alice") not in calls


# ---- purge -------------------------------------------------------------------------------------

def _counts(db_path):
    c = sqlite3.connect(db_path)
    out = {}
    for (t,) in c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'").fetchall():
        cols = {r[1] for r in c.execute(f'pragma table_info("{t}")')}
        if "user_id" in cols:
            out[t] = {uid: n for uid, n in c.execute(f'select user_id, count(*) from "{t}" group by user_id')}
    out["users"] = {r[0]: 1 for r in c.execute("select id from users")}
    out["spend_categories"] = c.execute("select count(*) from spend_categories").fetchone()[0]
    c.close()
    return out


def _db_path():
    from app.db import engine

    return engine.url.database


def test_purge_removes_only_expired_closed_accounts(world):
    from app.config import DATA_DIR
    from app.db import SessionLocal
    from app.user_delete import purge_closed_accounts

    carol = _make_user("carol")
    _seed("carol", "CAR")
    now = datetime.now(timezone.utc)
    _set_stamp("alice", now - timedelta(days=8))
    _set_stamp("carol", now - timedelta(days=3))
    alice, bob = _user("alice"), _user("bob")
    before = _counts(_db_path())
    with SessionLocal() as db:
        assert purge_closed_accounts(db, now) == ["alice"]
    after = _counts(_db_path())
    assert alice not in after["users"] and bob in after["users"] and carol in after["users"]
    for table, per_user in after.items():
        if table in ("users", "spend_categories"):
            continue
        assert alice not in per_user, table
        assert per_user.get(bob) == before[table].get(bob), table
        assert per_user.get(carol) == before[table].get(carol), table
    assert after["spend_categories"] == before["spend_categories"]
    backups = list((Path(DATA_DIR) / "backups").glob("predelete-*.db"))
    assert len(backups) == 1
    snap = sqlite3.connect(backups[0])
    assert snap.execute("select count(*) from users where username='alice'").fetchone()[0] == 1
    snap.close()
    audit = sqlite3.connect(_db_path()).execute(
        "select actor_username, action, backup_filename from admin_audit_log").fetchall()
    assert audit == [("system", "close_account", backups[0].name)]


def test_purge_takes_one_backup_per_account(world):
    from app.config import DATA_DIR
    from app.db import SessionLocal
    from app.user_delete import purge_closed_accounts

    _make_user("carol")
    now = datetime.now(timezone.utc)
    _set_stamp("alice", now - timedelta(days=9))
    _set_stamp("carol", now - timedelta(days=8))
    with SessionLocal() as db:
        assert purge_closed_accounts(db, now) == ["alice", "carol"]
    assert len(list((Path(DATA_DIR) / "backups").glob("predelete-*.db"))) == 2


def test_purge_aborts_without_deleting_when_backup_fails(world, monkeypatch):
    from app.db import SessionLocal
    from app.user_delete import DeleteRefused, purge_closed_accounts

    def boom(conn, name):
        raise OSError("disk full")

    monkeypatch.setattr("app.user_delete._backup_from", boom)
    now = datetime.now(timezone.utc)
    _set_stamp("alice", now - timedelta(days=8))
    before = _counts(_db_path())
    with SessionLocal() as db:
        with pytest.raises(DeleteRefused):
            purge_closed_accounts(db, now)
    assert _counts(_db_path()) == before
    assert sqlite3.connect(_db_path()).execute("select count(*) from admin_audit_log").fetchone()[0] == 0


def test_purge_failure_mid_delete_rolls_back_that_account(world, monkeypatch):
    from app.db import SessionLocal
    from app.user_delete import purge_closed_accounts

    def fail(conn):
        raise RuntimeError("late failure")

    monkeypatch.setattr("app.user_delete._before_commit_hook", fail)
    now = datetime.now(timezone.utc)
    _set_stamp("alice", now - timedelta(days=8))
    before = _counts(_db_path())
    with SessionLocal() as db:
        with pytest.raises(RuntimeError):
            purge_closed_accounts(db, now)
    assert _counts(_db_path()) == before


def test_purge_skips_admins_and_restored_accounts(world, monkeypatch):
    from app.db import SessionLocal
    from app.user_delete import purge_closed_accounts

    monkeypatch.setattr("app.security.ADMIN_USERNAMES", frozenset({"alice"}))
    now = datetime.now(timezone.utc)
    _set_stamp("alice", now - timedelta(days=30))
    with SessionLocal() as db:
        assert purge_closed_accounts(db, now) == []
    assert _user("alice") and _user("bob")


def test_purge_leaves_accounts_inside_the_grace_period(world):
    from app.db import SessionLocal
    from app.user_delete import purge_closed_accounts

    now = datetime.now(timezone.utc)
    _set_stamp("alice", now - timedelta(days=6, hours=23))
    with SessionLocal() as db:
        assert purge_closed_accounts(db, now) == []


def test_nightly_job_wrapper_swallows_a_refused_run(world, monkeypatch):
    import app.backup as backup
    from app.user_delete import DeleteRefused

    def refused(db, now=None):
        raise DeleteRefused("no backup")

    monkeypatch.setattr("app.user_delete.purge_closed_accounts", refused)
    assert backup.purge_closed_accounts_job() == []
    _set_stamp("alice", datetime.now(timezone.utc) - timedelta(days=8))
    monkeypatch.undo()
    assert backup.purge_closed_accounts_job() == ["alice"]


def test_nightly_worker_purges_after_a_successful_backup(world, monkeypatch):
    import app.backup as backup

    _set_stamp("alice", datetime.now(timezone.utc) - timedelta(days=8))
    calls = []
    sleeps = {"n": 0}

    async def fake_sleep(_):
        sleeps["n"] += 1
        if sleeps["n"] > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr(backup.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(backup, "seconds_until_next_run", lambda: 0)
    monkeypatch.setattr(backup, "run_backup_locked", lambda: [Path("nightly-x.sqlite.gz")])
    monkeypatch.setattr(backup, "purge_closed_accounts_job", lambda: calls.append("purge") or [])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(backup.nightly_worker())
    assert calls == ["purge"]


def test_nightly_worker_does_not_purge_when_the_backup_did_not_run(world, monkeypatch):
    import app.backup as backup

    calls = []
    sleeps = {"n": 0}

    async def fake_sleep(_):
        sleeps["n"] += 1
        if sleeps["n"] > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr(backup.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(backup, "seconds_until_next_run", lambda: 0)
    monkeypatch.setattr(backup, "run_backup_locked", lambda: None)
    monkeypatch.setattr(backup, "purge_closed_accounts_job", lambda: calls.append("purge") or [])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(backup.nightly_worker())
    assert calls == []


def test_batch_admin_delete_still_deletes_everything_for_a_user(world):
    """The shared row-delete helper keeps the admin batch delete behaviour."""
    import app.user_delete as ud

    c = sqlite3.connect(_db_path(), isolation_level=None)
    alice = _user("alice")
    ud._delete_user_rows(c, alice)
    c.close()
    after = _counts(_db_path())
    assert alice not in after["users"]
    assert all(alice not in v for k, v in after.items() if k not in ("users", "spend_categories"))


def _insert(c, table, **values):
    for _, name, typ, notnull, default, pk in c.execute(f"pragma table_info({table})").fetchall():
        if name in values or not notnull or default is not None or pk:
            continue
        t = (typ or "").upper()
        values[name] = 0 if any(k in t for k in ("INT", "NUM", "DEC", "BOOL", "FLOAT", "REAL")) else (
            "2026-01-01 00:00:00" if ("DATE" in t or "TIME" in t) else f"fake-{name}"
        )
    keys = ",".join(values)
    c.execute(f"insert into {table} ({keys}) values ({','.join('?' * len(values))})", tuple(values.values()))


# ---- migration ---------------------------------------------------------------------------------

def test_0017_is_in_the_single_alembic_chain():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "app/migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert "0017_close_requested_at" in {r.revision for r in script.walk_revisions()}
    assert script.get_revision("0017_close_requested_at").down_revision == "0016_spend_category_memory"


def test_migration_0016_to_0017_up_down_on_copy(tmp_path):
    db = tmp_path / "base.db"
    _alembic(db, "upgrade", "0016_spend_category_memory")
    c = sqlite3.connect(db)
    _insert(c, "users", id=1, username="sara_demo", password_hash="x")
    c.commit()
    c.close()
    copy = tmp_path / "copy.db"
    shutil.copy2(db, copy)

    _alembic(copy, "upgrade", "0017_close_requested_at")
    c = sqlite3.connect(copy)
    assert "close_requested_at" in {r[1] for r in c.execute("pragma table_info(users)")}
    assert c.execute("select username, close_requested_at from users").fetchall() == [("sara_demo", None)]
    c.close()

    _alembic(copy, "stamp", "0016_spend_category_memory")
    _alembic(copy, "upgrade", "0017_close_requested_at")  # idempotent re-run

    c = sqlite3.connect(copy)
    c.execute("update users set close_requested_at='2026-12-01 10:00:00'")
    c.commit()
    c.close()
    with pytest.raises(subprocess.CalledProcessError):
        _alembic(copy, "downgrade", "0016_spend_category_memory")
    c = sqlite3.connect(copy)
    c.execute("update users set close_requested_at=NULL")
    c.commit()
    c.close()
    _alembic(copy, "downgrade", "0016_spend_category_memory")
    c = sqlite3.connect(copy)
    assert "close_requested_at" not in {r[1] for r in c.execute("pragma table_info(users)")}
    assert c.execute("select username from users").fetchall() == [("sara_demo",)]
    c.close()


# ---- UI copy and templates ---------------------------------------------------------------------

def test_settings_page_has_export_and_close_entries(world):
    page = world.get("/profile").text
    for copy in ("دریافت داده‌های من", "فایل zip شامل جدول‌های CSV؛ با اکسل باز می‌شود.", "حقوق ماهانه هم باشد",
                 "ساخت فایل انجام نشد", "لطفاً دوباره امتحان کنید.", "حذف حساب"):
        assert copy in page, copy
    assert 'name="include_salary"' in page and "checked" not in re.search(r'<input type="checkbox" name="include_salary"[^>]*>', page).group(0)
    assert 'action="/profile/export"' in page
    assert "account-data.js?v=" in page
    assert page.index("دریافت داده‌های من") < page.index("حذف حساب")
    assert page.index('id="account"') < page.index('id="data-export"') < page.index('id="logout"')
    assert "حذف حساب" not in world.get("/profile?tab=debts").text


def test_close_flow_script_has_every_approved_string():
    js = (ROOT / "app/static/account-data.js").read_text(encoding="utf-8")
    for copy in (
        "حذف حساب", "همهٔ دارایی‌ها، بدهی‌ها، خرج‌ها و تنظیمات شما پاک می‌شود. قبلش می‌توانید داده‌هایتان را دریافت کنید.",
        "دریافت داده‌ها", "تأیید هویت", "رمز عبور فعلی", "برای تأیید بنویسید «حذف»", "رمز عبور نادرست است.",
        "مطمئنید می‌خواهید حسابتان حذف شود؟",
        "بلافاصله از حساب خارج می‌شوید و داده‌هایتان تا ۷ روز برای بازگردانی نگه داشته می‌شود.",
        "در حال آماده‌سازی…", "تلاش دوباره", "انصراف", "بازگشت", "ادامه",
    ):
        assert copy in js, copy
    assert "/profile/close/check" in js and "/profile/close" in js
    assert re.search(r"\bsetTimeout\b.*revokeObjectURL|revokeObjectURL", js)


def test_dialog_focuses_cancel_first_in_script():
    js = (ROOT / "app/static/account-data.js").read_text(encoding="utf-8")
    final = js[js.index("function stepThree"):]
    assert final.index('button("انصراف"') < final.index('button("حذف حساب"')
    assert "mount(box, back, cancel)" in final


def test_new_script_is_precached_and_versioned():
    sw = (ROOT / "app/static/sw.js").read_text(encoding="utf-8")
    assert '"/static/account-data.js"' in sw
    from app.config import STATIC_ASSET_VERSION

    assert STATIC_ASSET_VERSION >= "20261202h"


def test_no_amounts_or_salary_in_settings_html(world):
    page = world.get("/profile").text
    assert "12345678" not in page and "۱۲٬۳۴۵٬۶۷۸" not in page


def test_restore_page_has_no_navigation_into_the_app(world):
    assert _close(world).status_code == 200
    _login(world, "alice")
    page = world.get("/auth/restore").text
    assert 'data-main-nav' not in page
    assert 'action="/auth/restore-account"' in page and 'action="/logout"' in page
