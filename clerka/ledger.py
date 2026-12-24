"""Core Clerka Phase 3 bookkeeping operations: log, undo, daily summary, and debtor list."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from clerka.db import Debt, Transaction, User, init_db
from clerka.schema import LedgerEntry

# Nigerian Standard Time (West Africa Time, UTC+1)
WAT = timezone(timedelta(hours=1))


def normalize_customer_key(name: str) -> str:
    """Normalize customer names so 'Malam Bala' and 'malam  bala' map to the same debtor."""
    return " ".join(name.strip().lower().split())


@dataclass
class RecordResult:
    transaction: Transaction
    today_sales_total: int = 0
    today_expenses_total: int = 0
    customer_remaining_debt: Optional[int] = None
    already_processed: bool = False


@dataclass
class UndoResult:
    cancelled: Optional[Transaction]
    customer_remaining_debt: Optional[int] = None


@dataclass
class DailySummary:
    date_label: str
    sales_count: int
    total_sales: int
    cash_from_sales: int
    new_bashi: int
    debt_collected: int
    expenses_count: int
    total_expenses: int

    @property
    def net_cash_in_hand(self) -> int:
        return self.cash_from_sales + self.debt_collected - self.total_expenses


@dataclass
class DebtorItem:
    id: int
    customer_name: str
    balance: int
    customer_phone: Optional[str] = None


class ClerkaLedger:
    """Persistent ledger service backed by SQLite locally or PostgreSQL (Supabase) in production."""

    def __init__(self, database_url: Optional[str] = None) -> None:
        self.engine, self.session_factory = init_db(database_url)

    def _get_or_create_user(self, session: Session, phone: str, language: Optional[str] = None) -> User:
        user = session.get(User, phone)
        if user is None:
            pref = "ha" if (language in ("ha", "mixed", None)) else "en"
            user = User(phone_number=phone, preferred_language=pref)
            session.add(user)
            session.flush()
        elif language in ("ha", "mixed", "en", "pcm"):
            user.preferred_language = "ha" if language in ("ha", "mixed") else "en"
        return user

    def get_user_language(self, phone: str) -> str:
        with self.session_factory() as session:
            user = session.get(User, phone)
            return user.preferred_language if user else "ha"

    def is_message_processed(self, message_id: str) -> bool:
        with self.session_factory() as session:
            stmt = select(Transaction.id).where(Transaction.whatsapp_message_id == message_id)
            return session.execute(stmt).scalar_one_or_none() is not None

    def _adjust_debt(
        self,
        session: Session,
        user_phone: str,
        customer_name: str,
        delta: int,
    ) -> int:
        """Add (positive delta) or subtract (negative delta) from a customer's running bashi."""
        key = normalize_customer_key(customer_name)
        stmt = select(Debt).where(Debt.user_phone == user_phone, Debt.customer_key == key)
        debt = session.execute(stmt).scalar_one_or_none()

        if debt is None:
            new_balance = max(0, delta)
            debt = Debt(
                user_phone=user_phone,
                customer_name=customer_name.strip(),
                customer_key=key,
                balance=new_balance,
                updated_at=datetime.now(timezone.utc),
            )
            session.add(debt)
            session.flush()
            return debt.balance

        debt.balance = max(0, debt.balance + delta)
        debt.updated_at = datetime.now(timezone.utc)
        session.flush()
        return debt.balance

    def _today_utc_window(self, now_wat: Optional[datetime] = None) -> tuple[datetime, datetime, str]:
        current = now_wat or datetime.now(WAT)
        start_wat = current.replace(hour=0, minute=0, second=0, microsecond=0)
        end_wat = start_wat + timedelta(days=1)
        return (
            start_wat.astimezone(timezone.utc),
            end_wat.astimezone(timezone.utc),
            start_wat.strftime("%d %b %Y"),
        )

    def _compute_today_totals(self, session: Session, user_phone: str) -> tuple[int, int]:
        start_utc, end_utc, _ = self._today_utc_window()
        stmt = select(Transaction).where(
            Transaction.user_phone == user_phone,
            Transaction.is_cancelled == False,  # noqa: E712
            Transaction.created_at >= start_utc,
            Transaction.created_at < end_utc,
        )
        rows = session.execute(stmt).scalars().all()
        sales_total = sum(r.total_amount for r in rows if r.intent == "sale")
        expenses_total = sum(r.total_amount for r in rows if r.intent == "expense")
        return sales_total, expenses_total

    def record_entry(
        self,
        user_phone: str,
        entry: LedgerEntry,
        whatsapp_message_id: Optional[str] = None,
    ) -> RecordResult:
        """Persist a sale, expense, or debt_payment and update customer bashi atomically."""
        with self.session_factory() as session:
            if whatsapp_message_id:
                existing = session.execute(
                    select(Transaction).where(
                        Transaction.whatsapp_message_id == whatsapp_message_id
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    sales_total, expenses_total = self._compute_today_totals(session, user_phone)
                    return RecordResult(
                        transaction=existing,
                        today_sales_total=sales_total,
                        today_expenses_total=expenses_total,
                        already_processed=True,
                    )

            self._get_or_create_user(session, user_phone, entry.language)

            tx = Transaction(
                user_phone=user_phone,
                whatsapp_message_id=whatsapp_message_id,
                intent=entry.intent,
                item=entry.item,
                quantity=entry.quantity,
                unit=entry.unit,
                total_amount=entry.total_amount,
                amount_paid=entry.amount_paid,
                balance_owed=entry.balance_owed,
                customer_name=entry.customer_name.strip() if entry.customer_name else None,
                payment_method=entry.payment_method,
                language=entry.language,
                transcript=entry.transcript,
                created_at=datetime.now(timezone.utc),
            )
            session.add(tx)
            session.flush()

            remaining_debt: Optional[int] = None
            if entry.intent == "sale" and entry.balance_owed > 0:
                debtor_name = entry.customer_name or "Unknown Customer"
                remaining_debt = self._adjust_debt(
                    session, user_phone, debtor_name, +entry.balance_owed
                )
            elif entry.intent == "debt_payment" and entry.amount_paid > 0 and entry.customer_name:
                remaining_debt = self._adjust_debt(
                    session, user_phone, entry.customer_name, -entry.amount_paid
                )

            sales_total, expenses_total = self._compute_today_totals(session, user_phone)
            session.commit()

            return RecordResult(
                transaction=tx,
                today_sales_total=sales_total,
                today_expenses_total=expenses_total,
                customer_remaining_debt=remaining_debt,
            )

    def undo_last(self, user_phone: str) -> UndoResult:
        """Cancel the trader's most recent active transaction and roll back any debt change."""
        with self.session_factory() as session:
            stmt = (
                select(Transaction)
                .where(
                    Transaction.user_phone == user_phone,
                    Transaction.is_cancelled == False,  # noqa: E712
                )
                .order_by(desc(Transaction.id))
                .limit(1)
            )
            tx = session.execute(stmt).scalar_one_or_none()
            if tx is None:
                return UndoResult(cancelled=None)

            tx.is_cancelled = True
            remaining_debt: Optional[int] = None

            if tx.intent == "sale" and tx.balance_owed > 0:
                debtor_name = tx.customer_name or "Unknown Customer"
                remaining_debt = self._adjust_debt(
                    session, user_phone, debtor_name, -tx.balance_owed
                )
            elif tx.intent == "debt_payment" and tx.amount_paid > 0 and tx.customer_name:
                remaining_debt = self._adjust_debt(
                    session, user_phone, tx.customer_name, +tx.amount_paid
                )

            session.commit()
            return UndoResult(cancelled=tx, customer_remaining_debt=remaining_debt)

    def get_daily_summary(
        self, user_phone: str, now_wat: Optional[datetime] = None
    ) -> DailySummary:
        """Aggregate today's (WAT UTC+1) sales, expenses, cash collected, and new bashi."""
        with self.session_factory() as session:
            start_utc, end_utc, date_label = self._today_utc_window(now_wat)
            stmt = select(Transaction).where(
                Transaction.user_phone == user_phone,
                Transaction.is_cancelled == False,  # noqa: E712
                Transaction.created_at >= start_utc,
                Transaction.created_at < end_utc,
            )
            rows = session.execute(stmt).scalars().all()

            sales = [r for r in rows if r.intent == "sale"]
            expenses = [r for r in rows if r.intent == "expense"]
            repayments = [r for r in rows if r.intent == "debt_payment"]

            return DailySummary(
                date_label=date_label,
                sales_count=len(sales),
                total_sales=sum(r.total_amount for r in sales),
                cash_from_sales=sum(r.amount_paid for r in sales),
                new_bashi=sum(r.balance_owed for r in sales),
                debt_collected=sum(r.amount_paid for r in repayments),
                expenses_count=len(expenses),
                total_expenses=sum(r.total_amount for r in expenses),
            )

    def get_debtors(self, user_phone: str) -> list[DebtorItem]:
        """Return all customers who currently owe money (balance > 0), highest debt first."""
        with self.session_factory() as session:
            stmt = (
                select(Debt)
                .where(Debt.user_phone == user_phone, Debt.balance > 0)
                .order_by(desc(Debt.balance))
            )
            rows = session.execute(stmt).scalars().all()
            return [
                DebtorItem(
                    id=row.id,
                    customer_name=row.customer_name,
                    balance=row.balance,
                    customer_phone=row.customer_phone,
                )
                for row in rows
            ]

    def get_debt_by_id(self, debt_id: int) -> Optional[tuple[DebtorItem, str]]:
        """Look up a debt row by ID along with the shop owner's preferred language."""
        with self.session_factory() as session:
            row = session.get(Debt, debt_id)
            if row is None or row.balance <= 0:
                return None
            user = session.get(User, row.user_phone)
            lang = user.preferred_language if user else "ha"
            return (
                DebtorItem(
                    id=row.id,
                    customer_name=row.customer_name,
                    balance=row.balance,
                    customer_phone=row.customer_phone,
                ),
                lang,
            )

    def get_admin_stats(self) -> dict:
        """Return active shop counts, monthly log usage, and total Naira volume tracked."""
        now_wat = datetime.now(WAT)
        month_start_utc = now_wat.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        ).astimezone(timezone.utc)

        with self.session_factory() as session:
            users = session.execute(select(User)).scalars().all()
            active_txs = (
                session.execute(
                    select(Transaction).where(Transaction.is_cancelled == False)  # noqa: E712
                )
                .scalars()
                .all()
            )
            active_debts = (
                session.execute(select(Debt).where(Debt.balance > 0)).scalars().all()
            )

            per_shop: dict[str, dict] = {
                u.phone_number: {
                    "phone": u.phone_number,
                    "language": u.preferred_language,
                    "logs_this_month": 0,
                    "total_logs": 0,
                    "total_sales_naira": 0,
                    "open_bashi_naira": 0,
                }
                for u in users
            }

            for tx in active_txs:
                shop = per_shop.get(tx.user_phone)
                if not shop:
                    continue
                shop["total_logs"] += 1
                tx_created = tx.created_at
                if tx_created.tzinfo is None:
                    tx_created = tx_created.replace(tzinfo=timezone.utc)
                if tx_created >= month_start_utc:
                    shop["logs_this_month"] += 1
                if tx.intent == "sale":
                    shop["total_sales_naira"] += tx.total_amount

            for debt in active_debts:
                shop = per_shop.get(debt.user_phone)
                if shop:
                    shop["open_bashi_naira"] += debt.balance

            return {
                "total_shops": len(users),
                "total_active_transactions": len(active_txs),
                "total_sales_tracked_naira": sum(s["total_sales_naira"] for s in per_shop.values()),
                "total_open_bashi_naira": sum(s["open_bashi_naira"] for s in per_shop.values()),
                "shops": list(per_shop.values()),
            }

    def get_customer_debt(
        self, user_phone: str, customer_name: str
    ) -> tuple[Optional[DebtorItem], bool]:
        """Look up a single customer's debt status. Returns (DebtorItem_or_None, has_record)."""
        key = normalize_customer_key(customer_name)
        with self.session_factory() as session:
            # Try exact normalized key first, then fuzzy substring match (e.g. 'Bala' -> 'Malam Bala').
            stmt = select(Debt).where(Debt.user_phone == user_phone, Debt.customer_key == key)
            row = session.execute(stmt).scalar_one_or_none()
            if row is None:
                all_rows = (
                    session.execute(select(Debt).where(Debt.user_phone == user_phone))
                    .scalars()
                    .all()
                )
                for candidate in all_rows:
                    if key in candidate.customer_key or candidate.customer_key in key:
                        row = candidate
                        break
            if row is None:
                return None, False
            return (
                DebtorItem(
                    id=row.id,
                    customer_name=row.customer_name,
                    balance=row.balance,
                    customer_phone=row.customer_phone,
                ),
                True,
            )
