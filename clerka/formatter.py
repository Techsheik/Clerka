"""Formats Clerka entries, summaries, debtor lists, and undos into clean WhatsApp cards."""

from __future__ import annotations

from typing import Optional
from urllib.parse import quote

from clerka.ledger import DailySummary, DebtorItem, RecordResult, UndoResult
from clerka.schema import LedgerEntry


def _naira(amount: int) -> str:
    return f"₦{amount:,}"


def _format_item_fields(
    item: Optional[str],
    quantity: Optional[float],
    unit: Optional[str],
    is_hausa: bool,
) -> str:
    if not item:
        return "Kaya" if is_hausa else "Item"
    label = item.strip()
    if label and label[0].islower():
        label = label[0].upper() + label[1:]
    if quantity is not None and "(" not in label:
        if unit or quantity != 1:
            qty_str = (
                str(int(quantity))
                if float(quantity).is_integer()
                else f"{quantity:g}"
            )
            unit_str = f" {unit}" if unit else ""
            if qty_str not in label:
                label = f"{label} ({qty_str}{unit_str})"
    return label


def build_debt_reminder_link(debtor: DebtorItem, is_hausa: bool) -> str:
    """Create a free clickable wa.me link pre-filled with a polite reminder message."""
    if is_hausa:
        msg = (
            f"Assalamu alaikum {debtor.customer_name}, "
            f"tunatarwa ce kan ragowar bashin {_naira(debtor.balance)}. Nagode!"
        )
    else:
        msg = (
            f"Hello {debtor.customer_name}, "
            f"friendly reminder regarding your remaining balance of {_naira(debtor.balance)}. Thank you!"
        )
    encoded = quote(msg, safe="")
    if debtor.customer_phone:
        digits = "".join(ch for ch in debtor.customer_phone if ch.isdigit())
        return f"https://wa.me/{digits}?text={encoded}"
    return f"https://wa.me/?text={encoded}"


def build_short_reminder_link(
    debtor: DebtorItem, is_hausa: bool, public_base_url: Optional[str] = None
) -> str:
    """Return a clean short redirect URL (/r/{id}) when public_base_url is available."""
    if public_base_url:
        base = public_base_url.rstrip("/")
        return f"{base}/r/{debtor.id}"
    return build_debt_reminder_link(debtor, is_hausa=is_hausa)


def format_welcome_message() -> str:
    """Warm bilingual welcome card for new market traders."""
    return "\n".join(
        [
            "👋 *Barka da zuwa Clerka!* / *Welcome to Clerka!*",
            "",
            "🎙️ *Aika muryar magana (voice note)* a Hausa ko Turanci don rubuta ciniki ko kashe kudi:",
            '• _"Na sayar da shinkafa buhu biyu ₦160,000, Malam Bala ya biya ₦100,000."_',
            '• _"Na sayi man fetur ₦15,000."_',
            '• _"Malam Bala ya kawo ₦30,000 daga bashin sa."_',
            "",
            "⚡ *Saurin umarni (Quick commands):*",
            "• *LISSAFI* / *SUMMARY* — Lissafin yau",
            "• *BASHI* / *DEBTORS* — Jerin masu bashi",
            "• *SOKE* / *UNDO* — Goge rubutun karshe",
        ]
    )


