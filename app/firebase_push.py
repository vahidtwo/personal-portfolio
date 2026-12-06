"""Firebase Cloud Messaging (server SDK)."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

import app.config as config
from app.config import (
    FIREBASE_CLIENT_EMAIL,
    FIREBASE_PRIVATE_KEY,
    FIREBASE_PRIVATE_KEY_ID,
    FIREBASE_PROJECT_ID,
    firebase_web_config,
)
from app.models import PushDeviceToken, User

logger = logging.getLogger(__name__)

_ADMIN_REQUIRED_ENV = (
    "FIREBASE_PROJECT_ID",
    "FIREBASE_CLIENT_EMAIL",
    "FIREBASE_PRIVATE_KEY",
)


class FirebaseAdminConfigError(RuntimeError):
    """Server Firebase Admin env is missing or invalid."""


def normalize_firebase_private_key(raw: str) -> str:
    key = (raw or "").strip()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
        key = key[1:-1]
    return key.replace("\\n", "\n")


def _missing_admin_env_vars() -> list[str]:
    missing: list[str] = []
    if not (FIREBASE_PROJECT_ID or "").strip():
        missing.append("FIREBASE_PROJECT_ID")
    if not (FIREBASE_CLIENT_EMAIL or "").strip():
        missing.append("FIREBASE_CLIENT_EMAIL")
    if not (FIREBASE_PRIVATE_KEY or "").strip():
        missing.append("FIREBASE_PRIVATE_KEY")
    return missing


def _admin_env_partially_set() -> bool:
    return bool(
        (os.environ.get("FIREBASE_CLIENT_EMAIL") or "").strip()
        or (os.environ.get("FIREBASE_PRIVATE_KEY") or "").strip()
    )


def _service_account_dict() -> dict[str, str]:
    missing = _missing_admin_env_vars()
    if missing:
        raise FirebaseAdminConfigError(
            "Firebase Admin is missing required environment variables: " + ", ".join(missing)
        )
    private_key = normalize_firebase_private_key(FIREBASE_PRIVATE_KEY)
    if "BEGIN PRIVATE KEY" not in private_key:
        raise FirebaseAdminConfigError("FIREBASE_PRIVATE_KEY is not a valid PEM private key")
    project_id = FIREBASE_PROJECT_ID.strip()
    client_email = FIREBASE_CLIENT_EMAIL.strip()
    payload: dict[str, str] = {
        "type": "service_account",
        "project_id": project_id,
        "private_key": private_key,
        "client_email": client_email,
        "client_id": "",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
        "client_x509_cert_url": f"https://www.googleapis.com/robot/v1/metadata/x509/{client_email.replace('@', '%40')}",
    }
    if (FIREBASE_PRIVATE_KEY_ID or "").strip():
        payload["private_key_id"] = FIREBASE_PRIVATE_KEY_ID.strip()
    return payload


def get_firebase_admin() -> Any:
    """Initialize firebase-admin once from env vars; return the App instance."""
    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError as exc:
        raise FirebaseAdminConfigError("firebase-admin package is not installed") from exc

    if firebase_admin._apps:
        return firebase_admin.get_app()

    cred = credentials.Certificate(_service_account_dict())
    return firebase_admin.initialize_app(cred)


def validate_firebase_admin_at_startup() -> None:
    """If Admin env vars are partially configured, require a complete config (fail fast)."""
    if not _admin_env_partially_set():
        return
    get_firebase_admin()
    logger.info("Firebase Admin credentials loaded from environment variables")


def firebase_admin_ready() -> bool:
    try:
        get_firebase_admin()
        return True
    except FirebaseAdminConfigError as exc:
        logger.warning("%s", exc)
        return False
    except Exception:
        logger.exception("Firebase Admin initialization failed")
        return False


def dry_run_firebase_message(*, token: str = "dry-run-token") -> None:
    """Validate credentials and message shape without delivering (FCM dry_run)."""
    get_firebase_admin()
    from firebase_admin import messaging

    message = messaging.Message(
        notification=messaging.Notification(title="دارایی‌تو", body="dry-run"),
        token=token,
    )
    messaging.send(message, dry_run=True)


def upsert_device_token(db: Session, user: User, token: str, platform: str) -> None:
    token = token.strip()
    if not token:
        return
    platform = platform if platform in ("web", "android") else "web"
    existing = db.query(PushDeviceToken).filter(PushDeviceToken.token == token).one_or_none()
    if existing is not None:
        existing.user_id = user.id
        existing.platform = platform
    else:
        db.add(PushDeviceToken(user_id=user.id, token=token, platform=platform))


def remove_device_token(db: Session, user: User, token: str) -> None:
    token = token.strip()
    if not token:
        return
    row = (
        db.query(PushDeviceToken)
        .filter(PushDeviceToken.user_id == user.id, PushDeviceToken.token == token)
        .one_or_none()
    )
    if row is not None:
        db.delete(row)


def clear_user_device_tokens(db: Session, user_id: int) -> int:
    """Remove every registered push token for this account. Returns how many rows were deleted."""
    return (
        db.query(PushDeviceToken)
        .filter(PushDeviceToken.user_id == user_id)
        .delete(synchronize_session=False)
    )


def service_worker_firebase_snippet() -> str:
    """Prepended to /sw.js: the click owner first, then the Firebase SDK, before any other worker code."""
    click = """// Registered before the Firebase SDK so this handler, not the SDK's, opens every push tap.
