"""Core Clerka bookkeeping, onboarding, plan gating, and admin management service."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from clerka.db import (
    DEFAULT_TRIAL_DAYS,
    DEFAULT_TRIAL_LIMIT,
    Debt,
    Transaction,
    User,
    init_db,
)
from clerka.schema import LedgerEntry

# Nigerian Standard Time (West Africa Time, UTC+1)
WAT = timezone(timedelta(hours=1))

PLAN_PRESETS: dict[str, dict] = {
    "trial": {"status": "trial", "monthly_limit": DEFAULT_TRIAL_LIMIT, "days": DEFAULT_TRIAL_DAYS},
    "pilot": {"status": "active", "monthly_limit": 1000, "days": 30},
    "starter": {"status": "active", "monthly_limit": 150, "days": 30},
    "pro": {"status": "active", "monthly_limit": 500, "days": 30},
}


_HONORIFIC_ALIASES: dict[str, str] = {
    "mallam": "malam",
    "mal": "malam",
    "mlm": "malam",
    "mallama": "malama",
    "alh": "alhaji",
    "hajia": "hajiya",
    "haj": "hajiya",
    "sheik": "sheikh",
    "ustadh": "ustaz",
    "mohammed": "muhammad",
    "muhammed": "muhammad",
    "mohd": "muhammad",
    "ibraheem": "ibrahim",
}

_HONORIFIC_WORDS: set[str] = {
    "malam",
    "malama",
    "alhaji",
    "hajiya",
    "sheikh",
    "ustaz",
    "mr",
    "mrs",
    "miss",
    "dr",
    "chief",
}


def normalize_customer_key(name: str) -> str:
    """Normalize customer names so 'Malam Bala' and 'malam  bala' map to the same debtor."""
    return " ".join(name.strip().lower().split())


def canonical_customer_name(name: str) -> str:
    """Normalize Nigerian honorifics & spelling variants (e.g. 'Mallam Haruna' -> 'malam haruna')."""
    cleaned = re.sub(r"[^\w\s]", " ", name.lower())
    tokens = [_HONORIFIC_ALIASES.get(tok, tok) for tok in cleaned.split() if tok]
    return " ".join(tokens)


def _core_customer_name(canonical_name: str) -> str:
    """Strip common honorific titles so typo matching compares the actual person's name."""
    tokens = [t for t in canonical_name.split() if t not in _HONORIFIC_WORDS]
    return " ".join(tokens) if tokens else canonical_name


def _match_debt_rows(rows: list[Debt], queried_name: str) -> tuple[list[Debt], bool]:
    """Match Debt rows against queried_name across spelling variants, substrings, and minor typos."""
    q_canon = canonical_customer_name(queried_name)
    if not q_canon:
        return [], False

    # Tier 1: Exact canonical match ('Mallam Haruna' == 'Malam Haruna', 'Alh. Garba' == 'Alhaji Garba')
    exact = [r for r in rows if canonical_customer_name(r.customer_name) == q_canon]
    if exact:
        return exact, True

    # Tier 2: Substring / core-name match ('Bala' -> 'Malam Bala', 'Haruna' -> 'Malam Haruna' & 'Haruna Yusuf')
    q_core = _core_customer_name(q_canon)
    sub = [
        r
        for r in rows
        if (q_canon in canonical_customer_name(r.customer_name))
        or (canonical_customer_name(r.customer_name) in q_canon)
        or (
            len(q_core) >= 3
            and q_core == _core_customer_name(canonical_customer_name(r.customer_name))
        )
    ]
    if sub:
        return sub, False

    # Tier 3: Minor typo / phonetic tolerance on core name (e.g. 'Mallam Harunna' -> 'Malam Haruna')
    if len(q_core) >= 4:
        scored: list[tuple[float, Debt]] = []
        for r in rows:
            c_core = _core_customer_name(canonical_customer_name(r.customer_name))
            if not c_core:
                continue
            ratio = SequenceMatcher(None, q_core, c_core).ratio()
            if ratio >= 0.84:
                scored.append((ratio, r))
        if scored:
            scored.sort(key=lambda pair: pair[0], reverse=True)
            best_ratio = scored[0][0]
            return [r for ratio, r in scored if best_ratio - ratio <= 0.05], False

    return [], False


def normalize_phone(phone: str) -> str:
    """Keep digits only for WhatsApp phone numbers (e.g. +234 708... -> 234708...)."""
    return "".join(ch for ch in phone.strip() if ch.isdigit())


@dataclass
class AccessDecision:
    allowed: bool
    reason: Optional[str] = None  # None | blocked | invite_only | expired | limit_reached
    user: Optional[User] = None
    logs_this_month: int = 0
    monthly_limit: int = DEFAULT_TRIAL_LIMIT


