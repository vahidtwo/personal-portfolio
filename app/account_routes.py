"""Settings → حساب: data export, close account, and restoring a closed account during its grace period."""
from __future__ import annotations

import unicodedata

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app import account_close as ac
from app import rate_limit
from app.data_export import build_zip, export_filename
from app.db import get_db
from app.models import utcnow
from app.security import (
    attach_session_cookie_deletion,
    get_authenticated_user,
    invalidate_session,
    redirect_to_login,
    require_csrf,
    verify_password,
)
from app.web import flash, render

router = APIRouter()

_NO_STORE = {"Cache-Control": "no-store"}
_TRUE = frozenset({"1", "true", "on", "yes"})


def _wants_json(request: Request) -> bool:
    return "application/json" in (request.headers.get("accept") or "")


def _csrf_from(request: Request, form_value: str) -> str:
    return form_value or request.headers.get("x-csrf-token", "")


def _login_needed(request: Request):
    if _wants_json(request):
        return JSONResponse({"ok": False, "error": "login"}, status_code=401, headers=_NO_STORE)
    return redirect_to_login(request)


@router.post("/profile/export")
async def export_data(
    request: Request,
    csrf: str = Form(""),
    include_salary: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, _csrf_from(request, csrf))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_needed(request)
    payload = build_zip(db, user, include_salary=include_salary.strip().lower() in _TRUE)
    return Response(
        payload,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{export_filename()}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _close_error(request: Request, message: str, status: int, field: str = "", retry_after: int = 0):
    if _wants_json(request):
        headers = dict(_NO_STORE)
        if retry_after:
            headers["Retry-After"] = str(retry_after)
        return JSONResponse({"ok": False, "field": field, "error": message}, status_code=status, headers=headers)
    flash(request, message, error=True)
    return RedirectResponse("/profile#account", status_code=303)


def _check_close_inputs(request: Request, user, password: str, confirm: str):
    """Shared by the step-2 check and the final close. Returns an error response, or None when all is well."""
    if ac.is_closed(user):
        return _close_error(request, ac.ALREADY_CLOSED, 409)
    key = f"close:user:{user.id}"
    window, limit = rate_limit.LOGIN_WINDOW_SECONDS, rate_limit.LOGIN_FAILS_PER_USER
    wait = rate_limit.retry_after(key, limit, window)
    if wait:
        return _close_error(request, ac.RATE_LIMITED, 429, "password", retry_after=wait)
    if unicodedata.normalize("NFC", (confirm or "").strip()) != ac.CONFIRM_WORD:
        return _close_error(request, ac.WRONG_CONFIRM, 422, "confirm")
    if not verify_password(password or "", user.password_hash):
        rate_limit.record(key, window, limit)
        return _close_error(request, ac.WRONG_PASSWORD, 422, "password")
    return None


@router.post("/profile/close/check")
async def close_check(
    request: Request,
    csrf: str = Form(""),
    password: str = Form(""),
    confirm: str = Form(""),
    db: Session = Depends(get_db),
):
    """Step 2 of the close flow: password + typed word are checked now, nothing is changed."""
    require_csrf(request, _csrf_from(request, csrf))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_needed(request)
    refused = _check_close_inputs(request, user, password, confirm)
    if refused is not None:
        return refused
    return JSONResponse({"ok": True}, headers=_NO_STORE)


@router.post("/profile/close")
async def close_account(
    request: Request,
    csrf: str = Form(""),
    password: str = Form(""),
    confirm: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, _csrf_from(request, csrf))
    user = get_authenticated_user(request, db)
    if user is None:
        return _login_needed(request)
    refused = _check_close_inputs(request, user, password, confirm)
    if refused is not None:
        return refused
    try:
        ac.request_close(db, user)
    except ac.CloseRefused as exc:
        return _close_error(request, exc.message, exc.status)
    rate_limit.clear(f"close:user:{user.id}")
    invalidate_session(request)
    if _wants_json(request):
        response = JSONResponse({"ok": True, "redirect": "/account/closed"}, headers=_NO_STORE)
    else:
        response = RedirectResponse("/account/closed", status_code=303)
    response.headers["Clear-Site-Data"] = '"cache"'
    return attach_session_cookie_deletion(response)


@router.get("/account/closed", response_class=HTMLResponse)
async def account_closed(request: Request, db: Session = Depends(get_db)):
    return render(request, "account_closed.html", db, notice=ac.CLOSED_NOTICE)


@router.get("/auth/restore", response_class=HTMLResponse)
async def restore_form(request: Request, db: Session = Depends(get_db)):
    user = ac.pending_restore_user(request, db)
    if user is None or not ac.in_grace(user):
        return RedirectResponse("/auth", status_code=303)
    return render(
        request, "account_restore.html", db,
        closed_username=user.username, days_left_fa=ac.days_left_fa(user),
    )


@router.post("/auth/restore-account")
async def restore_account(request: Request, csrf: str = Form(""), db: Session = Depends(get_db)):
    """Clears the close stamp. Needs the password proof from the sign-in step; only valid during the grace period."""
    require_csrf(request, _csrf_from(request, csrf))
    wants_json = _wants_json(request)
    user = ac.pending_restore_user(request, db)
    if user is None:
        if wants_json:
            return JSONResponse({"ok": False, "error": "login"}, status_code=401, headers=_NO_STORE)
        return RedirectResponse("/auth", status_code=303)
    try:
        ac.restore(db, user)
    except ac.CloseRefused as exc:
        request.session.pop(ac.RESTORE_KEY, None)
        if wants_json:
            return JSONResponse({"ok": False, "error": exc.message}, status_code=exc.status, headers=_NO_STORE)
        from app.unified_auth import _page

        return _page(request, db, username=user.username, error=exc.message)
    request.session.pop(ac.RESTORE_KEY, None)
    user.last_login_at = utcnow()
    db.commit()
    request.session["user_id"] = user.id
    flash(request, "حساب شما برگردانده شد.")
    if wants_json:
        return JSONResponse({"ok": True, "redirect": "/dashboard"}, headers=_NO_STORE)
    return RedirectResponse("/dashboard", status_code=303)