def format_whatsapp_reply(
    entry: LedgerEntry,
    record_result: Optional[RecordResult] = None,
) -> str:
    """Return a cleanly formatted WhatsApp receipt message matching the trader's language."""
    is_hausa = entry.language in ("ha", "mixed")
    item_label = _format_item_fields(entry.item, entry.quantity, entry.unit, is_hausa)

    if entry.intent == "sale":
        if is_hausa:
            lines = [
                "✅ *An Rubuta Ciniki*",
                "",
                f"📦 *Kaya:* {item_label}",
                f"💵 *Jimilla:* {_naira(entry.total_amount)}",
            ]
            if entry.balance_owed > 0:
                who = f" ({entry.customer_name})" if entry.customer_name else ""
                lines.append(f"✅ *An biya:* {_naira(entry.amount_paid)}")
                lines.append(f"📌 *Bashi:* {_naira(entry.balance_owed)}{who}")
                if (
                    record_result
                    and record_result.customer_remaining_debt is not None
                    and record_result.customer_remaining_debt > entry.balance_owed
                ):
                    lines.append(
                        f"🧾 *Jimillar bashin sa:* {_naira(record_result.customer_remaining_debt)}"
                    )
            else:
                lines.append("✅ *An biya:* Cikakke")
                if entry.customer_name:
                    lines.append(f"👤 *Kwastoma:* {entry.customer_name}")
            if record_result is not None:
                lines.append(f"📊 *Cinikin yau:* {_naira(record_result.today_sales_total)}")
            lines.extend(["", "_Aika da kalmar *SOKE* idan kuskure ne._"])
            return "\n".join(lines)

        lines = [
            "✅ *Sale Logged*",
            "",
            f"📦 *Item:* {item_label}",
            f"💵 *Total:* {_naira(entry.total_amount)}",
        ]
        if entry.balance_owed > 0:
            who = f" ({entry.customer_name})" if entry.customer_name else ""
            lines.append(f"✅ *Paid:* {_naira(entry.amount_paid)}")
            lines.append(f"📌 *Bashi:* {_naira(entry.balance_owed)}{who}")
            if (
                record_result
                and record_result.customer_remaining_debt is not None
                and record_result.customer_remaining_debt > entry.balance_owed
            ):
                lines.append(
                    f"🧾 *Total owed by {entry.customer_name}:* {_naira(record_result.customer_remaining_debt)}"
                )
        else:
            lines.append("✅ *Paid:* In full")
            if entry.customer_name:
                lines.append(f"👤 *Customer:* {entry.customer_name}")
        if record_result is not None:
            lines.append(f"📊 *Today's sales:* {_naira(record_result.today_sales_total)}")
        lines.extend(["", "_Reply *UNDO* if wrong._"])
        return "\n".join(lines)

    if entry.intent == "expense":
        if is_hausa:
            lines = [
                "💸 *An Rubuta Kashe Kudi*",
                "",
                f"🧾 *Abu:* {item_label}",
                f"💵 *Kudi:* {_naira(entry.total_amount)}",
            ]
            if record_result is not None:
                lines.append(
                    f"📊 *Kashe kudin yau:* {_naira(record_result.today_expenses_total)}"
                )
            lines.extend(["", "_Aika da kalmar *SOKE* idan kuskure ne._"])
            return "\n".join(lines)

        lines = [
            "💸 *Expense Logged*",
            "",
            f"🧾 *Item:* {item_label}",
            f"💵 *Amount:* {_naira(entry.total_amount)}",
        ]
        if record_result is not None:
            lines.append(f"📊 *Today's expenses:* {_naira(record_result.today_expenses_total)}")
        lines.extend(["", "_Reply *UNDO* if wrong._"])
        return "\n".join(lines)

    if entry.intent == "debt_payment":
        who = entry.customer_name or ("Kwastoma" if is_hausa else "Customer")
        remaining = (
            record_result.customer_remaining_debt
            if record_result and record_result.customer_remaining_debt is not None
            else (entry.balance_owed if entry.balance_owed > 0 else None)
        )
        if is_hausa:
            lines = [
                "💰 *An Rubuta Biyan Bashi*",
                "",
                f"👤 *Sunan Mutum:* {who}",
                f"💵 *Ya biya:* {_naira(entry.amount_paid)}",
            ]
            if remaining is not None:
                if remaining == 0:
                    lines.append("🎉 *Ragowar bashi:* ₦0 (Ya gama biya!)")
                else:
                    lines.append(f"📌 *Ragowar bashi:* {_naira(remaining)}")
            lines.extend(["", "_Aika da kalmar *SOKE* idan kuskure ne._"])
            return "\n".join(lines)

        lines = [
            "💰 *Debt Payment Logged*",
            "",
            f"👤 *Customer:* {who}",
            f"💵 *Paid:* {_naira(entry.amount_paid)}",
        ]
        if remaining is not None:
            if remaining == 0:
                lines.append("🎉 *Remaining balance:* ₦0 (Fully cleared!)")
            else:
                lines.append(f"📌 *Remaining balance:* {_naira(remaining)}")
        lines.extend(["", "_Reply *UNDO* if wrong._"])
        return "\n".join(lines)

    if entry.intent == "undo":
        if is_hausa:
            return "↩️ *An Soke*\n\nAn goge rubutun karshe."
        return "↩️ *Cancelled*\n\nYour last entry has been removed."

    if is_hausa:
        return (
            "❓ *Ban Fahimta Sosai Ba*\n\n"
            "Don Allah sake fada a takaice.\n"
            "_Misali: Na sayar da shinkafa buhu biyu ₦160,000._"
        )
    return (
        "❓ *Didn't Catch That*\n\n"
        "Please repeat briefly.\n"
        "_Example: Sold 2 bags of rice for 160,000._"
    )


