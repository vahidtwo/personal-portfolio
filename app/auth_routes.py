"""Landing, register, login, and logout."""

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.config import LANDING_URL
from app.db import get_db
from app.models import User, utcnow
from app import account_close, rate_limit
from app.formatting import persian_digits
from app import security
from app.security import (
    SESSION_PW_KEY,
    password_stamp,
    attach_session_cookie_deletion,
    get_authenticated_user,
    hash_password,
    invalidate_session,
    normalize_username,
    redirect_to_dashboard_if_authenticated,
    require_csrf,
    validate_password,
    validate_username,
    verify_password,
)
from app.web import flash, render, templates

router = APIRouter()

GUIDES = {
    "/guides/personal-assets": "مدیریت دارایی شخصی",
    "/guides/monthly-expenses": "مدیریت خرج و مخارج",
}


@router.api_route("/guides/{slug}", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def guide(request: Request, slug: str):
    path = f"/guides/{slug}"
    if path not in GUIDES:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(
        request,
        "guide.html",
        {
            "landing_url": LANDING_URL,
            "guides": GUIDES,
            "guide_path": path,
            "guide_title": GUIDES[path],
        },
    )


@router.get("/", response_class=HTMLResponse)
async def home(request: Request, db: Session = Depends(get_db)):
    if redirect := redirect_to_dashboard_if_authenticated(request, db):
        return redirect
    from app.pwa import apk_size_label_fa, load_android_release, to_fa_digits

    release = load_android_release()
    return render(
        request,
        "landing.html",
        db,
        landing_url=LANDING_URL,
        guides=GUIDES,
        apk_version_fa=to_fa_digits(release["versionCode"]) if release else None,
        apk_size_fa=apk_size_label_fa(release["size_bytes"]) if release else None,
    )


@router.head("/")
async def home_head():
    return Response(status_code=200, media_type="text/html")


@router.get("/register")
async def register_form(request: Request, db: Session = Depends(get_db)):
    """Phase 3: one sign-in page. Old links and bookmarks land on /auth."""
    if redirect := redirect_to_dashboard_if_authenticated(request, db):
        return redirect
    return RedirectResponse("/auth", status_code=303)


@router.post("/register")
async def register(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    password_confirm: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    username = normalize_username(username)
    ip_key = f"register:ip:{rate_limit.client_ip(request)}"
    if rate_limit.is_limited(ip_key, rate_limit.REGISTER_PER_IP, rate_limit.REGISTER_WINDOW_SECONDS):
        return render(
            request,
            "register.html",
            db,
            error="تعداد ثبت‌نام زیاد است. کمی بعد دوباره تلاش کنید",
            form={"username": username},
        )
    error = validate_username(username) or validate_password(password)
    # Signing up with an admin name is only allowed to bootstrap an empty install.
    if not error and username in security.ADMIN_USERNAMES and db.query(User.id).first() is not None:
        error = security.ADMIN_NAME_ERROR
    if not error and password != password_confirm:
        error = "رمز عبور و تکرار آن یکسان نیستند"
    if error:
        return render(request, "register.html", db, error=error, form={"username": username})
    if db.query(User).filter(User.username == username).first():
        return render(
            request,
            "register.html",
            db,
            error="این نام کاربری قبلاً ثبت شده است",
            form={"username": username},
        )
    user = User(username=username, password_hash=hash_password(password), last_login_at=utcnow())
    db.add(user)
    db.commit()
    rate_limit.record(ip_key, rate_limit.REGISTER_WINDOW_SECONDS)
    request.session["user_id"] = user.id
    request.session[SESSION_PW_KEY] = password_stamp(user)
    flash(request, "حساب شما ساخته شد. دارایی‌هایتان را در صفحهٔ دارایی‌ها وارد کنید.")
    return RedirectResponse("/assets", status_code=303)


@router.get("/login")
async def login_form(request: Request, db: Session = Depends(get_db)):
    """Phase 3: one sign-in page. Old links and bookmarks land on /auth."""
    if redirect := redirect_to_dashboard_if_authenticated(request, db):
        return redirect
    return RedirectResponse("/auth", status_code=303)


@router.post("/login")
async def login(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    username = normalize_username(username)
    ip = rate_limit.client_ip(request)
    user_key = f"login:user:{username}:{ip}"
    ip_key = f"login:ip:{ip}"
    window = rate_limit.LOGIN_WINDOW_SECONDS
    if rate_limit.is_limited(user_key, rate_limit.LOGIN_FAILS_PER_USER, window) or rate_limit.is_limited(
        ip_key, rate_limit.LOGIN_FAILS_PER_IP, window
    ):
        wait = max(
            rate_limit.retry_after(user_key, rate_limit.LOGIN_FAILS_PER_USER, window),
            rate_limit.retry_after(ip_key, rate_limit.LOGIN_FAILS_PER_IP, window),
        )
        resp = render(
            request,
            "login.html",
            db,
            error=f"تلاش‌های ناموفق زیاد بود. {persian_digits(str(max(1, -(-wait // 60))))} دقیقه دیگر دوباره امتحان کنید",
            form={"username": username},
        )
        resp.status_code = 429
        resp.headers["Retry-After"] = str(wait)
        return resp
    user = db.query(User).filter(User.username == username).first()
    if user is None or not verify_password(password, user.password_hash):
        rate_limit.record(user_key, window, rate_limit.LOGIN_FAILS_PER_USER)
        rate_limit.record(ip_key, window, rate_limit.LOGIN_FAILS_PER_IP)
        return render(
            request,
            "login.html",
            db,
            error="نام کاربری یا رمز عبور نادرست است",
            form={"username": username},
        )
    rate_limit.clear(user_key)
    rate_limit.clear(ip_key)
    if account_close.is_closed(user):
        if account_close.in_grace(user):
            account_close.begin_restore(request, user.id)
            return RedirectResponse("/auth/restore", status_code=303)
        return render(request, "login.html", db, error=account_close.NOT_FOUND_OR_EXPIRED, form={"username": username})
    user.last_login_at = utcnow()
    db.commit()
    request.session["user_id"] = user.id
    request.session[SESSION_PW_KEY] = password_stamp(user)
    return RedirectResponse("/dashboard", status_code=303)


@router.post("/logout")
async def logout(request: Request, csrf: str = Form("")):
    require_csrf(request, csrf)
    invalidate_session(request)
    response = RedirectResponse("/auth", status_code=303)
    # Drop the browser's HTTP cache (and back/forward cache) for this site: no private page after logout.
    # The service worker deletes its own offline copy of the dashboard on this same response.
    response.headers["Clear-Site-Data"] = '"cache"'
    return attach_session_cookie_deletion(response)
