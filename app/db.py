"""Database models. SQLite by default; any SQLAlchemy URL (e.g. PostgreSQL) works."""
from __future__ import annotations

import time
from typing import Iterator, Optional

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import settings


def now() -> int:
    return int(time.time())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    # Salted PBKDF2 hash of the KOReader "key" (which is md5(password)).
    key_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[int] = mapped_column(Integer, default=now)


class Progress(Base):
    """Latest known position of one document for one user (what KOReader syncs)."""

    __tablename__ = "progress"
    __table_args__ = (UniqueConstraint("user_id", "document", name="uq_progress_user_doc"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document: Mapped[str] = mapped_column(String(255))
    progress: Mapped[str] = mapped_column(Text)
    percentage: Mapped[float] = mapped_column(Float)
    device: Mapped[str] = mapped_column(String(255))
    device_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    timestamp: Mapped[int] = mapped_column(Integer)
    # Extras (not part of the official protocol).
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    authors: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    filename: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    label: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # user-chosen name
    first_seen: Mapped[int] = mapped_column(Integer, default=now)
    finished_at: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class History(Base):
    """Every accepted progress update (coalesced per device), for timelines and stats."""

    __tablename__ = "history"
    __table_args__ = (Index("ix_history_user_doc_ts", "user_id", "document", "timestamp"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document: Mapped[str] = mapped_column(String(255))
    progress: Mapped[str] = mapped_column(Text)
    percentage: Mapped[float] = mapped_column(Float)
    device: Mapped[str] = mapped_column(String(255))
    device_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    timestamp: Mapped[int] = mapped_column(Integer)
    # Percentage when this session row was opened, so a row tracks one sitting.
    start_percentage: Mapped[float] = mapped_column(Float)
    start_timestamp: Mapped[int] = mapped_column(Integer)


class AppSetting(Base):
    """Small key/value store for settings changeable at runtime (e.g. registration)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=_connect_args, pool_pre_ping=True)

if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - trivial
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_setting(db: Session, key: str, default: str) -> str:
    row = db.get(AppSetting, key)
    return row.value if row else default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    db.commit()