def format_daily_summary(summary: DailySummary, language: str = "ha") -> str:
    """Format today's sales, expenses, cash collected, and bashi as a clean WhatsApp card."""
    is_hausa = language in ("ha", "mixed")
    if is_hausa:
        lines = [
            f"📊 *Lissafin Yau ({summary.date_label})*",
            "",
            f"🛍️ *Jimillar Ciniki:* {_naira(summary.total_sales)} ({summary.sales_count})",
            f"💵 *Kudin da aka karba:* {_naira(summary.cash_from_sales)}",
        ]
        if summary.debt_collected > 0:
            lines.append(f"💰 *Biyan tsohon bashi:* {_naira(summary.debt_collected)}")
        lines.extend(
            [
                f"📌 *Sabon Bashi:* {_naira(summary.new_bashi)}",
                f"💸 *Kashe Kudi:* {_naira(summary.total_expenses)} ({summary.expenses_count})",
                "───────────────",
                f"🏦 *Kudi a hannu (Net):* {_naira(summary.net_cash_in_hand)}",
            ]
        )
        return "\n".join(lines)

    lines = [
        f"📊 *Today's Summary ({summary.date_label})*",
        "",
        f"🛍️ *Total Sales:* {_naira(summary.total_sales)} ({summary.sales_count})",
        f"💵 *Cash Collected (Sales):* {_naira(summary.cash_from_sales)}",
    ]
    if summary.debt_collected > 0:
        lines.append(f"💰 *Debt Repaid:* {_naira(summary.debt_collected)}")
    lines.extend(
        [
            f"📌 *New Bashi (Credit):* {_naira(summary.new_bashi)}",
            f"💸 *Total Expenses:* {_naira(summary.total_expenses)} ({summary.expenses_count})",
            "───────────────",
            f"🏦 *Net Cash in Hand:* {_naira(summary.net_cash_in_hand)}",
        ]
    )
    return "\n".join(lines)


def format_debtor_list(
    debtors: list[DebtorItem],
    language: str = "ha",
    public_base_url: Optional[str] = None,
) -> str:
    """Format active debtors with clean short redirect reminder links."""
    is_hausa = language in ("ha", "mixed")
    if not debtors:
        if is_hausa:
            return "📋 *Masu Bashi*\n\n✅ Babu wanda ke da bashi a yanzu!"
        return "📋 *Debtor List*\n\n✅ Nobody owes you right now!"

    total_owed = sum(d.balance for d in debtors)
    if is_hausa:
        lines = [
            f"📋 *Masu Bashi ({len(debtors)})*",
            f"💵 *Jimillar Bashi:* {_naira(total_owed)}",
            "",
        ]
        for idx, d in enumerate(debtors[:15], start=1):
            link = build_short_reminder_link(d, is_hausa=True, public_base_url=public_base_url)
            lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
            lines.append(f"   📩 {link}")
        lines.extend(["", "_Danna link din don tura tunatarwa kyauta daga WhatsApp dinka._"])
        return "\n".join(lines)

    lines = [
        f"📋 *Debtor List ({len(debtors)})*",
        f"💵 *Total Owed:* {_naira(total_owed)}",
        "",
    ]
    for idx, d in enumerate(debtors[:15], start=1):
        link = build_short_reminder_link(d, is_hausa=False, public_base_url=public_base_url)
        lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
        lines.append(f"   📩 {link}")
    lines.extend(["", "_Tap any link to send a free WhatsApp reminder._"])
    return "\n".join(lines)


