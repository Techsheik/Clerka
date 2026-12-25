"""Formats Clerka replies cleanly in 3 distinct modes: pure English, pure Hausa, or Hausa-English mix."""

from __future__ import annotations

import os
from typing import Optional
from urllib.parse import quote

from clerka.ledger import AccessDecision, DailySummary, DebtorItem, RecordResult, UndoResult
from clerka.schema import LedgerEntry


def _naira(amount: int) -> str:
    return f"₦{amount:,}"


def _lang_mode(language: str) -> str:
    """Return 'en' (pure English), 'ha' (pure Hausa), or 'mixed' (Hausa-English code-switch)."""
    if language in ("en", "pcm"):
        return "en"
    if language == "mixed":
        return "mixed"
    return "ha"


def _format_item_fields(
    item: Optional[str],
    quantity: Optional[float],
    unit: Optional[str],
    mode: str,
) -> str:
    if not item:
        return "Kaya" if mode == "ha" else "Item"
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


def build_debt_reminder_link(debtor: DebtorItem, language: str = "ha") -> str:
    """Create a free clickable wa.me link pre-filled with a polite reminder matching language."""
    mode = _lang_mode(language)
    if mode == "ha":
        msg = (
            f"Assalamu alaikum {debtor.customer_name}, "
            f"tunatarwa ce kan ragowar bashin {_naira(debtor.balance)}. Nagode!"
        )
    elif mode == "mixed":
        msg = (
            f"Assalamu alaikum {debtor.customer_name}, "
            f"just a polite reminder about your remaining bashi of {_naira(debtor.balance)}. Nagode!"
        )
    else:
        msg = (
            f"Hello {debtor.customer_name}, "
            f"a polite reminder regarding your remaining balance of {_naira(debtor.balance)}. Thank you!"
        )
    encoded = quote(msg, safe="")
    if debtor.customer_phone:
        digits = "".join(ch for ch in debtor.customer_phone if ch.isdigit())
        return f"https://wa.me/{digits}?text={encoded}"
    return f"https://wa.me/?text={encoded}"


def build_short_reminder_link(
    debtor: DebtorItem, language: str = "ha", public_base_url: Optional[str] = None
) -> str:
    """Return a clean short redirect URL (/r/{id}) when public_base_url is available."""
    if public_base_url:
        base = public_base_url.rstrip("/")
        return f"{base}/r/{debtor.id}"
    return build_debt_reminder_link(debtor, language=language)


