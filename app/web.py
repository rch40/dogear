"""JSON API behind the web dashboard (cookie sessions, separate from the KOReader protocol)."""
from __future__ import annotations

import threading
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import security
from .db import History, Progress, User, get_db, now, set_setting
from .kosync import KosyncError, create_user, delete_account, registration_open

router = APIRouter(prefix="/api")

# ---------------------------------------------------------------- login throttling
_fail_lock = threading.Lock()
_failures: dict[str, list[float]] = {}
MAX_FAILURES, WINDOW = 10, 900


def _throttled(key: str) -> bool:
    cutoff = time.monotonic() - WINDOW
    with _fail_lock:
        hits = [t for t in _failures.get(key, []) if t > cutoff]
        _failures[key] = hits
        return len(hits) >= MAX_FAILURES


def _record_failure(key: str) -> None:
    with _fail_lock:
        _failures.setdefault(key, []).append(time.monotonic())


# ---------------------------------------------------------------- dependencies


def require_csrf_header(request: Request) -> None:
    """Mutating calls must carry a custom header, which cross-site forms cannot send."""
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("x-requested-with") != "dogear":
            raise HTTPException(403, "Missing X-Requested-With header")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    uid = request.session.get("uid")
    stamp = request.session.get("kh")
    user = db.get(User, uid) if uid else None
    # Sessions die when the password changes (stamp is a slice of the stored hash).
    if user is None or stamp != user.key_hash[-16:]:
        request.session.clear()
        raise HTTPException(401, "Not logged in")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Admins only")
    return user


# ---------------------------------------------------------------- schemas


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class PasswordIn(BaseModel):
    current: str = Field(min_length=1, max_length=1024)
    new: str = Field(min_length=1, max_length=1024)


class BookPatch(BaseModel):
    label: Optional[str] = Field(default=None, max_length=500)
    finished: Optional[bool] = None


class RegistrationIn(BaseModel):
    open: bool


def _book(row: Progress) -> dict:
    return {
        "document": row.document,
        "name": row.label or row.title or row.filename or None,
        "label": row.label,
        "title": row.title,
        "authors": row.authors,
        "filename": row.filename,
        "percentage": row.percentage,
        "progress": row.progress,
        "device": row.device,
        "device_id": row.device_id,
        "timestamp": row.timestamp,
        "first_seen": row.first_seen,
        "finished_at": row.finished_at,
    }


# ---------------------------------------------------------------- auth routes


@router.post("/login", dependencies=[Depends(require_csrf_header)])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    throttle_key = f"{ip}|{body.username.lower()}"
    if _throttled(throttle_key):
        raise HTTPException(429, "Too many failed attempts; try again later")
    user = db.scalar(select(User).where(User.username == body.username))
    # Dashboard takes the real password and derives the KOReader key the same way KOReader does.
    if user is None or not security.verify_key(security.md5_hex(body.password), user.key_hash):
        _record_failure(throttle_key)
        raise HTTPException(401, "Wrong username or password")
    request.session.clear()
    request.session["uid"] = user.id
    request.session["kh"] = user.key_hash[-16:]
    return {"username": user.username, "is_admin": user.is_admin}


