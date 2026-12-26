"""Structured output schema for Clerka voice & text bookkeeping entries (single & multi-entry)."""

from typing import Literal, Optional
from pydantic import BaseModel, Field, model_validator


IntentType = Literal[
    "sale",
    "expense",
    "debt_payment",
    "query_summary",
    "query_debtors",
    "undo",
    "edit_last",
    "send_reminder",
    "greeting",
    "pos_unsupported",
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

PaymentChannel = Literal["cash", "transfer", "pos", "unknown"]
TimeframeType = Literal["today", "yesterday", "this_week", "this_month"]
LanguageCode = Literal["ha", "en", "pcm", "mixed"]
ConfidenceLevel = Literal["high", "medium", "low"]


class LedgerEntry(BaseModel):
    """Exact financial record or query extracted from a trader's voice note or text message."""

    intent: IntentType = Field(
        description=(
            "The trader's intent: "
            "'sale' (sold goods/services, or cash collected/lent on credit/bashi), "
            "'expense' (bought stock, fuel, food, transport, shop cost), "
            "'debt_payment' (a customer paid back previous debt/bashi), "
            "'query_summary' (asking for sales/profit/summary OR itemized list of what was sold for today, yesterday, this week, or this month), "
            "'query_debtors' (asking who owes money/bashi or checking a specific customer's debt), "
            "'undo' (cancelling/deleting the last entry with NO replacement value), "
            "'edit_last' (correcting a mistake on the previous entry while giving the corrected price/amount/quantity/name, e.g. 'Oh I made a mistake, it is 15k each'), "
            "'send_reminder' (asking Clerka to send debt reminders to debtors, e.g. 'Send reminder to them' or 'Remind Malam Haruna'), "
            "'greeting' (saying hello, hi, sannu, barka, assalamu alaikum, or asking how Clerka works), "
            "'pos_unsupported' (reporting POS agent opening float across cash/OPay/Moniepoint wallets or customer cash given to deposit — NOT a buy-and-sell sale/expense), "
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
        description="Overall payment status: 'cash', 'transfer', 'pos', 'credit' (full bashi), 'partial' (paid part, owes part), or 'unknown'.",
    )
    payment_channel: PaymentChannel = Field(
        default="unknown",
        description="How the paid portion was received/paid: 'cash', 'transfer' (bank transfer/OPay/PalmPay/Moniepoint transfer), 'pos' (POS card), or 'unknown'. Set this even on partial credit sales!",
    )
    timeframe: TimeframeType = Field(
        default="today",
        description="For 'query_summary' only: 'today' (yau), 'yesterday' (jiya), 'this_week' (wannan satin), or 'this_month' (wannan watan). Default 'today'.",
    )
    include_items: bool = Field(
        default=False,
        description="For 'query_summary' only: set True when the trader asks WHAT was sold/bought, asks for the itemized list, or asks for prices/breakdown (e.g. 'What did they buy yesterday?', 'Give me the list of what I sold today and their prices'). False for a short totals-only summary.",
    )
    undo_index: Optional[int] = Field(
        default=None,
        description="For 'undo' only: optional 1-based item number if the trader cancels one numbered entry from a multi-entry message (e.g. 'Undo 2', 'Cancel number 1', 'Soke na biyu' -> 2). Leave null for full undo.",
    )
    language: LanguageCode = Field(
        description="Primary language spoken: 'ha' (Hausa), 'en' (English), 'pcm' (Nigerian Pidgin), or 'mixed' (Hausa/English code-switching)."
    )
    confidence: ConfidenceLevel = Field(
        description="Extraction confidence: 'high' if audio/numbers are crystal clear, 'medium' if slightly noisy or inferred, 'low' if noisy/unclear/uncertain amount."
    )
    notes: Optional[str] = Field(
        default=None,
        description="Optional short note only if something was noisy, ambiguous, or inferred.",
    )

    @model_validator(mode="after")
    def normalize_amounts(self) -> "LedgerEntry":
        """Enforce Naira arithmetic consistency and normalize payment channel."""
        if self.payment_channel == "unknown" and self.payment_method in ("cash", "transfer", "pos"):
            self.payment_channel = self.payment_method

        if self.intent == "sale":
            if self.total_amount == 0 and (self.amount_paid > 0 or self.balance_owed > 0):
                self.total_amount = self.amount_paid + self.balance_owed
            elif self.total_amount > 0 and self.balance_owed == 0 and 0 < self.amount_paid < self.total_amount:
                self.balance_owed = self.total_amount - self.amount_paid
            elif self.total_amount > 0 and self.amount_paid == 0 and 0 < self.balance_owed < self.total_amount:
                self.amount_paid = self.total_amount - self.balance_owed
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

    @property
    def effective_payment_channel(self) -> str:
        """Return 'transfer', 'pos', 'cash', 'credit', or 'unknown' for clean summary splitting."""
        if self.payment_channel in ("transfer", "pos", "cash"):
            return self.payment_channel
        if self.payment_method in ("transfer", "pos", "cash", "credit"):
            return self.payment_method
        return "unknown"


class LedgerBatch(BaseModel):
    """Wrapper allowing a single voice note to contain 1 or more distinct bookkeeping entries."""

    entries: list[LedgerEntry] = Field(
        min_length=1,
        description=(
            "List of 1 or more structured bookkeeping entries extracted from the trader's message. "
            "If the trader mentions multiple separate transactions in one voice note (e.g., a sale AND an expense, "
            "or two sales to different customers), return EACH as its own item in this list."
        ),
    )
    incomplete_note: Optional[str] = Field(
        default=None,
        description=(
            "If part of the trader's message was cut off or missing an amount (e.g., '...and my dad collected' with no number), "
            "still extract all complete entries above and put a short polite question here in the trader's language "
            "(e.g., 'How much did your dad collect?'). Otherwise null."
        ),
    )
