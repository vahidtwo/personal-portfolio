"""Closing an account: a 7-day grace period, then a purge by the nightly job (see app/user_delete.py).

Closing only stamps users.close_requested_at; nothing is deleted yet. While the stamp is set the account
cannot sign in or read any data (security.get_authenticated_user), the username stays reserved, and a
sign-in with the right password offers «بازگرداندن حساب» instead of opening the app.
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app import security
from app.formatting import persian_digits
from app.models import User

GRACE_DAYS = 7
CONFIRM_WORD = "حذف"
RESTORE_KEY = "restore_pending"
RESTORE_TTL_SECONDS = 10 * 60

CLOSED_NOTICE = "حساب شما حذف شد. تا ۷ روز با ورود دوباره می‌توانید برگردانید."
WRONG_PASSWORD = "رمز عبور نادرست است."
WRONG_CONFIRM = "برای تأیید، دقیقاً «حذف» را بنویسید."
ADMIN_REFUSED = "حساب ادمین حذف نمی‌شود."
ALREADY_CLOSED = "این حساب همین حالا در صف حذف است."
NOT_FOUND_OR_EXPIRED = "حسابی با این نام کاربری پیدا نشد یا مهلت ۷ روزهٔ بازگردانی تمام شده است."
RATE_LIMITED = "تلاش‌های ناموفق زیاد بود. کمی بعد دوباره امتحان کنید."


class CloseRefused(Exception):
    """The close was refused; `status` is the HTTP status and `message` the Persian text shown to the user."""

    def __init__(self, message: str, status: int = 400, field: str = ""):
        super().__init__(message)
        self.message = message
        self.status = status
        self.field = field


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _now(now: datetime | None) -> datetime:
    return _aware(now) if now else datetime.now(timezone.utc)


def in_grace(user: User, now: datetime | None = None) -> bool:
    """True while the account is closed and its 7 days have not run out."""
    if user.close_requested_at is None:
        return False
    return _now(now) < _aware(user.close_requested_at) + timedelta(days=GRACE_DAYS)


def is_closed(user: User) -> bool:
    return user.close_requested_at is not None


def days_left(user: User, now: datetime | None = None) -> int:
    """Whole days left to restore (rounded up, never below 1 while in grace)."""
    if not in_grace(user, now):
        return 0
    remaining = _aware(user.close_requested_at) + timedelta(days=GRACE_DAYS) - _now(now)
    return max(1, math.ceil(remaining.total_seconds() / 86400))


def days_left_fa(user: User, now: datetime | None = None) -> str:
    return persian_digits(str(days_left(user, now)))


def request_close(db: Session, user: User, now: datetime | None = None) -> None:
    """Stamp the account as closed. Admin names and accounts already closed are refused."""
    if security.normalize_username(user.username) in security.ADMIN_USERNAMES:
        raise CloseRefused(ADMIN_REFUSED, 403)
    if is_closed(user):
        raise CloseRefused(ALREADY_CLOSED, 409)
    user.close_requested_at = _now(now)
    db.commit()


def restore(db: Session, user: User, now: datetime | None = None) -> None:
    """Undo a close, only while the grace period is still running."""
    if not in_grace(user, now):
        raise CloseRefused(NOT_FOUND_OR_EXPIRED, 410)
    user.close_requested_at = None
    db.commit()


def begin_restore(request, user_id: int) -> None:
    """Remember, for a few minutes, that this browser proved the password of a closed account."""
    request.session[RESTORE_KEY] = {"uid": int(user_id), "t": time.time()}


def pending_restore_user(request, db: Session) -> User | None:
    """The closed account this browser may restore right now, else None (and the marker is dropped)."""
    data = request.session.get(RESTORE_KEY)
    if not isinstance(data, dict):
        return None
    try:
        fresh = time.time() - float(data.get("t", 0)) <= RESTORE_TTL_SECONDS
        user = db.get(User, int(data.get("uid", 0))) if fresh else None
    except (TypeError, ValueError):
        user = None
    if user is None or not is_closed(user):
        request.session.pop(RESTORE_KEY, None)
        return None
    return user