def format_welcome_message(
    language: str = "ha",
    ask_shop_name: bool = False,
    shop_name: Optional[str] = None,
) -> str:
    """Language-matched welcome card (personalized 'Welcome back' for registered shops)."""
    mode = _lang_mode(language)

    # Returning registered shop -> crisp personalized Welcome Back!
    if shop_name and not ask_shop_name:
        if mode == "en":
            return "\n".join(
                [
                    f"👋 *Welcome back, {shop_name}!*",
                    "",
                    "🎙️ Ready whenever you are — send a *voice note* or *text* to log sales, expenses, or debt payments.",
                    "",
                    "⚡ *Quick commands:* *SUMMARY* · *DEBTORS* · *UNDO*",
                ]
            )
        if mode == "mixed":
            return "\n".join(
                [
                    f"👋 *Barka da dawowa, {shop_name}!*",
                    "",
                    "🎙️ Ready whenever you are — send a *voice note* a Hausa ko English don rubuta ciniki ko expenses.",
                    "",
                    "⚡ *Quick commands:* *LISSAFI* · *BASHI* · *SOKE*",
                ]
            )
        return "\n".join(
            [
                f"👋 *Barka da dawowa, {shop_name}!*",
                "",
                "🎙️ Aika *muryar magana (voice note)* ko *rubutu* don rubuta ciniki, kashe kudi, ko biyan bashi.",
                "",
                "⚡ *Saurin umarni:* *LISSAFI* · *BASHI* · *SOKE*",
            ]
        )

    if mode == "en":
        lines = [
            "👋 *Welcome to Clerka!*",
            "",
            "🎙️ Send a *voice note* or *text* to record sales, expenses, or debt payments:",
            '• _"Sold 2 bags of rice for 160,000, Malam Bala paid 100,000."_',
            '• _"Bought generator fuel for 15,000."_',
            '• _"Malam Bala paid 30,000 from his debt."_',
            "",
            "⚡ *Quick commands:*",
            "• *SUMMARY* — Today's sales & profit summary",
            "• *DEBTORS* — Who owes you + instant reminders",
            "• *UNDO* — Cancel your last entry",
        ]
        if ask_shop_name:
            lines.extend(["", "🏪 *Quick setup:* Reply with your *shop name* to register your ledger!"])
        return "\n".join(lines)

    if mode == "mixed":
        lines = [
            "👋 *Barka da zuwa Clerka!*",
            "",
            "🎙️ Send a *voice note* a Hausa ko English don rubuta ciniki ko expenses:",
            '• _"Na sayar da 2 bags of rice ₦160,000, Malam Bala paid ₦100,000."_',
            '• _"Na sayi fuel for generator ₦15,000."_',
            "",
            "⚡ *Quick commands:*",
            "• *LISSAFI* / *SUMMARY* — Today's sales summary",
            "• *BASHI* / *DEBTORS* — Masu bashi list",
            "• *SOKE* / *UNDO* — Cancel last entry",
        ]
        if ask_shop_name:
            lines.extend(["", "🏪 *Quick setup:* Aika *sunan shagon ka (shop name)* yanzu don fara aiki!"])
        return "\n".join(lines)

    lines = [
        "👋 *Barka da zuwa Clerka!*",
        "",
        "🎙️ Aika *muryar magana (voice note)* ko *rubutu* don rubuta ciniki ko kashe kudi:",
        '• _"Na sayar da shinkafa buhu biyu ₦160,000, Malam Bala ya biya ₦100,000."_',
        '• _"Na sayi man fetur ₦15,000."_',
        '• _"Malam Bala ya kawo ₦30,000 daga bashin sa."_',
        "",
        "⚡ *Saurin umarni:*",
        "• *LISSAFI* — Lissafin yau",
        "• *BASHI* — Jerin masu bashi",
        "• *SOKE* — Goge rubutun karshe",
    ]
    if ask_shop_name:
        lines.extend(["", "🏪 *Fara aiki:* Aika *sunan shagon ka* yanzu don adana littafinka!"])
    return "\n".join(lines)


def format_onboarding_completed(shop_name: str, language: str = "ha") -> str:
    mode = _lang_mode(language)
    if mode == "en":
        return (
            f"✅ *Shop Registered: {shop_name}*\n\n"
            "Your 14-day free trial is active! Send your first voice note anytime to log a sale or expense."
        )
    if mode == "mixed":
        return (
            f"✅ *An Yi Rajistar Shago: {shop_name}*\n\n"
            "Your 14-day free trial is active! Send your first voice note yanzu don fara rubuta ciniki."
        )
    return (
        f"✅ *An Yi Rajistar Shago: {shop_name}*\n\n"
        "Gwajin kwanaki 14 kyauta ya fara! Aika muryar magana yanzu don fara rubuta ciniki ko kashe kudi."
    )


