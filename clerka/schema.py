"""Structured output schema for Clerka voice & text bookkeeping entries."""

from typing import Literal, Optional
from pydantic import BaseModel, Field, model_validator


IntentType = Literal[
    "sale",
    "expense",
    "debt_payment",
    "query_summary",
    "query_debtors",
    "undo",
    "unknown",
]

PaymentMethod = Literal[
    "cash",
    "transfer",
    "pos",
    "credit",
    "partial",
    "unknown",
]

LanguageCode = Literal["ha", "en", "pcm", "mixed"]
ConfidenceLevel = Literal["high", "medium", "low"]


class LedgerEntry(BaseModel):
    """Exact financial record extracted from a trader's voice note or text message."""

    intent: IntentType = Field(
        description=(
            "The trader's intent: "
            "'sale' (sold goods/services, whether cash, transfer, or credit/bashi), "
            "'expense' (bought stock, fuel, food, transport, shop cost), "
            "'debt_payment' (a customer paid back previous debt/bashi), "
            "'query_summary' (asking for today's sales/profit/summary), "
            "'query_debtors' (asking who owes money/bashi), "
            "'undo' (cancelling/deleting the last entry), "
            "'unknown' (not a bookkeeping message or unintelligible)."
        )
    )
    transcript: str = Field(
        description="Clean verbatim transcript of what the trader said in the original language(s)."
    )
    item: Optional[str] = Field(
        default=None,
        description="Short description of the item/service (e.g., 'Shinkafa (2 bags)', 'Indomie (3 cartons)', 'Man fetur'). Null for queries/debt repayments without an item.",
    )
    quantity: Optional[float] = Field(
        default=None,
        description="Numeric quantity if explicitly mentioned (e.g., 2, 3, 0.5).",
    )
    unit: Optional[str] = Field(
        default=None,
        description="Unit of measure if mentioned (e.g., 'bags', 'buhu', 'cartons', 'liters', 'mudu').",
    )
    total_amount: int = Field(
        default=0,
        ge=0,
        description="Total transaction value in Nigerian Naira (whole integer, no commas). 0 for pure queries.",
    )
    amount_paid: int = Field(
        default=0,
        ge=0,
        description="Amount actually paid right now in Naira. For full cash/transfer sales or expenses, equals total_amount. For full credit (bashi), 0. For debt_payment, the amount repaid.",
    )
    balance_owed: int = Field(
        default=0,
        ge=0,
        description="Unpaid debt (bashi) remaining from this transaction in Naira. For sales: total_amount - amount_paid. 0 for expenses and queries.",
    )
    customer_name: Optional[str] = Field(
        default=None,
        description="Name of the customer, debtor, or supplier if mentioned (e.g., 'Malam Bala', 'Hajiya Amina').",
    )
    payment_method: PaymentMethod = Field(
        default="unknown",
        description="Payment method inferred from message: 'cash', 'transfer', 'pos', 'credit' (full bashi), 'partial' (paid part, owes part), or 'unknown'.",
    )
    language: LanguageCode = Field(
        description="Primary language spoken: 'ha' (Hausa), 'en' (English), 'pcm' (Nigerian Pidgin), or 'mixed' (Hausa/English code-switching)."
    )
    confidence: ConfidenceLevel = Field(
        description="Extraction confidence: 'high' if audio/numbers are crystal clear, 'medium' if slightly noisy or inferred, 'low' if unclear/ambiguous."
    )
    notes: Optional[str] = Field(
        default=None,
        description="Optional short note only if something was noisy, ambiguous, or inferred.",
    )

    @model_validator(mode="after")
    def normalize_amounts(self) -> "LedgerEntry":
        """Enforce basic Naira arithmetic consistency for sales and expenses."""
        if self.intent == "sale":
            # If trader gave paid + balance but total was 0, compute total.
            if self.total_amount == 0 and (self.amount_paid > 0 or self.balance_owed > 0):
                self.total_amount = self.amount_paid + self.balance_owed
            # If trader gave total and paid (partial), compute balance_owed.
            elif self.total_amount > 0 and self.balance_owed == 0 and 0 < self.amount_paid < self.total_amount:
                self.balance_owed = self.total_amount - self.amount_paid
            # If trader gave total and balance_owed, compute amount_paid.
            elif self.total_amount > 0 and self.amount_paid == 0 and 0 < self.balance_owed < self.total_amount:
                self.amount_paid = self.total_amount - self.balance_owed
            # If trader stated a cash sale with total only (no credit mentioned).
            elif (
                self.total_amount > 0
                and self.amount_paid == 0
                and self.balance_owed == 0
                and self.payment_method != "credit"
            ):
                self.amount_paid = self.total_amount
            elif self.payment_method == "credit" and self.total_amount > 0 and self.amount_paid == 0:
                self.balance_owed = self.total_amount
        elif self.intent == "expense":
            if self.total_amount > 0 and self.amount_paid == 0:
                self.amount_paid = self.total_amount
            self.balance_owed = 0
        elif self.intent == "debt_payment":
            if self.amount_paid == 0 and self.total_amount > 0:
                self.amount_paid = self.total_amount
            elif self.total_amount == 0 and self.amount_paid > 0:
                self.total_amount = self.amount_paid
        return self