@dataclass
class RecordResult:
    transaction: Transaction
    today_sales_total: int = 0
    today_expenses_total: int = 0
    customer_remaining_debt: Optional[int] = None
    matched_customer_name: Optional[str] = None
    already_processed: bool = False
    possible_duplicate_seconds: Optional[int] = None


@dataclass
class UndoResult:
    cancelled: Optional[Transaction]
    customer_remaining_debt: Optional[int] = None
    cancelled_batch: list[Transaction] = field(default_factory=list)
    today_sales_total: Optional[int] = None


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
    cash_collected: int = 0
    transfer_pos_collected: int = 0
    timeframe: str = "today"
    shop_name: Optional[str] = None
    items: list[dict] = field(default_factory=list)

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
    """Persistent ledger, onboarding, and access-gating service."""

    def __init__(self, database_url: Optional[str] = None) -> None:
        self.engine, self.session_factory = init_db(database_url)

    def _month_start_utc(self) -> datetime:
        now_wat = datetime.now(WAT)
        return now_wat.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(
            timezone.utc
        )

    def _count_logs_this_month(self, session: Session, user_phone: str) -> int:
        month_start = self._month_start_utc()
        rows = (
            session.execute(
                select(Transaction.created_at).where(
                    Transaction.user_phone == user_phone,
                    Transaction.is_cancelled == False,  # noqa: E712
                )
            )
            .scalars()
            .all()
        )
        count = 0
        for dt in rows:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt >= month_start:
                count += 1
        return count

    def _normalize_lang(self, language: Optional[str]) -> str:
        if language == "en" or language == "pcm":
            return "en"
        if language == "mixed":
            return "mixed"
        return "ha"

    def _get_or_create_user(
        self,
        session: Session,
        phone: str,
        language: Optional[str] = None,
        owner_name: Optional[str] = None,
        onboarding_step: str = "completed",
    ) -> tuple[User, bool]:
        """Return (user, created_new)."""
        user = session.get(User, phone)
        if user is None:
            pref = self._normalize_lang(language)
            user = User(
                phone_number=phone,
                owner_name=owner_name.strip() if owner_name else None,
                preferred_language=pref,
                status="trial",
                plan="trial",
                monthly_limit=DEFAULT_TRIAL_LIMIT,
                plan_expires_at=datetime.now(timezone.utc) + timedelta(days=DEFAULT_TRIAL_DAYS),
                onboarding_step=onboarding_step,
            )
            session.add(user)
            session.flush()
            return user, True

        if owner_name and not user.owner_name:
            user.owner_name = owner_name.strip()
        if language in ("ha", "en", "pcm", "mixed"):
            user.preferred_language = self._normalize_lang(language)
        return user, False

    def get_user(self, phone: str) -> Optional[User]:
        with self.session_factory() as session:
            return session.get(User, phone)

    def get_user_language(self, phone: str) -> str:
        with self.session_factory() as session:
            user = session.get(User, phone)
            return user.preferred_language if user else "ha"

    def touch_user_onboarding(
        self,
        phone: str,
        owner_name: Optional[str] = None,
        language: Optional[str] = None,
        ask_shop_name_if_new: bool = False,
    ) -> tuple[User, bool]:
        """Ensure user exists, capture WhatsApp profile name, and set onboarding step if needed."""
        with self.session_factory() as session:
            step = "awaiting_shop_name" if ask_shop_name_if_new else "completed"
            user, created = self._get_or_create_user(
                session,
                phone,
                language=language,
                owner_name=owner_name,
                onboarding_step=step,
            )
            if ask_shop_name_if_new and not user.shop_name:
                user.onboarding_step = "awaiting_shop_name"
            session.commit()
            return user, created

    def complete_shop_onboarding(
        self, phone: str, shop_name: str, owner_name: Optional[str] = None
    ) -> User:
        """Save the trader's shop name and mark WhatsApp onboarding complete."""
        with self.session_factory() as session:
            user, _ = self._get_or_create_user(session, phone, owner_name=owner_name)
            user.shop_name = shop_name.strip()[:120]
            user.onboarding_step = "completed"
            session.commit()
            return user

    def set_pending_draft(self, phone: str, draft_text: Optional[str]) -> None:
        """Save or clear a short incomplete message awaiting a follow-up price/detail."""
        with self.session_factory() as session:
            user = session.get(User, phone)
            if user is None:
                return
            user.pending_draft = draft_text.strip()[:500] if draft_text else None
            user.pending_draft_at = datetime.now(timezone.utc) if draft_text else None
            session.commit()

    def get_active_pending_draft(self, phone: str, max_age_minutes: int = 10) -> Optional[str]:
        """Return the trader's pending incomplete draft if saved within max_age_minutes (default 10m)."""
        with self.session_factory() as session:
            user = session.get(User, phone)
            if user is None or not user.pending_draft or not user.pending_draft_at:
                return None
            saved_at = user.pending_draft_at
            if saved_at.tzinfo is None:
                saved_at = saved_at.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - saved_at > timedelta(minutes=max_age_minutes):
                user.pending_draft = None
                user.pending_draft_at = None
                session.commit()
                return None
            return user.pending_draft

    def get_last_transaction(self, user_phone: str) -> Optional[Transaction]:
        """Return the trader's most recent active (non-cancelled) transaction."""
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
            return session.execute(stmt).scalar_one_or_none()

    def check_user_access(
        self,
        phone: str,
        owner_name: Optional[str] = None,
        check_monthly_limit: bool = False,
    ) -> AccessDecision:
        """Check whether a trader is authorized to use Clerka (trial/active/pilot vs blocked/expired)."""
        invite_only = os.getenv("CLERKA_INVITE_ONLY", "false").strip().lower() == "true"

        with self.session_factory() as session:
            user = session.get(User, phone)
            if user is None:
                if invite_only:
                    return AccessDecision(allowed=False, reason="invite_only")
                user, _ = self._get_or_create_user(
                    session, phone, owner_name=owner_name, onboarding_step="completed"
                )
                session.commit()
            elif owner_name and not user.owner_name:
                user.owner_name = owner_name.strip()
                session.commit()

            if user.status == "blocked":
                return AccessDecision(allowed=False, reason="blocked", user=user)

            now_utc = datetime.now(timezone.utc)
            if user.status == "expired":
                return AccessDecision(allowed=False, reason="expired", user=user)

            if user.plan_expires_at is not None and user.plan != "pilot":
                exp = user.plan_expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if now_utc > exp:
                    user.status = "expired"
                    session.commit()
                    return AccessDecision(allowed=False, reason="expired", user=user)

            logs_used = self._count_logs_this_month(session, phone)
            limit = user.monthly_limit or DEFAULT_TRIAL_LIMIT
            if check_monthly_limit and logs_used >= limit:
                return AccessDecision(
                    allowed=False,
                    reason="limit_reached",
                    user=user,
                    logs_this_month=logs_used,
                    monthly_limit=limit,
                )

            return AccessDecision(
                allowed=True,
                user=user,
                logs_this_month=logs_used,
                monthly_limit=limit,
            )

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
    ) -> tuple[int, str]:
        """Add or subtract from a customer's running bashi with smart fuzzy matching on repayments."""
        key = normalize_customer_key(customer_name)
        stmt = select(Debt).where(Debt.user_phone == user_phone, Debt.customer_key == key)
        debt = session.execute(stmt).scalar_one_or_none()

        # Smart matching across Nigerian honorifics ('Mallam'=='Malam'), partial names, and minor typos
        if debt is None:
            candidates = (
                session.execute(select(Debt).where(Debt.user_phone == user_phone))
                .scalars()
                .all()
            )
            active_candidates = [c for c in candidates if c.balance > 0]
            active_matches, _ = _match_debt_rows(active_candidates, customer_name)
            if len(active_matches) == 1:
                debt = active_matches[0]
            else:
                all_matches, is_exact = _match_debt_rows(candidates, customer_name)
                if len(all_matches) == 1 and (is_exact or delta < 0):
                    debt = all_matches[0]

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
            return debt.balance, debt.customer_name

        debt.balance = max(0, debt.balance + delta)
        debt.updated_at = datetime.now(timezone.utc)
        session.flush()
        return debt.balance, debt.customer_name

    def _period_utc_window(
        self, timeframe: str = "today", now_wat: Optional[datetime] = None
    ) -> tuple[datetime, datetime, str]:
        current = now_wat or datetime.now(WAT)
        today_start = current.replace(hour=0, minute=0, second=0, microsecond=0)

        if timeframe == "yesterday":
            start_wat = today_start - timedelta(days=1)
            end_wat = today_start
            label = start_wat.strftime("%d %b %Y")
        elif timeframe == "this_week":
            start_wat = today_start - timedelta(days=today_start.weekday())
            end_wat = start_wat + timedelta(days=7)
            end_inclusive = end_wat - timedelta(days=1)
            label = f"{start_wat.strftime('%d %b')} – {end_inclusive.strftime('%d %b %Y')}"
        elif timeframe == "this_month":
            start_wat = today_start.replace(day=1)
            if start_wat.month == 12:
                end_wat = start_wat.replace(year=start_wat.year + 1, month=1)
            else:
                end_wat = start_wat.replace(month=start_wat.month + 1)
            label = start_wat.strftime("%B %Y")
        else:
            start_wat = today_start
            end_wat = today_start + timedelta(days=1)
            label = start_wat.strftime("%d %b %Y")

        return start_wat.astimezone(timezone.utc), end_wat.astimezone(timezone.utc), label

    def _today_utc_window(
        self, now_wat: Optional[datetime] = None
    ) -> tuple[datetime, datetime, str]:
        return self._period_utc_window("today", now_wat=now_wat)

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
        owner_name: Optional[str] = None,
        created_at_override: Optional[datetime] = None,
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

            user, _ = self._get_or_create_user(
                session, user_phone, language=entry.language, owner_name=owner_name
            )
            if user.onboarding_step == "awaiting_shop_name":
                user.onboarding_step = "completed"

            # 3-minute soft duplicate check (before inserting the new row, active entries only)
            now_utc = datetime.now(timezone.utc)
            dup_cutoff = now_utc - timedelta(minutes=3)
            recent_rows = (
                session.execute(
                    select(Transaction)
                    .where(
                        Transaction.user_phone == user_phone,
                        Transaction.is_cancelled == False,  # noqa: E712
                        Transaction.intent == entry.intent,
                        Transaction.total_amount == entry.total_amount,
                        Transaction.amount_paid == entry.amount_paid,
                        Transaction.balance_owed == entry.balance_owed,
                        Transaction.created_at >= dup_cutoff,
                    )
                    .order_by(desc(Transaction.id))
                )
                .scalars()
                .all()
            )
            entry_item_norm = (entry.item or "").strip().lower()
            entry_cust_canon = canonical_customer_name(entry.customer_name or "")
            possible_dup_seconds: Optional[int] = None
            for prev in recent_rows:
                prev_item_norm = (prev.item or "").strip().lower()
                prev_cust_canon = canonical_customer_name(prev.customer_name or "")
                if prev_item_norm == entry_item_norm and prev_cust_canon == entry_cust_canon:
                    prev_dt = prev.created_at
                    if prev_dt.tzinfo is None:
                        prev_dt = prev_dt.replace(tzinfo=timezone.utc)
                    elapsed = int((now_utc - prev_dt).total_seconds())
                    if 0 <= elapsed <= 180:
                        possible_dup_seconds = max(1, elapsed)
                        break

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
                payment_method=entry.effective_payment_channel,
                language=entry.language,
                transcript=entry.transcript,
                created_at=created_at_override or now_utc,
            )
            session.add(tx)
            session.flush()

            remaining_debt: Optional[int] = None
            matched_name: Optional[str] = tx.customer_name
            if entry.intent == "sale" and entry.balance_owed > 0:
                debtor_name = entry.customer_name or "Unknown Customer"
                remaining_debt, matched_name = self._adjust_debt(
                    session, user_phone, debtor_name, +entry.balance_owed
                )
                tx.customer_name = matched_name
            elif entry.intent == "debt_payment" and entry.amount_paid > 0 and entry.customer_name:
                remaining_debt, matched_name = self._adjust_debt(
                    session, user_phone, entry.customer_name, -entry.amount_paid
                )
                tx.customer_name = matched_name

            sales_total, expenses_total = self._compute_today_totals(session, user_phone)
            session.commit()

            return RecordResult(
                transaction=tx,
                today_sales_total=sales_total,
                today_expenses_total=expenses_total,
                customer_remaining_debt=remaining_debt,
                matched_customer_name=matched_name,
                possible_duplicate_seconds=possible_dup_seconds,
            )

    def undo_last(self, user_phone: str, batch: bool = True) -> UndoResult:
        """Cancel the trader's most recent active entry (or all entries from the same message when batch=True)."""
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

            to_cancel: list[Transaction] = [tx]
            if batch and tx.whatsapp_message_id:
                base_msg_id = tx.whatsapp_message_id.split("#", 1)[0]
                siblings = (
                    session.execute(
                        select(Transaction)
                        .where(
                            Transaction.user_phone == user_phone,
                            Transaction.is_cancelled == False,  # noqa: E712
                            (Transaction.whatsapp_message_id == base_msg_id)
                            | (Transaction.whatsapp_message_id.like(f"{base_msg_id}#%")),
                        )
                        .order_by(Transaction.id)
                    )
                    .scalars()
                    .all()
                )
                if siblings:
                    to_cancel = list(siblings)

            remaining_debt: Optional[int] = None
            for item in to_cancel:
                item.is_cancelled = True
                if item.intent == "sale" and item.balance_owed > 0:
                    debtor_name = item.customer_name or "Unknown Customer"
                    remaining_debt, _ = self._adjust_debt(
                        session, user_phone, debtor_name, -item.balance_owed
                    )
                elif item.intent == "debt_payment" and item.amount_paid > 0 and item.customer_name:
                    remaining_debt, _ = self._adjust_debt(
                        session, user_phone, item.customer_name, +item.amount_paid
                    )

            session.flush()
            sales_total, _ = self._compute_today_totals(session, user_phone)
            session.commit()
            return UndoResult(
                cancelled=to_cancel[-1],
                customer_remaining_debt=remaining_debt,
                cancelled_batch=to_cancel,
                today_sales_total=sales_total,
            )

    def undo_specific(
        self,
        user_phone: str,
        target_index: Optional[int] = None,
        target_item: Optional[str] = None,
        target_customer: Optional[str] = None,
    ) -> UndoResult:
        """Cancel ONE specific entry by 1-based batch index (e.g. 'Undo 2') or item/customer name ('Undo Maggi')."""
        with self.session_factory() as session:
            target: Optional[Transaction] = None

            if target_index is not None and target_index >= 1:
                latest = (
                    session.execute(
                        select(Transaction)
                        .where(
                            Transaction.user_phone == user_phone,
                            Transaction.is_cancelled == False,  # noqa: E712
                        )
                        .order_by(desc(Transaction.id))
                        .limit(1)
                    )
                    .scalar_one_or_none()
                )
                if latest is not None:
                    if latest.whatsapp_message_id:
                        base_msg_id = latest.whatsapp_message_id.split("#", 1)[0]
                        batch_rows = (
                            session.execute(
                                select(Transaction)
                                .where(
                                    Transaction.user_phone == user_phone,
                                    Transaction.is_cancelled == False,  # noqa: E712
                                    (Transaction.whatsapp_message_id == base_msg_id)
                                    | (Transaction.whatsapp_message_id.like(f"{base_msg_id}#%")),
                                )
                                .order_by(Transaction.id)
                            )
                            .scalars()
                            .all()
                        )
                    else:
                        batch_rows = [latest]
                    if 1 <= target_index <= len(batch_rows):
                        target = batch_rows[target_index - 1]

            elif target_item or target_customer:
                recent_rows = (
                    session.execute(
                        select(Transaction)
                        .where(
                            Transaction.user_phone == user_phone,
                            Transaction.is_cancelled == False,  # noqa: E712
                        )
                        .order_by(desc(Transaction.id))
                        .limit(20)
                    )
                    .scalars()
                    .all()
                )
                item_q = " ".join((target_item or "").strip().lower().split())
                cust_q = canonical_customer_name(target_customer or "")
                for row in recent_rows:
                    row_item = " ".join((row.item or "").strip().lower().split())
                    row_cust = canonical_customer_name(row.customer_name or "")
                    item_ok = (
                        not item_q
                        or (row_item and (item_q in row_item or row_item in item_q))
                        or (not cust_q and row_cust and (canonical_customer_name(item_q) in row_cust or row_cust in canonical_customer_name(item_q)))
                    )
                    cust_ok = (
                        not cust_q
                        or (row_cust and (cust_q in row_cust or row_cust in cust_q))
                    )
                    if item_ok and cust_ok:
                        target = row
                        break

            if target is None:
                return UndoResult(cancelled=None)

            target.is_cancelled = True
            remaining_debt: Optional[int] = None
            if target.intent == "sale" and target.balance_owed > 0:
                debtor_name = target.customer_name or "Unknown Customer"
                remaining_debt, _ = self._adjust_debt(
                    session, user_phone, debtor_name, -target.balance_owed
                )
            elif target.intent == "debt_payment" and target.amount_paid > 0 and target.customer_name:
                remaining_debt, _ = self._adjust_debt(
                    session, user_phone, target.customer_name, +target.amount_paid
                )

            session.flush()
            sales_total, _ = self._compute_today_totals(session, user_phone)
            session.commit()
            return UndoResult(
                cancelled=target,
                customer_remaining_debt=remaining_debt,
                cancelled_batch=[target],
                today_sales_total=sales_total,
            )

    def attach_bot_reply_id(
        self, user_phone: str, source_message_id: str, bot_reply_message_id: str
    ) -> None:
        """Link Clerka's outgoing WhatsApp receipt ID to the logged transaction(s) for swipe-to-reply."""
        if not source_message_id or not bot_reply_message_id:
            return
        base_id = source_message_id.split("#", 1)[0]
        with self.session_factory() as session:
            rows = (
                session.execute(
                    select(Transaction).where(
                        Transaction.user_phone == user_phone,
                        (Transaction.whatsapp_message_id == base_id)
                        | (Transaction.whatsapp_message_id.like(f"{base_id}#%")),
                    )
                )
                .scalars()
                .all()
            )
            for row in rows:
                row.bot_reply_message_id = bot_reply_message_id
            session.commit()

    def find_transactions_by_context_id(
        self,
        user_phone: str,
        context_message_id: str,
        include_cancelled: bool = False,
    ) -> list[Transaction]:
        """Find transaction(s) linked to a swiped WhatsApp bubble (either trader's message OR Clerka's receipt)."""
        if not context_message_id:
            return []
        base_id = context_message_id.split("#", 1)[0]
        with self.session_factory() as session:
            conditions = [
                Transaction.user_phone == user_phone,
                (Transaction.whatsapp_message_id == base_id)
                | (Transaction.whatsapp_message_id.like(f"{base_id}#%"))
                | (Transaction.bot_reply_message_id == context_message_id),
            ]
            if not include_cancelled:
                conditions.append(Transaction.is_cancelled == False)  # noqa: E712
            rows = (
                session.execute(select(Transaction).where(*conditions).order_by(Transaction.id))
                .scalars()
                .all()
            )
            return list(rows)

    def undo_transaction_by_id(self, user_phone: str, tx_id: int) -> UndoResult:
        """Cancel one exact active transaction by primary key and roll back any debt change."""
        with self.session_factory() as session:
            tx = session.get(Transaction, tx_id)
            if tx is None or tx.user_phone != user_phone or tx.is_cancelled:
                return UndoResult(cancelled=None)

            tx.is_cancelled = True
            remaining_debt: Optional[int] = None
            if tx.intent == "sale" and tx.balance_owed > 0:
                debtor_name = tx.customer_name or "Unknown Customer"
                remaining_debt, _ = self._adjust_debt(
                    session, user_phone, debtor_name, -tx.balance_owed
                )
            elif tx.intent == "debt_payment" and tx.amount_paid > 0 and tx.customer_name:
                remaining_debt, _ = self._adjust_debt(
                    session, user_phone, tx.customer_name, +tx.amount_paid
                )

            session.flush()
            sales_total, _ = self._compute_today_totals(session, user_phone)
            session.commit()
            return UndoResult(
                cancelled=tx,
                customer_remaining_debt=remaining_debt,
                cancelled_batch=[tx],
                today_sales_total=sales_total,
            )

    def undo_by_context(
        self,
        user_phone: str,
        context_message_id: str,
        target_index: Optional[int] = None,
        target_item: Optional[str] = None,
        target_customer: Optional[str] = None,
    ) -> tuple[UndoResult, str]:
        """Cancel transaction(s) belonging to a swiped WhatsApp message. Returns (UndoResult, status)."""
        if not context_message_id:
            return UndoResult(cancelled=None), "not_found"
        base_id = context_message_id.split("#", 1)[0]
        with self.session_factory() as session:
            all_rows = (
                session.execute(
                    select(Transaction)
                    .where(
                        Transaction.user_phone == user_phone,
                        (Transaction.whatsapp_message_id == base_id)
                        | (Transaction.whatsapp_message_id.like(f"{base_id}#%"))
                        | (Transaction.bot_reply_message_id == context_message_id),
                    )
                    .order_by(Transaction.id)
                )
                .scalars()
                .all()
            )
            if not all_rows:
                return UndoResult(cancelled=None), "not_found"

            active_rows = [r for r in all_rows if not r.is_cancelled]
            if not active_rows:
                return UndoResult(cancelled=None), "already_cancelled"

            to_cancel: list[Transaction] = []
            if target_index is not None and target_index >= 1:
                if 1 <= target_index <= len(all_rows):
                    chosen = all_rows[target_index - 1]
                    if chosen.is_cancelled:
                        return UndoResult(cancelled=None), "already_cancelled"
                    to_cancel = [chosen]
                else:
                    return UndoResult(cancelled=None), "target_not_in_batch"
            elif target_item or target_customer:
                item_q = " ".join((target_item or "").strip().lower().split())
                cust_q = canonical_customer_name(target_customer or "")
                for row in active_rows:
                    row_item = " ".join((row.item or "").strip().lower().split())
                    row_cust = canonical_customer_name(row.customer_name or "")
                    item_ok = (
                        not item_q
                        or (row_item and (item_q in row_item or row_item in item_q))
                        or (
                            not cust_q
                            and row_cust
                            and (
                                canonical_customer_name(item_q) in row_cust
                                or row_cust in canonical_customer_name(item_q)
                            )
                        )
                    )
                    cust_ok = not cust_q or (
                        row_cust and (cust_q in row_cust or row_cust in cust_q)
                    )
                    if item_ok and cust_ok:
                        to_cancel = [row]
                        break
                if not to_cancel:
                    return UndoResult(cancelled=None), "target_not_in_batch"
            else:
                to_cancel = active_rows

            remaining_debt: Optional[int] = None
            for item in to_cancel:
                item.is_cancelled = True
                if item.intent == "sale" and item.balance_owed > 0:
                    debtor_name = item.customer_name or "Unknown Customer"
                    remaining_debt, _ = self._adjust_debt(
                        session, user_phone, debtor_name, -item.balance_owed
                    )
                elif item.intent == "debt_payment" and item.amount_paid > 0 and item.customer_name:
                    remaining_debt, _ = self._adjust_debt(
                        session, user_phone, item.customer_name, +item.amount_paid
                    )

            session.flush()
            sales_total, _ = self._compute_today_totals(session, user_phone)
            session.commit()
            return (
                UndoResult(
                    cancelled=to_cancel[-1],
                    customer_remaining_debt=remaining_debt,
                    cancelled_batch=to_cancel,
                    today_sales_total=sales_total,
                ),
                "cancelled",
            )

    def get_daily_summary(
        self,
        user_phone: str,
        now_wat: Optional[datetime] = None,
        timeframe: str = "today",
    ) -> DailySummary:
        """Aggregate sales, expenses, cash vs transfer/POS, and new bashi for a WAT timeframe."""
        with self.session_factory() as session:
            user = session.get(User, user_phone)
            shop_name = user.shop_name if user else None
            start_utc, end_utc, date_label = self._period_utc_window(
                timeframe=timeframe, now_wat=now_wat
            )
            stmt = (
                select(Transaction)
                .where(
                    Transaction.user_phone == user_phone,
                    Transaction.is_cancelled == False,  # noqa: E712
                    Transaction.created_at >= start_utc,
                    Transaction.created_at < end_utc,
                )
                .order_by(Transaction.id)
            )
            rows = session.execute(stmt).scalars().all()

            sales = [r for r in rows if r.intent == "sale"]
            expenses = [r for r in rows if r.intent == "expense"]
            repayments = [r for r in rows if r.intent == "debt_payment"]

            inflows = sales + repayments
            transfer_pos = sum(
                r.amount_paid
                for r in inflows
                if r.payment_method in ("transfer", "pos")
            )
            cash_received = sum(
                r.amount_paid
                for r in inflows
                if r.payment_method not in ("transfer", "pos")
            )

            item_list = [
                {
                    "intent": r.intent,
                    "item": r.item,
                    "quantity": r.quantity,
                    "unit": r.unit,
                    "total_amount": r.total_amount,
                    "amount_paid": r.amount_paid,
                    "balance_owed": r.balance_owed,
                    "customer_name": r.customer_name,
                    "payment_method": r.payment_method,
                }
                for r in rows
            ]

            return DailySummary(
                date_label=date_label,
                sales_count=len(sales),
                total_sales=sum(r.total_amount for r in sales),
                cash_from_sales=sum(r.amount_paid for r in sales),
                new_bashi=sum(r.balance_owed for r in sales),
                debt_collected=sum(r.amount_paid for r in repayments),
                expenses_count=len(expenses),
                total_expenses=sum(r.total_amount for r in expenses),
                cash_collected=cash_received,
                transfer_pos_collected=transfer_pos,
                timeframe=timeframe,
                shop_name=shop_name,
                items=item_list,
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

    def find_ambiguous_debtors(self, user_phone: str, customer_name: str) -> list[DebtorItem]:
        """Return 2+ active debtors if customer_name is ambiguous (no exact canonical match, 2+ fuzzy matches)."""
        key = normalize_customer_key(customer_name)
        with self.session_factory() as session:
            exact = session.execute(
                select(Debt).where(Debt.user_phone == user_phone, Debt.customer_key == key)
            ).scalar_one_or_none()
            if exact is not None:
                return []
            candidates = (
                session.execute(
                    select(Debt)
                    .where(Debt.user_phone == user_phone, Debt.balance > 0)
                    .order_by(desc(Debt.balance))
                )
                .scalars()
                .all()
            )
            matched, is_exact = _match_debt_rows(candidates, customer_name)
            if is_exact and len(matched) == 1:
                return []
            if len(matched) >= 2:
                return [
                    DebtorItem(
                        id=c.id,
                        customer_name=c.customer_name,
                        balance=c.balance,
                        customer_phone=c.customer_phone,
                    )
                    for c in matched
                ]
            return []

    def get_customer_debt(
        self, user_phone: str, customer_name: str
    ) -> tuple[Optional[DebtorItem], bool]:
        """Look up a single customer's debt status across title/spelling variants ('Mallam'=='Malam')."""
        key = normalize_customer_key(customer_name)
        with self.session_factory() as session:
            stmt = select(Debt).where(Debt.user_phone == user_phone, Debt.customer_key == key)
            row = session.execute(stmt).scalar_one_or_none()
            if row is None:
                all_rows = (
                    session.execute(
                        select(Debt)
                        .where(Debt.user_phone == user_phone)
                        .order_by(desc(Debt.balance))
                    )
                    .scalars()
                    .all()
                )
                matched, _ = _match_debt_rows(all_rows, customer_name)
                if matched:
                    row = matched[0]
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

    # --- Owner Admin Panel Operations ---

    def admin_upsert_shop(
        self,
        phone: str,
        shop_name: Optional[str] = None,
        owner_name: Optional[str] = None,
        plan: str = "pilot",
        status: Optional[str] = None,
        days: Optional[int] = None,
        monthly_limit: Optional[int] = None,
    ) -> dict:
        """Create or update a shop's authorization status, plan, limits, and expiry."""
        clean_phone = normalize_phone(phone)
        if not clean_phone:
            raise ValueError("Valid phone number is required.")

        preset = PLAN_PRESETS.get(plan, PLAN_PRESETS["pilot"])
        final_status = status or preset["status"]
        final_limit = monthly_limit if monthly_limit is not None else preset["monthly_limit"]
        final_days = days if days is not None else preset["days"]

        with self.session_factory() as session:
            user = session.get(User, clean_phone)
            if user is None:
                user = User(
                    phone_number=clean_phone,
                    owner_name=owner_name.strip() if owner_name else None,
                    shop_name=shop_name.strip() if shop_name else None,
                    preferred_language="ha",
                    onboarding_step="completed" if shop_name else "awaiting_shop_name",
                )
                session.add(user)
            else:
                if shop_name is not None and shop_name.strip():
                    user.shop_name = shop_name.strip()[:120]
                    user.onboarding_step = "completed"
                if owner_name is not None and owner_name.strip():
                    user.owner_name = owner_name.strip()[:120]

            user.status = final_status
            if final_status != "blocked":
                user.plan = plan
                user.monthly_limit = final_limit
                if final_days > 0:
                    user.plan_expires_at = datetime.now(timezone.utc) + timedelta(days=final_days)

            session.commit()
            return {
                "phone": user.phone_number,
                "owner_name": user.owner_name,
                "shop_name": user.shop_name,
                "status": user.status,
                "plan": user.plan,
                "monthly_limit": user.monthly_limit,
                "plan_expires_at": user.plan_expires_at.isoformat() if user.plan_expires_at else None,
            }

    def get_admin_stats(self, recent_limit: int = 25) -> dict:
        """Return full pilot & SaaS metrics, shop list, and recent transaction feed."""
        month_start_utc = self._month_start_utc()

        with self.session_factory() as session:
            users = session.execute(select(User).order_by(desc(User.created_at))).scalars().all()
            active_txs = (
                session.execute(
                    select(Transaction)
                    .where(Transaction.is_cancelled == False)  # noqa: E712
                    .order_by(desc(Transaction.id))
                )
                .scalars()
                .all()
            )
            active_debts = (
                session.execute(select(Debt).where(Debt.balance > 0)).scalars().all()
            )

            per_shop: dict[str, dict] = {}
            for u in users:
                per_shop[u.phone_number] = {
                    "phone": u.phone_number,
                    "owner_name": u.owner_name or "—",
                    "shop_name": u.shop_name or "Unregistered Shop",
                    "language": u.preferred_language,
                    "status": u.status or "trial",
                    "plan": u.plan or "trial",
                    "monthly_limit": u.monthly_limit or DEFAULT_TRIAL_LIMIT,
                    "plan_expires_at": (
                        u.plan_expires_at.astimezone(WAT).strftime("%d %b %Y")
                        if u.plan_expires_at
                        else "No expiry"
                    ),
                    "created_at": (
                        u.created_at.astimezone(WAT).strftime("%d %b %Y")
                        if u.created_at
                        else ""
                    ),
                    "logs_this_month": 0,
                    "total_logs": 0,
                    "total_sales_naira": 0,
                    "open_bashi_naira": 0,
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

            recent_transactions = []
            for tx in active_txs[:recent_limit]:
                shop = per_shop.get(tx.user_phone)
                tx_dt = tx.created_at
                if tx_dt.tzinfo is None:
                    tx_dt = tx_dt.replace(tzinfo=timezone.utc)
                recent_transactions.append(
                    {
                        "id": tx.id,
                        "time": tx_dt.astimezone(WAT).strftime("%d %b, %H:%M"),
                        "shop": (shop["shop_name"] if shop else tx.user_phone),
                        "phone": tx.user_phone,
                        "intent": tx.intent,
                        "item": tx.item or "—",
                        "total_amount": tx.total_amount,
                        "amount_paid": tx.amount_paid,
                        "balance_owed": tx.balance_owed,
                        "customer_name": tx.customer_name or "—",
                        "language": tx.language,
                        "transcript": tx.transcript,
                    }
                )

            return {
                "invite_only": os.getenv("CLERKA_INVITE_ONLY", "false").strip().lower() == "true",
                "total_shops": len(users),
                "logs_this_month": sum(s["logs_this_month"] for s in per_shop.values()),
                "total_active_transactions": len(active_txs),
                "total_sales_tracked_naira": sum(s["total_sales_naira"] for s in per_shop.values()),
                "total_open_bashi_naira": sum(s["open_bashi_naira"] for s in per_shop.values()),
                "shops": list(per_shop.values()),
                "recent_transactions": recent_transactions,
            }