def format_access_denied(decision: AccessDecision, language: str = "ha") -> str:
    """Polite authorization/trial-expiry/quota message matching the trader's language."""
    mode = _lang_mode(language)
    starter_url = os.getenv("PAYSTACK_STARTER_URL", "").strip()
    pro_url = os.getenv("PAYSTACK_PRO_URL", "").strip()
    support_contact = os.getenv("CLERKA_SUPPORT_CONTACT", "Clerka Support").strip()

    if decision.reason == "blocked":
        if mode == "en":
            return f"🔒 *Account Paused*\n\nYour Clerka account is currently paused. Please contact {support_contact} for help."
        return f"🔒 *An Dakatar da Asusun*\n\nAn dakatar da asusun Clerka dinka a yanzu. Tuntubi {support_contact} don karin bayani."

    if decision.reason == "invite_only":
        if mode == "en":
            return f"🔒 *Private Pilot*\n\nClerka is currently open to invited shops only. Message {support_contact} to get activated!"
        return f"🔒 *Gwajin Musamman*\n\nClerka tana cikin gwajin musamman ne a yanzu. Tuntubi {support_contact} don a bude maka!"

    pay_lines_en = []
    pay_lines_ha = []
    if starter_url:
        pay_lines_en.append(f"• *Starter (₦5,000/mo — 150 logs):* {starter_url}")
        pay_lines_ha.append(f"• *Starter (₦5,000/wata — rubutu 150):* {starter_url}")
    if pro_url:
        pay_lines_en.append(f"• *Shop Pro (₦12,000/mo — 500 logs):* {pro_url}")
        pay_lines_ha.append(f"• *Shop Pro (₦12,000/wata — rubutu 500):* {pro_url}")
    if not pay_lines_en:
        pay_lines_en.append(f"Message *{support_contact}* to renew your plan (Starter ₦5,000/mo or Pro ₦12,000/mo).")
        pay_lines_ha.append(f"Tuntubi *{support_contact}* don sabunta tsarinka (Starter ₦5,000 ko Pro ₦12,000/wata).")

    if decision.reason == "limit_reached":
        if mode == "en":
            return "\n".join(
                [
                    "📊 *Monthly Limit Reached*",
                    "",
                    f"You have used *{decision.logs_this_month}/{decision.monthly_limit}* logs on your plan this month.",
                    "",
                    *pay_lines_en,
                ]
            )
        return "\n".join(
            [
                "📊 *Adadin Rubutun Wata Ya Cika*",
                "",
                f"Ka yi amfani da rubutu *{decision.logs_this_month}/{decision.monthly_limit}* a wannan watan.",
                "",
                *pay_lines_ha,
            ]
        )

    # Expired trial/subscription
    if mode == "en":
        return "\n".join(
            [
                "⏰ *Your Plan Has Expired*",
                "",
                "To keep logging sales and tracking debtors on Clerka, please renew:",
                "",
                *pay_lines_en,
            ]
        )
    return "\n".join(
        [
            "⏰ *Lokacin Tsarinka Ya Kare*",
            "",
            "Don ci gaba da rubuta ciniki da bibiyar masu bashi a Clerka, sabunta tsarinka:",
            "",
            *pay_lines_ha,
        ]
    )


def format_whatsapp_reply(
    entry: LedgerEntry,
    record_result: Optional[RecordResult] = None,
) -> str:
    """Return a clean WhatsApp receipt card matching pure English, pure Hausa, or mixed."""
    mode = _lang_mode(entry.language)
    item_label = _format_item_fields(entry.item, entry.quantity, entry.unit, mode)

    if entry.intent == "sale":
        if mode == "en":
            lines = [
                "✅ *Sale Logged*",
                "",
                f"📦 *Item:* {item_label}",
                f"💵 *Total:* {_naira(entry.total_amount)}",
            ]
            if entry.balance_owed > 0:
                who = f" ({entry.customer_name})" if entry.customer_name else ""
                lines.append(f"✅ *Paid:* {_naira(entry.amount_paid)}")
                lines.append(f"📌 *Balance Owed:* {_naira(entry.balance_owed)}{who}")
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

        if mode == "mixed":
            lines = [
                "✅ *Sale Logged (An Rubuta)*",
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
                        f"🧾 *Total bashi ({entry.customer_name}):* {_naira(record_result.customer_remaining_debt)}"
                    )
            else:
                lines.append("✅ *Paid:* Cikakke (Full)")
                if entry.customer_name:
                    lines.append(f"👤 *Customer:* {entry.customer_name}")
            if record_result is not None:
                lines.append(f"📊 *Today's sales:* {_naira(record_result.today_sales_total)}")
            lines.extend(["", "_Reply *SOKE* or *UNDO* if wrong._"])
            return "\n".join(lines)

        # Pure Hausa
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

    if entry.intent == "expense":
        if mode == "en":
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

        if mode == "mixed":
            lines = [
                "💸 *Expense Logged (Kashe Kudi)*",
                "",
                f"🧾 *Item:* {item_label}",
                f"💵 *Amount:* {_naira(entry.total_amount)}",
            ]
            if record_result is not None:
                lines.append(f"📊 *Today's expenses:* {_naira(record_result.today_expenses_total)}")
            lines.extend(["", "_Reply *SOKE* or *UNDO* if wrong._"])
            return "\n".join(lines)

        lines = [
            "💸 *An Rubuta Kashe Kudi*",
            "",
            f"🧾 *Abu:* {item_label}",
            f"💵 *Kudi:* {_naira(entry.total_amount)}",
        ]
        if record_result is not None:
            lines.append(f"📊 *Kashe kudin yau:* {_naira(record_result.today_expenses_total)}")
        lines.extend(["", "_Aika da kalmar *SOKE* idan kuskure ne._"])
        return "\n".join(lines)

    if entry.intent == "debt_payment":
        who = entry.customer_name or ("Kwastoma" if mode == "ha" else "Customer")
        remaining = (
            record_result.customer_remaining_debt
            if record_result and record_result.customer_remaining_debt is not None
            else (entry.balance_owed if entry.balance_owed > 0 else None)
        )
        if mode == "en":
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

        if mode == "mixed":
            lines = [
                "💰 *Biyan Bashi Logged*",
                "",
                f"👤 *Customer:* {who}",
                f"💵 *Paid:* {_naira(entry.amount_paid)}",
            ]
            if remaining is not None:
                if remaining == 0:
                    lines.append("🎉 *Remaining bashi:* ₦0 (Cleared!)")
                else:
                    lines.append(f"📌 *Remaining bashi:* {_naira(remaining)}")
            lines.extend(["", "_Reply *SOKE* or *UNDO* if wrong._"])
            return "\n".join(lines)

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

    if entry.intent == "undo":
        if mode == "en":
            return "↩️ *Cancelled*\n\nYour last entry has been removed."
        return "↩️ *An Soke*\n\nAn goge rubutun karshe."

    if mode == "en":
        return (
            "❓ *Didn't Catch That*\n\n"
            "Please repeat briefly.\n"
            "_Example: Sold 2 bags of rice for 160,000._"
        )
    if mode == "mixed":
        return (
            "❓ *Ban Fahimta Sosai Ba*\n\n"
            "Please repeat briefly.\n"
            "_Example: Na sayar da 2 bags of rice ₦160,000._"
        )
    return (
        "❓ *Ban Fahimta Sosai Ba*\n\n"
        "Don Allah sake fada a takaice.\n"
        "_Misali: Na sayar da shinkafa buhu biyu ₦160,000._"
    )


