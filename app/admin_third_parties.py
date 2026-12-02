"""Admin screen for third-party price API keys."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.formatting import format_when
from app.models import ThirdPartyToken
from app.security import get_authenticated_user, is_admin, redirect_to_login, require_csrf
from app.third_party_tokens import (
    ThirdPartyNameError,
    create_token,
    delete_token,
    regenerate_token,
    rename_token,
)
from app.web import flash, pop_flash, render

router = APIRouter()
_ONCE = "third_party_key_once"


def _admin_or_redirect(request: Request, db: Session):
    admin = get_authenticated_user(request, db)
    if admin is None:
        return redirect_to_login(request)
    if not is_admin(admin):
        flash(request, "دسترسی مدیریت ندارید.", error=True)
        return RedirectResponse("/dashboard", status_code=303)
    return None


def _remember_key(request: Request, name: str, raw: str) -> None:
    request.session[_ONCE] = {"name": name, "token": raw}


@router.get("/admin/third-parties", response_class=HTMLResponse)
async def third_parties_page(request: Request, db: Session = Depends(get_db)):
    denied = _admin_or_redirect(request, db)
    if denied is not None:
        return denied
    fresh = request.session.pop(_ONCE, None)
    rows = db.query(ThirdPartyToken).order_by(ThirdPartyToken.id.asc()).all()
    flash_message, flash_error = pop_flash(request)
    return render(
        request,
        "admin_third_parties.html",
        db,
        rows=[
            {
                "id": row.id,
                "name": row.name,
                "prefix": row.token_prefix,
                "created_label": format_when(row.created_at),
            }
            for row in rows
        ],
        fresh=fresh if isinstance(fresh, dict) else None,
        flash=flash_message,
        flash_error=flash_error,
    )


@router.post("/admin/third-parties")
async def third_parties_create(
    request: Request,
    name: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    denied = _admin_or_redirect(request, db)
    if denied is not None:
        return denied
    try:
        row, raw = create_token(db, name)
    except ThirdPartyNameError as error:
        flash(request, str(error), error=True)
        return RedirectResponse("/admin/third-parties", status_code=303)
    _remember_key(request, row.name, raw)
    flash(request, "کلید ساخته شد. همین حالا کپی کنید؛ دوباره نشان داده نمی‌شود.")
    return RedirectResponse("/admin/third-parties", status_code=303)


@router.post("/admin/third-parties/{token_id}")
async def third_parties_rename(
    token_id: int,
    request: Request,
    name: str = Form(""),
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    denied = _admin_or_redirect(request, db)
    if denied is not None:
        return denied
    row = db.get(ThirdPartyToken, token_id)
    if row is None:
        flash(request, "این کلید پیدا نشد.", error=True)
        return RedirectResponse("/admin/third-parties", status_code=303)
    try:
        rename_token(db, row, name)
    except ThirdPartyNameError as error:
        flash(request, str(error), error=True)
        return RedirectResponse("/admin/third-parties", status_code=303)
    flash(request, "نام ذخیره شد.")
    return RedirectResponse("/admin/third-parties", status_code=303)


@router.post("/admin/third-parties/{token_id}/regenerate")
async def third_parties_regenerate(
    token_id: int,
    request: Request,
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    denied = _admin_or_redirect(request, db)
    if denied is not None:
        return denied
    row = db.get(ThirdPartyToken, token_id)
    if row is None:
        flash(request, "این کلید پیدا نشد.", error=True)
        return RedirectResponse("/admin/third-parties", status_code=303)
    raw = regenerate_token(db, row)
    _remember_key(request, row.name, raw)
    flash(request, "کلید تازه ساخته شد. کلید قبلی دیگر کار نمی‌کند.")
    return RedirectResponse("/admin/third-parties", status_code=303)


@router.post("/admin/third-parties/{token_id}/delete")
async def third_parties_delete(
    token_id: int,
    request: Request,
    csrf: str = Form(""),
    db: Session = Depends(get_db),
):
    require_csrf(request, csrf)
    denied = _admin_or_redirect(request, db)
    if denied is not None:
        return denied
    row = db.get(ThirdPartyToken, token_id)
    if row is None:
        flash(request, "این کلید پیدا نشد.", error=True)
        return RedirectResponse("/admin/third-parties", status_code=303)
    delete_token(db, row)
    flash(request, "کلید حذف شد.")
    return RedirectResponse("/admin/third-parties", status_code=303)
