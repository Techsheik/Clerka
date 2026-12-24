"""SQLAlchemy database models & engine setup (SQLite locally, PostgreSQL/Supabase via DATABASE_URL)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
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
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

DEFAULT_SQLITE_PATH = Path(__file__).resolve().parent.parent / "clerka.db"


class Base(DeclarativeBase):
    pass


class User(Base):
    """A market trader / shop owner identified by their WhatsApp phone number."""

    __tablename__ = "users"

    phone_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    shop_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    preferred_language: Mapped[str] = mapped_column(String(10), default="ha")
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
    # Normalize Supabase / Render / Railway URLs to use psycopg v3 driver cleanly.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgres://")
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def init_db(database_url: Optional[str] = None) -> tuple[Engine, sessionmaker[Session]]:
    """Create SQLAlchemy engine, ensure tables exist, and return (engine, SessionLocal)."""
    url = get_database_url(database_url)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return engine, session_factory