def format_daily_summary(summary: DailySummary, language: str = "ha") -> str:
    """Format today's sales, expenses, cash collected, and debt as a clean WhatsApp card."""
    mode = _lang_mode(language)
    if mode == "en":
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
                f"📌 *New Credit Owed:* {_naira(summary.new_bashi)}",
                f"💸 *Total Expenses:* {_naira(summary.total_expenses)} ({summary.expenses_count})",
                "───────────────",
                f"🏦 *Net Cash in Hand:* {_naira(summary.net_cash_in_hand)}",
            ]
        )
        return "\n".join(lines)

    if mode == "mixed":
        lines = [
            f"📊 *Today's Summary — Lissafin Yau ({summary.date_label})*",
            "",
            f"🛍️ *Total Sales:* {_naira(summary.total_sales)} ({summary.sales_count})",
            f"💵 *Cash Collected:* {_naira(summary.cash_from_sales)}",
        ]
        if summary.debt_collected > 0:
            lines.append(f"💰 *Debt Repaid (Biyan Bashi):* {_naira(summary.debt_collected)}")
        lines.extend(
            [
                f"📌 *New Bashi:* {_naira(summary.new_bashi)}",
                f"💸 *Expenses:* {_naira(summary.total_expenses)} ({summary.expenses_count})",
                "───────────────",
                f"🏦 *Net Cash in Hand:* {_naira(summary.net_cash_in_hand)}",
            ]
        )
        return "\n".join(lines)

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


