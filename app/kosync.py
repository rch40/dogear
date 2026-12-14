"""The KOReader sync protocol (what the "Progress sync" plugin talks to).

Mirrors koreader-sync-server: same routes, status codes, error codes and
response bodies, so KOReader can't tell the difference.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import security
from .config import settings
from .db import History, Progress, User, get_db, get_setting, now

router = APIRouter()

ERRORS = {
    2000: (502, "Unknown server error."),
    2001: (401, "Unauthorized"),
    2002: (402, "Username is already registered."),
    2003: (403, "Invalid request"),
    2004: (403, "Field 'document' not provided."),
    2005: (402, "User registration is disabled."),
    2006: (404, "Account not found."),
    2007: (403, "Field 'document' contains characters the read route cannot serve."),
}

DOC_SERVABLE = re.compile(r"^[A-Za-z0-9_]+$")
MAX_USERNAME = 128


class KosyncError(Exception):
    def __init__(self, code: int):
        self.code = code


def error_response(code: int) -> JSONResponse:
    status, message = ERRORS[code]
    return JSONResponse({"code": code, "message": message}, status_code=status)


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise KosyncError(2003)
    if not isinstance(body, dict):
        raise KosyncError(2003)
    return body


def _valid_username(name: Any) -> bool:
    return isinstance(name, str) and 0 < len(name) <= MAX_USERNAME and ":" not in name


def _valid_key(key: Any) -> bool:
    return isinstance(key, str) and 0 < len(key) <= 256


def registration_open(db: Session) -> bool:
    default = "1" if settings.open_registration else "0"
    return get_setting(db, "open_registration", default) == "1"


def authenticate(request: Request, db: Session = Depends(get_db)) -> User:
    name = request.headers.get("x-auth-user")
    key = request.headers.get("x-auth-key")
    if not _valid_username(name) or not _valid_key(key):
        raise KosyncError(2001)
    user = db.scalar(select(User).where(User.username == name))
    if user is None or not security.verify_key(key, user.key_hash):
        raise KosyncError(2001)
    return user


def create_user(db: Session, username: str, key: str, is_admin: Optional[bool] = None) -> User:
    if db.scalar(select(User).where(User.username == username)) is not None:
        raise KosyncError(2002)
    if is_admin is None:
        # The first account on a fresh server becomes the admin.
        is_admin = db.scalar(select(User.id).limit(1)) is None
    user = User(username=username, key_hash=security.hash_key(key), is_admin=is_admin)
    db.add(user)
    db.commit()
    return user


def _to_number(value: Any) -> Optional[float]:
    """Lua tonumber(): numbers pass, numeric strings convert, anything else is nil."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _clean_meta(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value if v)
    text = str(value).strip()
    return text[:1000] or None


def record_progress(
    db: Session,
    user: User,
    document: str,
    progress: str,
    percentage: float,
    device: str,
    device_id: Optional[str],
    metadata: Optional[dict] = None,
) -> int:
    ts = now()
    row = db.scalar(
        select(Progress).where(Progress.user_id == user.id, Progress.document == document)
    )
    previous_pct = row.percentage if row else percentage
    if row is None:
        row = Progress(user_id=user.id, document=document, first_seen=ts)
        db.add(row)
    row.progress = progress
    row.percentage = percentage
    row.device = device
    row.device_id = device_id
    row.timestamp = ts
    if metadata:
        row.title = _clean_meta(metadata.get("title")) or row.title
        row.authors = _clean_meta(metadata.get("authors")) or row.authors
        row.filename = _clean_meta(metadata.get("filename")) or row.filename
    if percentage >= settings.finished_threshold and row.finished_at is None:
        row.finished_at = ts

    # History: extend the current reading session on this device, or open a new one.
    device_key = History.device_id == device_id if device_id else History.device == device
    last = db.scalar(
        select(History)
        .where(History.user_id == user.id, History.document == document, device_key)
        .order_by(History.timestamp.desc())
        .limit(1)
    )
    if last is not None and ts - last.timestamp <= settings.history_coalesce_seconds:
        last.progress = progress
        last.percentage = percentage
        last.timestamp = ts
        last.device = device
    else:
        db.add(
            History(
                user_id=user.id,
                document=document,
                progress=progress,
                percentage=percentage,
                device=device,
                device_id=device_id,
                timestamp=ts,
                start_percentage=previous_pct,
                start_timestamp=ts,
            )
        )
    db.commit()
    return ts


