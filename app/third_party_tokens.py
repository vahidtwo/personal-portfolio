"""Third-party API keys. The raw key is shown once and only its hash is stored."""

from __future__ import annotations

import hashlib
import secrets

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import ThirdPartyToken, utcnow

_PREFIX_LEN = 8


class ThirdPartyNameError(ValueError):
    """The service name is empty, too long, or already used."""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        return None
    token = header[7:].strip()
    return token or None


def find_by_token(db: Session, token: str | None) -> ThirdPartyToken | None:
    if not token:
        return None
    return db.query(ThirdPartyToken).filter(ThirdPartyToken.token_hash == hash_token(token)).one_or_none()


def normalize_name(raw: str) -> str:
    name = " ".join((raw or "").split())
    if not name or len(name) > 64 or any(ord(ch) < 32 for ch in name):
        raise ThirdPartyNameError("نام سرویس باید بین ۱ تا ۶۴ نویسه باشد.")
    return name


def _new_secret() -> tuple[str, str, str]:
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw), raw[:_PREFIX_LEN]


def create_token(db: Session, raw_name: str) -> tuple[ThirdPartyToken, str]:
    name = normalize_name(raw_name)
    if db.query(ThirdPartyToken).filter(ThirdPartyToken.name == name).first() is not None:
        raise ThirdPartyNameError("این نام قبلاً ثبت شده است.")
    raw, digest, prefix = _new_secret()
    now = utcnow()
    row = ThirdPartyToken(name=name, token_hash=digest, token_prefix=prefix, created_at=now, updated_at=now)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, raw


def rename_token(db: Session, row: ThirdPartyToken, raw_name: str) -> None:
    name = normalize_name(raw_name)
    taken = db.query(ThirdPartyToken).filter(ThirdPartyToken.name == name, ThirdPartyToken.id != row.id).first()
    if taken is not None:
        raise ThirdPartyNameError("این نام قبلاً ثبت شده است.")
    row.name = name
    row.updated_at = utcnow()
    db.commit()


def regenerate_token(db: Session, row: ThirdPartyToken) -> str:
    raw, digest, prefix = _new_secret()
    row.token_hash = digest
    row.token_prefix = prefix
    row.updated_at = utcnow()
    db.commit()
    return raw


def delete_token(db: Session, row: ThirdPartyToken) -> None:
    db.delete(row)
    db.commit()