self.addEventListener("notificationclick", onPushNotificationClick);
"""
    cfg = firebase_web_config()
    if cfg is None:
        return click
    cfg_json = json.dumps(cfg, ensure_ascii=False)
    return click + f"""
// Firebase is optional here: if gstatic cannot load, offline caching must still work.
let firebaseMessaging = null;
try {{
  importScripts("https://www.gstatic.com/firebasejs/11.6.0/firebase-app-compat.js");
  importScripts("https://www.gstatic.com/firebasejs/11.6.0/firebase-messaging-compat.js");
  firebase.initializeApp({cfg_json});
  firebaseMessaging = firebase.messaging();
}} catch (err) {{
  firebaseMessaging = null;
}}
// One display owner: a message with a notification part is shown by the SDK, so it is never shown here too.
if (firebaseMessaging) firebaseMessaging.onBackgroundMessage(function (payload) {{
  if (payload.notification) return;
  return showPushNotification(payload.data || {{}});
}});
// Without the SDK (gstatic blocked) nothing else shows the message: show it once here.
if (!firebaseMessaging) self.addEventListener("push", function (event) {{
  let msg = {{}};
  try {{ msg = event.data ? event.data.json() : {{}}; }} catch (err) {{ msg = {{}}; }}
  event.waitUntil(showPushNotification(pushMessageData(msg)));
}});