def format_debtor_list(
    debtors: list[DebtorItem],
    language: str = "ha",
    public_base_url: Optional[str] = None,
) -> str:
    """Format active debtors with clean short redirect reminder links."""
    mode = _lang_mode(language)
    if not debtors:
        if mode == "en":
            return "📋 *Debtor List*\n\n✅ Nobody owes you right now!"
        if mode == "mixed":
            return "📋 *Debtor List (Masu Bashi)*\n\n✅ Nobody owes you right now!"
        return "📋 *Masu Bashi*\n\n✅ Babu wanda ke da bashi a yanzu!"

    total_owed = sum(d.balance for d in debtors)
    if mode == "en":
        lines = [
            f"📋 *Debtor List ({len(debtors)})*",
            f"💵 *Total Owed:* {_naira(total_owed)}",
            "",
        ]
        for idx, d in enumerate(debtors[:15], start=1):
            link = build_short_reminder_link(d, language="en", public_base_url=public_base_url)
            lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
            lines.append(f"   📩 {link}")
        lines.extend(["", "_Tap any link to send a free WhatsApp reminder._"])
        return "\n".join(lines)

    if mode == "mixed":
        lines = [
            f"📋 *Masu Bashi ({len(debtors)})*",
            f"💵 *Total Owed:* {_naira(total_owed)}",
            "",
        ]
        for idx, d in enumerate(debtors[:15], start=1):
            link = build_short_reminder_link(d, language="mixed", public_base_url=public_base_url)
            lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
            lines.append(f"   📩 {link}")
        lines.extend(["", "_Tap any link to send a free WhatsApp reminder._"])
        return "\n".join(lines)

    lines = [
        f"📋 *Masu Bashi ({len(debtors)})*",
        f"💵 *Jimillar Bashi:* {_naira(total_owed)}",
        "",
    ]
    for idx, d in enumerate(debtors[:15], start=1):
        link = build_short_reminder_link(d, language="ha", public_base_url=public_base_url)
        lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
        lines.append(f"   📩 {link}")
    lines.extend(["", "_Danna link din don tura tunatarwa kyauta daga WhatsApp dinka._"])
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
    mode = _lang_mode(language)
    display_name = debtor.customer_name if debtor else queried_name.strip()

    if not has_record or debtor is None:
        if mode == "en":
            return f"ℹ️ *Debt Check*\n\n*{display_name}* has no recorded debt in your ledger."
        if mode == "mixed":
            return f"ℹ️ *Debt Check*\n\n*{display_name}* has no bashi recorded in your ledger."
        return f"ℹ️ *Binciken Bashi*\n\n*{display_name}* ba shi da tarihin bashi a rubuce."

    if debtor.balance == 0:
        if mode == "en":
            return f"✅ *Debt Check*\n\nYes — *{display_name}* has cleared their debt (*₦0* remaining)."
        if mode == "mixed":
            return f"✅ *Debt Check*\n\nYes — *{display_name}* ya gama biyan bashin sa (*₦0* remaining)."
        return f"✅ *Binciken Bashi*\n\n*{display_name}* ya gama biyan bashin sa gaba daya (*₦0*)."

    if mode == "en":
        lines = [
            "📌 *Debt Check*",
            "",
            f"👤 *Customer:* {display_name}",
            f"💵 *Still Owing:* {_naira(debtor.balance)}",
        ]
        if include_inline_link:
            link = build_short_reminder_link(debtor, language="en", public_base_url=public_base_url)
            lines.append(f"📩 {link}")
            lines.extend(["", "_Not yet cleared._"])
        return "\n".join(lines)

    if mode == "mixed":
        lines = [
            "📌 *Debt Check (Bashi)*",
            "",
            f"👤 *Customer:* {display_name}",
            f"💵 *Still Owing:* {_naira(debtor.balance)}",
        ]
        if include_inline_link:
            link = build_short_reminder_link(debtor, language="mixed", public_base_url=public_base_url)
            lines.append(f"📩 {link}")
            lines.extend(["", "_Not cleared yet._"])
        return "\n".join(lines)

    lines = [
        "📌 *Binciken Bashi*",
        "",
        f"👤 *Sunan Mutum:* {display_name}",
        f"💵 *Ragowar Bashi:* {_naira(debtor.balance)}",
    ]
    if include_inline_link:
        link = build_short_reminder_link(debtor, language="ha", public_base_url=public_base_url)
        lines.append(f"📩 {link}")
        lines.extend(["", "_A'a, bai gama biya ba tukuna._"])
    return "\n".join(lines)


def format_undo_reply(result: UndoResult, language: str = "ha") -> str:
    """Confirm exactly which transaction was undone (or inform if nothing to undo)."""
    mode = _lang_mode(language)
    tx = result.cancelled
    if tx is None:
        if mode == "en":
            return "ℹ️ *Nothing to Undo*\n\nYou have no recent entry to cancel."
        return "ℹ️ *Babu abin sokewa*\n\nBabu rubutun baya da za a goge."

    label = _format_item_fields(tx.item, tx.quantity, tx.unit, mode)
    if tx.intent == "debt_payment":
        label = (
            f"Biyan bashi ({tx.customer_name})"
            if mode == "ha"
            else f"Debt payment ({tx.customer_name})"
        )

    if mode == "en":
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

    if mode == "mixed":
        lines = [
            "↩️ *Cancelled (An Soke)*",
            "",
            f"🗑️ *Removed:* {label} — {_naira(tx.total_amount)}",
        ]
        if result.customer_remaining_debt is not None and tx.customer_name:
            lines.append(
                f"📌 *{tx.customer_name}'s updated bashi:* {_naira(result.customer_remaining_debt)}"
            )
        return "\n".join(lines)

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
