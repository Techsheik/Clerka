"""SQLAlchemy database models & engine setup (SQLite locally, Neon/Supabase Postgres in cloud)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

DEFAULT_SQLITE_PATH = Path(__file__).resolve().parent.parent / "clerka.db"
DEFAULT_TRIAL_DAYS = int(os.getenv("CLERKA_TRIAL_DAYS", "14"))
DEFAULT_TRIAL_LIMIT = int(os.getenv("CLERKA_TRIAL_LIMIT", "150"))


class Base(DeclarativeBase):
    pass


class User(Base):
    """A market trader / shop owner identified by their WhatsApp phone number."""

    __tablename__ = "users"

    phone_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    shop_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    preferred_language: Mapped[str] = mapped_column(String(10), default="ha")
    status: Mapped[str] = mapped_column(String(24), default="trial")  # trial | active | expired | blocked
    plan: Mapped[str] = mapped_column(String(24), default="trial")  # trial | pilot | starter | pro
    monthly_limit: Mapped[int] = mapped_column(Integer, default=DEFAULT_TRIAL_LIMIT)
    plan_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc) + timedelta(days=DEFAULT_TRIAL_DAYS),
        nullable=True,
    )
    onboarding_step: Mapped[str] = mapped_column(
        String(32), default="completed"
    )  # awaiting_shop_name | completed
    pending_draft: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pending_draft_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class Transaction(Base):
    """Every logged sale, expense, or debt repayment."""

    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_phone: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.phone_number", ondelete="CASCADE"), index=True
    )
    whatsapp_message_id: Mapped[Optional[str]] = mapped_column(
        String(128), unique=True, nullable=True, index=True
    )
    bot_reply_message_id: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, index=True
    )
    intent: Mapped[str] = mapped_column(String(32), index=True)
    item: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    total_amount: Mapped[int] = mapped_column(Integer, default=0)
    amount_paid: Mapped[int] = mapped_column(Integer, default=0)
    balance_owed: Mapped[int] = mapped_column(Integer, default=0)
    customer_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    payment_method: Mapped[str] = mapped_column(String(32), default="unknown")
    language: Mapped[str] = mapped_column(String(10), default="ha")
    transcript: Mapped[str] = mapped_column(Text, default="")
    is_cancelled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


class Debt(Base):
    """Running unpaid balance (bashi) per customer for a given shop."""

    __tablename__ = "debts"
    __table_args__ = (
        UniqueConstraint("user_phone", "customer_key", name="uq_debt_user_customer"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_phone: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.phone_number", ondelete="CASCADE"), index=True
    )
    customer_name: Mapped[str] = mapped_column(String(120))
    customer_key: Mapped[str] = mapped_column(String(120), index=True)
    customer_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    balance: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


def get_database_url(database_url: Optional[str] = None) -> str:
    url = database_url or os.getenv("DATABASE_URL", "").strip()
    if not url:
        return f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
    # Normalize Neon / Supabase / Render / Railway URLs to use psycopg v3 driver cleanly.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgres://")
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def _ensure_user_columns(engine: Engine) -> None:
    """Safely add Phase 4 user management columns to pre-existing users tables without data loss."""
    inspector = inspect(engine)
    if "users" not in inspector.get_table_names():
        return

    existing_cols = {col["name"] for col in inspector.get_columns("users")}
    is_pg = engine.dialect.name == "postgresql"
    ts_type = "TIMESTAMPTZ" if is_pg else "DATETIME"

    desired_columns = [
        ("owner_name", "VARCHAR(120)"),
        ("status", "VARCHAR(24) DEFAULT 'trial'"),
        ("plan", "VARCHAR(24) DEFAULT 'trial'"),
        ("monthly_limit", f"INTEGER DEFAULT {DEFAULT_TRIAL_LIMIT}"),
        ("plan_expires_at", ts_type),
        ("onboarding_step", "VARCHAR(32) DEFAULT 'completed'"),
        ("pending_draft", "TEXT"),
        ("pending_draft_at", ts_type),
    ]

    missing_cols = [(name, col_def) for name, col_def in desired_columns if name not in existing_cols]
    if not missing_cols:
        return

    with engine.begin() as conn:
        for col_name, col_def in missing_cols:
            conn.execute(text(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}"))
        # Backfill NULL defaults only when migrating pre-Phase-4 rows
        conn.execute(text("UPDATE users SET status = 'trial' WHERE status IS NULL"))
        conn.execute(text("UPDATE users SET plan = 'trial' WHERE plan IS NULL"))
        conn.execute(
            text(f"UPDATE users SET monthly_limit = {DEFAULT_TRIAL_LIMIT} WHERE monthly_limit IS NULL")
        )
        conn.execute(
            text("UPDATE users SET onboarding_step = 'completed' WHERE onboarding_step IS NULL")
        )


def _ensure_transaction_columns(engine: Engine) -> None:
    """Safely add bot_reply_message_id to pre-existing transactions tables for swipe-to-reply undo/edit."""
    inspector = inspect(engine)
    if "transactions" not in inspector.get_table_names():
        return
    existing_cols = {col["name"] for col in inspector.get_columns("transactions")}
    if "bot_reply_message_id" not in existing_cols:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE transactions ADD COLUMN bot_reply_message_id VARCHAR(128)"))


def init_db(database_url: Optional[str] = None) -> tuple[Engine, sessionmaker[Session]]:
    """Create SQLAlchemy engine, ensure tables & columns exist, and return (engine, SessionLocal)."""
    url = get_database_url(database_url)
    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {"connect_timeout": 15}
    engine_kwargs: dict = {"connect_args": connect_args, "pool_pre_ping": True}
    if not is_sqlite:
        engine_kwargs["pool_recycle"] = 240
    engine = create_engine(url, **engine_kwargs)
    Base.metadata.create_all(bind=engine)
    _ensure_user_columns(engine)
    _ensure_transaction_columns(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return engine, session_factory