@router.post("/register", dependencies=[Depends(require_csrf_header)])
def register(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    if ":" in body.username:
        raise HTTPException(400, "Username can't contain ':'")
    if not registration_open(db):
        raise HTTPException(403, "Registration is closed")
    try:
        user = create_user(db, body.username, security.md5_hex(body.password))
    except KosyncError:
        raise HTTPException(409, "Username already taken")
    request.session.clear()
    request.session["uid"] = user.id
    request.session["kh"] = user.key_hash[-16:]
    return {"username": user.username, "is_admin": user.is_admin}


@router.post("/logout", dependencies=[Depends(require_csrf_header)])
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.get("/session")
def session_info(request: Request, db: Session = Depends(get_db)):
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    if user is not None and request.session.get("kh") != user.key_hash[-16:]:
        user = None
    return {
        "user": {"username": user.username, "is_admin": user.is_admin} if user else None,
        "registration_open": registration_open(db),
    }


@router.post("/password", dependencies=[Depends(require_csrf_header)])
def change_password(
    body: PasswordIn,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if not security.verify_key(security.md5_hex(body.current), user.key_hash):
        raise HTTPException(401, "Current password is wrong")
    security.forget(user.key_hash)
    user.key_hash = security.hash_key(security.md5_hex(body.new))
    db.commit()
    request.session["kh"] = user.key_hash[-16:]
    return {"updated": True}


@router.delete("/account", dependencies=[Depends(require_csrf_header)])
def delete_my_account(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    delete_account(db, user)
    request.session.clear()
    return {"deleted": True}


# ---------------------------------------------------------------- library


@router.get("/books")
def books(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Progress).where(Progress.user_id == user.id).order_by(Progress.timestamp.desc())
    ).all()
    return [_book(r) for r in rows]


@router.get("/books/{document}")
def book_detail(document: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(
        select(Progress).where(Progress.user_id == user.id, Progress.document == document)
    )
    if row is None:
        raise HTTPException(404, "No such book")
    hist = db.scalars(
        select(History)
        .where(History.user_id == user.id, History.document == document)
        .order_by(History.timestamp.desc())
        .limit(500)
    ).all()
    return {
        **_book(row),
        "history": [
            {
                "start": h.start_timestamp,
                "end": h.timestamp,
                "from": h.start_percentage,
                "to": h.percentage,
                "device": h.device,
            }
            for h in hist
        ],
    }


@router.patch("/books/{document}", dependencies=[Depends(require_csrf_header)])
def book_update(
    document: str, body: BookPatch, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    row = db.scalar(
        select(Progress).where(Progress.user_id == user.id, Progress.document == document)
    )
    if row is None:
        raise HTTPException(404, "No such book")
    if body.label is not None:
        row.label = body.label.strip() or None
    if body.finished is not None:
        row.finished_at = (row.finished_at or now()) if body.finished else None
    db.commit()
    return _book(row)


@router.delete("/books/{document}", dependencies=[Depends(require_csrf_header)])
def book_delete(document: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(delete(History).where(History.user_id == user.id, History.document == document))
    db.execute(delete(Progress).where(Progress.user_id == user.id, Progress.document == document))
    db.commit()
    return {"deleted": True}


@router.get("/stats")
def stats(user: User = Depends(current_user), db: Session = Depends(get_db)):
    since = now() - 366 * 86400
    sessions = db.execute(
        select(
            History.start_timestamp,
            History.timestamp,
            History.start_percentage,
            History.percentage,
            History.device,
            History.document,
        ).where(History.user_id == user.id, History.timestamp >= since)
    ).all()
    devices = db.execute(
        select(History.device, func.count(), func.max(History.timestamp))
        .where(History.user_id == user.id)
        .group_by(History.device)
        .order_by(func.max(History.timestamp).desc())
    ).all()
    return {
        # The browser buckets these into days in the reader's own time zone.
        "sessions": [
            {"start": s, "end": e, "from": a, "to": b, "device": d, "document": doc}
            for s, e, a, b, d, doc in sessions
        ],
        "devices": [{"device": d, "updates": n, "last_seen": t} for d, n, t in devices],
    }


@router.get("/export")
def export(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Progress).where(Progress.user_id == user.id)).all()
    hist = db.scalars(
        select(History).where(History.user_id == user.id).order_by(History.timestamp)
    ).all()
    data = {
        "exported_at": now(),
        "username": user.username,
        "books": [_book(r) for r in rows],
        "history": [
            {
                "document": h.document,
                "start": h.start_timestamp,
                "end": h.timestamp,
                "from": h.start_percentage,
                "to": h.percentage,
                "progress": h.progress,
                "device": h.device,
                "device_id": h.device_id,
            }
            for h in hist
        ],
    }
    return JSONResponse(
        data,
        headers={"Content-Disposition": f'attachment; filename="dogear-{user.username}.json"'},
    )


# ---------------------------------------------------------------- admin


@router.get("/admin/users")
def admin_list(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    counts = dict(
        db.execute(select(Progress.user_id, func.count()).group_by(Progress.user_id)).all()
    )
    last = dict(
        db.execute(select(Progress.user_id, func.max(Progress.timestamp)).group_by(Progress.user_id)).all()
    )
    users = db.scalars(select(User).order_by(User.created_at)).all()
    return {
        "registration_open": registration_open(db),
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "is_admin": u.is_admin,
                "created_at": u.created_at,
                "books": counts.get(u.id, 0),
                "last_sync": last.get(u.id),
            }
            for u in users
        ],
    }


@router.post("/admin/registration", dependencies=[Depends(require_csrf_header)])
def admin_registration(body: RegistrationIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    set_setting(db, "open_registration", "1" if body.open else "0")
    return {"registration_open": body.open}


@router.post("/admin/users", dependencies=[Depends(require_csrf_header)])
def admin_create(body: LoginIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    if ":" in body.username:
        raise HTTPException(400, "Username can't contain ':'")
    try:
        user = create_user(db, body.username, security.md5_hex(body.password), is_admin=False)
    except KosyncError:
        raise HTTPException(409, "Username already taken")
    return {"id": user.id, "username": user.username}


@router.delete("/admin/users/{user_id}", dependencies=[Depends(require_csrf_header)])
def admin_delete(user_id: int, me: User = Depends(admin_user), db: Session = Depends(get_db)):
    if user_id == me.id:
        raise HTTPException(400, "Delete your own account from Settings instead")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "No such user")
    delete_account(db, user)
    return {"deleted": True}