def format_single_debtor_status(
    queried_name: str,
    debtor: Optional[DebtorItem],
    has_record: bool,
    language: str = "ha",
    include_inline_link: bool = True,
    public_base_url: Optional[str] = None,
) -> str:
    """Answer a direct question like 'Has Malam Bala paid his debt?' cleanly."""
    is_hausa = language in ("ha", "mixed")
    display_name = debtor.customer_name if debtor else queried_name.strip()

    if not has_record or debtor is None:
        if is_hausa:
            return f"ℹ️ *Binciken Bashi*\n\n*{display_name}* ba shi da tarihin bashi a rubuce."
        return f"ℹ️ *Debt Check*\n\n*{display_name}* has no recorded debt in your ledger."

    if debtor.balance == 0:
        if is_hausa:
            return f"✅ *Binciken Bashi*\n\n*{display_name}* ya gama biyan bashin sa gaba daya (*₦0*)."
        return f"✅ *Debt Check*\n\nYes — *{display_name}* has cleared their debt (*₦0* remaining)."

    if is_hausa:
        lines = [
            "📌 *Binciken Bashi*",
            "",
            f"👤 *Sunan Mutum:* {display_name}",
            f"💵 *Ragowar Bashi:* {_naira(debtor.balance)}",
        ]
        if include_inline_link:
            link = build_short_reminder_link(debtor, is_hausa=True, public_base_url=public_base_url)
            lines.append(f"📩 {link}")
            lines.extend(["", "_A'a, bai gama biya ba tukuna._"])
        return "\n".join(lines)

    lines = [
        "📌 *Debt Check*",
        "",
        f"👤 *Customer:* {display_name}",
        f"💵 *Still Owing:* {_naira(debtor.balance)}",
    ]
    if include_inline_link:
        link = build_short_reminder_link(debtor, is_hausa=False, public_base_url=public_base_url)
        lines.append(f"📩 {link}")
        lines.extend(["", "_Not yet cleared._"])
    return "\n".join(lines)


def format_undo_reply(result: UndoResult, language: str = "ha") -> str:
    """Confirm exactly which transaction was undone (or inform if nothing to undo)."""
    is_hausa = language in ("ha", "mixed")
    tx = result.cancelled
    if tx is None:
        if is_hausa:
            return "ℹ️ *Babu abin sokewa*\n\nBabu rubutun baya da za a goge."
        return "ℹ️ *Nothing to Undo*\n\nYou have no recent entry to cancel."

    label = _format_item_fields(tx.item, tx.quantity, tx.unit, is_hausa)
    if tx.intent == "debt_payment":
        label = (
            f"Biyan bashi ({tx.customer_name})"
            if is_hausa
            else f"Debt payment ({tx.customer_name})"
        )

    if is_hausa:
        lines = [
            "↩️ *An Soke Rubutun Karshe*",
            "",
            f"🗑️ *An goge:* {label} — {_naira(tx.total_amount)}",
        ]
        if result.customer_remaining_debt is not None and tx.customer_name:
            lines.append(
                f"📌 *Sabon bashin {tx.customer_name}:* {_naira(result.customer_remaining_debt)}"
            )
        return "\n".join(lines)

    lines = [
        "↩️ *Last Entry Cancelled*",
        "",
        f"🗑️ *Removed:* {label} — {_naira(tx.total_amount)}",
    ]
    if result.customer_remaining_debt is not None and tx.customer_name:
        lines.append(
            f"📌 *{tx.customer_name}'s updated balance:* {_naira(result.customer_remaining_debt)}"
        )
    return "\n".join(lines)