# --------------------------------------------------------------------------- routes


@router.get("/healthcheck")
def healthcheck():
    return {"state": "OK"}


@router.post("/users/create")
async def users_create(request: Request, db: Session = Depends(get_db)):
    body = await _json_body(request)
    username, key = body.get("username"), body.get("password")
    if not _valid_username(username) or not _valid_key(key):
        raise KosyncError(2003)
    if not registration_open(db):
        raise KosyncError(2005)
    user = create_user(db, username, key)
    return JSONResponse({"username": user.username}, status_code=201)


@router.get("/users/auth")
def users_auth(user: User = Depends(authenticate)):
    return {"authorized": "OK"}


@router.put("/users/password")
async def users_password(
    request: Request, user: User = Depends(authenticate), db: Session = Depends(get_db)
):
    body = await _json_body(request)
    key = body.get("password")
    if not _valid_key(key):
        raise KosyncError(2003)
    security.forget(user.key_hash)
    user.key_hash = security.hash_key(key)
    db.commit()
    return {"updated": True}


@router.delete("/users/me")
def users_delete(request: Request, db: Session = Depends(get_db)):
    name = request.headers.get("x-auth-user")
    key = request.headers.get("x-auth-key")
    if not _valid_username(name) or not _valid_key(key):
        raise KosyncError(2001)
    user = db.scalar(select(User).where(User.username == name))
    if user is None:
        raise KosyncError(2006)
    if not security.verify_key(key, user.key_hash):
        raise KosyncError(2001)
    delete_account(db, user)
    return {"deleted": True}


def delete_account(db: Session, user: User) -> None:
    security.forget(user.key_hash)
    db.execute(delete(History).where(History.user_id == user.id))
    db.execute(delete(Progress).where(Progress.user_id == user.id))
    db.delete(user)
    db.commit()


@router.put("/syncs/progress")
async def syncs_update(
    request: Request, user: User = Depends(authenticate), db: Session = Depends(get_db)
):
    body = await _json_body(request)
    document = body.get("document")
    if not isinstance(document, str) or not document or ":" in document:
        raise KosyncError(2004)
    if not DOC_SERVABLE.match(document) or len(document) > 255:
        raise KosyncError(2007)
    percentage = _to_number(body.get("percentage"))
    progress, device = body.get("progress"), body.get("device")
    if percentage is None or progress is None or device is None:
        raise KosyncError(2003)
    device_id = body.get("device_id")
    metadata = body.get("metadata")
    ts = record_progress(
        db,
        user,
        document,
        str(progress),
        percentage,
        str(device),
        str(device_id) if device_id is not None else None,
        metadata if isinstance(metadata, dict) else None,
    )
    return {"document": document, "timestamp": ts}


@router.get("/syncs/progress/{document}")
def syncs_get(document: str, user: User = Depends(authenticate), db: Session = Depends(get_db)):
    if not document or ":" in document:
        raise KosyncError(2004)
    row = db.scalar(
        select(Progress).where(Progress.user_id == user.id, Progress.document == document)
    )
    if row is None:
        return {}
    out: dict[str, Any] = {
        "document": document,
        "percentage": row.percentage,
        "progress": row.progress,
        "device": row.device,
        "timestamp": row.timestamp,
    }
    if row.device_id is not None:
        out["device_id"] = row.device_id
    return out