"""


def push_link_base() -> str:
    """Absolute https origin for web push links: PUBLIC_BASE_URL, else the main public host."""
    base = (config.PUBLIC_BASE_URL or "").strip().rstrip("/")
    if not base.startswith("https://"):
        base = config.MOVE_NEW_URL.rstrip("/")
    return base


def push_app_hosts() -> list[str]:
    """Hosts this app answers on (the public host, the main host, the old host kept for older installs)."""
    hosts: list[str] = []
    for url in (push_link_base(), config.MOVE_NEW_URL, "https://" + config.MOVE_NOTICE_OLD_HOST):
        host = urlsplit(url).netloc.lower()
        if host and host not in hosts:
            hosts.append(host)
    return hosts


def push_link(path: str | None) -> str:
    p = (path or "").strip()
    if not p.startswith("/") or p.startswith("//") or "\\" in p or any(c.isspace() for c in p):
        p = "/dashboard"
    return push_link_base() + p


PLATFORMS = ("web", "android")


@dataclass
class PushResult:
    sent: dict[str, int] = field(default_factory=lambda: {p: 0 for p in PLATFORMS})
    failed: dict[str, int] = field(default_factory=lambda: {p: 0 for p in PLATFORMS})
    devices: dict[str, int] = field(default_factory=lambda: {p: 0 for p in PLATFORMS})
    removed: int = 0
    error: str | None = None

    @property
    def total(self) -> int:
        return sum(self.sent.values())


def _push_data(title: str, body: str, data: dict[str, str] | None) -> dict[str, str]:
    out = {str(k): str(v) for k, v in (data or {}).items()}
    out["title"] = title
    out["body"] = body
    return out


WEB_ICON = "/static/icons/icon-192.png"


def build_message(token: str, platform: str, *, title: str, body: str, data: dict[str, str] | None):
    """Android: data-only, the app shows it. Web: a webpush notification the Firebase SDK shows, plus a link."""
    from firebase_admin import messaging

    payload = _push_data(title, body, data)
    if platform == "android":
        return messaging.Message(
            token=token,
            data=payload,
            android=messaging.AndroidConfig(priority="high", ttl=24 * 60 * 60),
        )
    return messaging.Message(
        token=token,
        data=payload,
        webpush=messaging.WebpushConfig(
            headers={"Urgency": "high", "TTL": str(24 * 60 * 60)},
            notification=messaging.WebpushNotification(
                title=title,
                body=body,
                icon=WEB_ICON,
                tag=payload.get("type") or None,
            ),
            fcm_options=messaging.WebpushFCMOptions(link=push_link(payload.get("url"))),
        ),
    )


def _is_stale_token_error(exc: BaseException | None) -> bool:
    if exc is None:
        return False
    from firebase_admin import messaging

    if isinstance(exc, (messaging.UnregisteredError, messaging.SenderIdMismatchError)):
        return True
    code = str(getattr(exc, "code", "") or "").lower()
    text = str(exc).lower()
    return code == "invalid-argument" and "registration token" in text


def send_push_detailed(
    db: Session,
    user_id: int,
    *,
    title: str,
    body: str,
    data: dict[str, str] | None = None,
) -> PushResult:
    result = PushResult()
    user = db.query(User).filter(User.id == user_id).one_or_none()
    if user is not None and not user.push_notifications_enabled:
        result.error = "disabled"
        return result
    rows = db.query(PushDeviceToken).filter(PushDeviceToken.user_id == user_id).all()
    for row in rows:
        platform = row.platform if row.platform in PLATFORMS else "web"
        result.devices[platform] += 1
    if not rows:
        result.error = "no-devices"
        return result
    if not firebase_admin_ready():
        result.error = "unconfigured"
        return result
    from firebase_admin import messaging

    entries = [(row.token, row.platform if row.platform in PLATFORMS else "web") for row in rows]
    messages = [build_message(t, p, title=title, body=body, data=data) for t, p in entries]
    try:
        response = messaging.send_each(messages)
    except Exception:
        logger.exception("Push send failed for user %s", user_id)
        result.error = "send-failed"
        return result
    stale: list[str] = []
    for (token, platform), item in zip(entries, response.responses):
        if item.success:
            result.sent[platform] += 1
            continue
        result.failed[platform] += 1
        exc = item.exception
        logger.warning(
            "Push to a %s device of user %s failed: %s %s",
            platform, user_id, type(exc).__name__, getattr(exc, "code", ""),
        )
        if _is_stale_token_error(exc):
            stale.append(token)
    for token in stale:
        db.query(PushDeviceToken).filter(PushDeviceToken.token == token).delete()
    if stale:
        db.commit()
        result.removed = len(stale)
    if not result.total:
        result.error = "not-delivered"
    return result


def send_push_to_user(
    db: Session,
    user_id: int,
    *,
    title: str,
    body: str,
    data: dict[str, str] | None = None,
) -> int:
    return send_push_detailed(db, user_id, title=title, body=body, data=data).total


def device_counts(db: Session, user_id: int) -> dict[str, int]:
    counts = {p: 0 for p in PLATFORMS}
    for row in db.query(PushDeviceToken).filter(PushDeviceToken.user_id == user_id).all():
        counts[row.platform if row.platform in PLATFORMS else "web"] += 1
    return counts
