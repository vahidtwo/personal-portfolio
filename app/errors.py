"""Persian HTML error pages for browser requests; JSON errors stay JSON."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.security import redirect_to_login

HOME_HREF = "/"
HOME_BUTTON = "بازگشت به صفحهٔ اصلی"

PAGES = {
    404: {
        "title": "این صفحه پیدا نشد",
        "body": "نشانی اشتباه است یا این صفحه دیگر وجود ندارد.",
        "document_title": "صفحه پیدا نشد · دارایی‌تو",
    },
    403: {
        "title": "به این صفحه دسترسی ندارید",
        "body": "اگر فکر می‌کنید اشتباه شده، دوباره وارد شوید.",
        "document_title": "به این صفحه دسترسی ندارید · دارایی‌تو",
    },
    405: {
        "title": "این درخواست انجام نشد",
        "body": "لطفاً از صفحهٔ قبل دوباره امتحان کنید.",
        "document_title": "این درخواست انجام نشد · دارایی‌تو",
    },
    500: {
        "title": "مشکلی پیش آمد",
        "body": "خطا از طرف ماست. چند دقیقه دیگر دوباره امتحان کنید.",
        "document_title": "مشکلی پیش آمد · دارایی‌تو",
    },
}

JSON_PATHS = frozenset({"/api", "/mcp", "/health"})
JSON_PREFIXES = ("/api/", "/mcp/")


def error_copy(status_code: int) -> dict:
    if status_code == 404:
        return PAGES[404]
    if status_code == 403:
        return PAGES[403]
    if 400 <= status_code < 500:
        return PAGES[405]
    return PAGES[500]


def wants_error_json(request: Request) -> bool:
    path = request.url.path
    if path in JSON_PATHS or path.startswith(JSON_PREFIXES):
        return True
    accept = (request.headers.get("accept") or "").lower()
    if "text/html" in accept:
        return False
    if "application/json" in accept:
        return True
    content_type = (request.headers.get("content-type") or "").lower()
    return "application/json" in content_type


def html_error_response(request: Request, status_code: int) -> HTMLResponse:
    from app.db import SessionLocal
    from app.web import render

    copy = error_copy(status_code)
    db = None
    try:
        db = SessionLocal()
        response = render(
            request,
            "error.html",
            db,
            error_status=status_code,
            error_title=copy["title"],
            error_body=copy["body"],
            error_button=HOME_BUTTON,
            error_href=HOME_HREF,
            document_title=copy["document_title"],
        )
        response.status_code = status_code
        return response
    except Exception:
        title = copy["title"]
        body = copy["body"]
        doc = copy["document_title"]
        html = (
            "<!DOCTYPE html><html lang=\"fa\" dir=\"rtl\"><head><meta charset=\"UTF-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{doc}</title></head><body>"
            f"<h1>{title}</h1><p>{body}</p>"
            f"<a href=\"{HOME_HREF}\">{HOME_BUTTON}</a></body></html>"
        )
        return HTMLResponse(html, status_code=status_code)
    finally:
        if db is not None:
            db.close()


def json_error_response(status_code: int, detail) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status_code)


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
    if exc.status_code == 401:
        if wants_error_json(request):
            return json_error_response(401, exc.detail)
        return redirect_to_login(request)
    if wants_error_json(request):
        response = json_error_response(exc.status_code, exc.detail)
        if exc.headers:
            response.headers.update(exc.headers)
        return response
    return html_error_response(request, exc.status_code)


async def unhandled_exception_handler(request: Request, exc: Exception) -> Response:
    import logging

    logging.getLogger("app.errors").exception("Unhandled error on %s", request.url.path)
    if wants_error_json(request):
        return json_error_response(500, "Internal Server Error")
    return html_error_response(request, 500)
