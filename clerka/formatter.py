"""Formats Clerka replies cleanly in 3 distinct modes: pure English, pure Hausa, or Hausa-English mix."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Optional
from urllib.parse import quote

from clerka.ledger import WAT, AccessDecision, DailySummary, DebtorItem, RecordResult, UndoResult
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


def _time_of_day_greeting(mode: str, now_wat: Optional[datetime] = None) -> str:
    """Return natural WAT time-of-day greeting in pure English or Hausa."""
    hour = (now_wat or datetime.now(WAT)).hour
    if 5 <= hour < 12:
        return "Good morning" if mode == "en" else "Ina kwana"
    if 12 <= hour < 17:
        return "Good afternoon" if mode == "en" else "Ina wuni"
    return "Good evening" if mode == "en" else "Barka da yamma"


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


def _low_confidence_warning(mode: str) -> str:
    if mode == "en":
        return "⚠️ _Audio was a bit noisy — please double-check the amount!_"
    if mode == "mixed":
        return "⚠️ _Audio was noisy — please double-check kudin!_"
    return "⚠️ _Muryar ba ta fito sosai ba — don Allah tabbatar da kudin!_"


def _duplicate_warning(seconds_ago: int, intent: str, mode: str) -> str:
    """Soft warning when an identical entry was already logged within the last 3 minutes."""
    mins = seconds_ago // 60
    if mode == "en":
        when = "just now" if mins == 0 else ("1 minute ago" if mins == 1 else f"{mins} minutes ago")
        kind = {"sale": "sale", "expense": "expense", "debt_payment": "payment"}.get(intent, "entry")
        return f"⚠️ *Heads up:* You logged this exact same {kind} {when}. Reply *UNDO* if this was a mistake."
    if mode == "mixed":
        when = "just now" if mins == 0 else ("1 minute ago" if mins == 1 else f"{mins} minutes ago")
        kind = {"sale": "sale", "expense": "expense", "debt_payment": "payment"}.get(intent, "entry")
        return f"⚠️ *Heads up:* Ka riga ka rubuta this exact {kind} {when}. Reply *SOKE* or *UNDO* if kuskure ne."
    when = "yanzu-yanzu" if mins == 0 else f"minti {mins} da ya wuce"
    kind = {"sale": "ciniki", "expense": "kashe kudi", "debt_payment": "biyan bashi"}.get(intent, "rubutu")
    return f"⚠️ *Lura:* Ka riga ka rubuta irin wannan {kind} {when}. Aika *SOKE* idan kuskure ne."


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
    now_wat: Optional[datetime] = None,
) -> str:
    """Language-matched welcome card with WAT time-of-day greeting for returning shops."""
    mode = _lang_mode(language)
    salute = _time_of_day_greeting(mode, now_wat=now_wat)

    if shop_name and not ask_shop_name:
        if mode == "en":
            return "\n".join(
                [
                    f"👋 *{salute}, {shop_name}!*",
                    "",
                    "🎙️ Ready whenever you are — send a *voice note* or *text* to log sales, expenses, or debt payments.",
                    "",
                    "⚡ *Quick commands:* *SUMMARY* · *DEBTORS* · *UNDO*",
                ]
            )
        if mode == "mixed":
            return "\n".join(
                [
                    f"👋 *{salute}, {shop_name}!*",
                    "",
                    "🎙️ Ready whenever you are — send a *voice note* a Hausa ko English don rubuta ciniki ko expenses.",
                    "",
                    "⚡ *Quick commands:* *LISSAFI* · *BASHI* · *SOKE*",
                ]
            )
        return "\n".join(
            [
                f"👋 *{salute}, {shop_name}!*",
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
            "• *SUMMARY* — Today's sales & cash/transfer summary",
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


def _channel_badge(entry: LedgerEntry) -> str:
    ch = entry.effective_payment_channel
    if ch == "transfer":
        return " (Transfer)"
    if ch == "pos":
        return " (POS)"
    if ch == "cash":
        return " (Cash)"
    return ""


def format_pos_unsupported(language: str = "ha") -> str:
    """Honest, helpful reply when a POS agent sends opening float or customer deposit details."""
    mode = _lang_mode(language)
    if mode == "en":
        return (
            "ℹ️ *POS Float Tracking Coming Soon*\n\n"
            "Clerka is currently built for buy-and-sell shops (sales, expenses & customer credit) — "
            "POS wallet float & deposit accounting isn't supported yet.\n\n"
            "For now, you can still use me to track your *shop expenses* and *who owes you money*!"
        )
    if mode == "mixed":
        return (
            "ℹ️ *POS Float Tracking Coming Soon*\n\n"
            "Clerka is currently built for buy-and-sell shops (ciniki, expenses & bashi) — "
            "POS wallet float & deposit accounting is coming soon.\n\n"
            "For now, you can still use me don rubuta *expenses* da *masu bashi*!"
        )
    return (
        "ℹ️ *Lissafin POS Yana Nan Tafe*\n\n"
        "A yanzu Clerka tana aiki ne da shagunan saye da sayarwa (ciniki, kashe kudi, da bashi) — "
        "lissafin jari da ajiyar POS bai fara aiki ba tukuna.\n\n"
        "Amma za ka iya amfani da ni don rubuta *kashe kudi* da *masu bashi*!"
    )


def format_whatsapp_reply(
    entry: LedgerEntry,
    record_result: Optional[RecordResult] = None,
) -> str:
    """Return a clean WhatsApp receipt card matching pure English, pure Hausa, or mixed."""
    mode = _lang_mode(entry.language)
    item_label = _format_item_fields(entry.item, entry.quantity, entry.unit, mode)
    ch_badge = _channel_badge(entry)
    cust_display = (
        (record_result.matched_customer_name if record_result and record_result.matched_customer_name else None)
        or entry.customer_name
    )

    if entry.intent == "sale":
        if mode == "en":
            lines = [
                "✅ *Sale Logged*",
                "",
                f"📦 *Item:* {item_label}",
                f"💵 *Total:* {_naira(entry.total_amount)}",
            ]
            if entry.balance_owed > 0:
                who = f" ({cust_display})" if cust_display else ""
                lines.append(f"✅ *Paid:* {_naira(entry.amount_paid)}{ch_badge if entry.amount_paid > 0 else ''}")
                lines.append(f"📌 *Balance Owed:* {_naira(entry.balance_owed)}{who}")
                if (
                    record_result
                    and record_result.customer_remaining_debt is not None
                    and record_result.customer_remaining_debt > entry.balance_owed
                ):
                    lines.append(
                        f"🧾 *Total owed by {cust_display}:* {_naira(record_result.customer_remaining_debt)}"
                    )
            else:
                lines.append(f"✅ *Paid:* In full{ch_badge}")
                if cust_display:
                    lines.append(f"👤 *Customer:* {cust_display}")
            if record_result is not None:
                lines.append(f"📊 *Today's sales:* {_naira(record_result.today_sales_total)}")
            if entry.confidence == "low":
                lines.extend(["", _low_confidence_warning(mode)])
            if record_result and record_result.possible_duplicate_seconds is not None:
                lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
            else:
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
                who = f" ({cust_display})" if cust_display else ""
                lines.append(f"✅ *Paid:* {_naira(entry.amount_paid)}{ch_badge if entry.amount_paid > 0 else ''}")
                lines.append(f"📌 *Bashi:* {_naira(entry.balance_owed)}{who}")
                if (
                    record_result
                    and record_result.customer_remaining_debt is not None
                    and record_result.customer_remaining_debt > entry.balance_owed
                ):
                    lines.append(
                        f"🧾 *Total bashi ({cust_display}):* {_naira(record_result.customer_remaining_debt)}"
                    )
            else:
                lines.append(f"✅ *Paid:* Cikakke{ch_badge}")
                if cust_display:
                    lines.append(f"👤 *Customer:* {cust_display}")
            if record_result is not None:
                lines.append(f"📊 *Today's sales:* {_naira(record_result.today_sales_total)}")
            if entry.confidence == "low":
                lines.extend(["", _low_confidence_warning(mode)])
            if record_result and record_result.possible_duplicate_seconds is not None:
                lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
            else:
                lines.extend(["", "_Reply *SOKE* or *UNDO* if wrong._"])
            return "\n".join(lines)

        lines = [
            "✅ *An Rubuta Ciniki*",
            "",
            f"📦 *Kaya:* {item_label}",
            f"💵 *Jimilla:* {_naira(entry.total_amount)}",
        ]
        if entry.balance_owed > 0:
            who = f" ({cust_display})" if cust_display else ""
            lines.append(f"✅ *An biya:* {_naira(entry.amount_paid)}{ch_badge if entry.amount_paid > 0 else ''}")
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
            lines.append(f"✅ *An biya:* Cikakke{ch_badge}")
            if cust_display:
                lines.append(f"👤 *Kwastoma:* {cust_display}")
        if record_result is not None:
            lines.append(f"📊 *Cinikin yau:* {_naira(record_result.today_sales_total)}")
        if entry.confidence == "low":
            lines.extend(["", _low_confidence_warning(mode)])
        if record_result and record_result.possible_duplicate_seconds is not None:
            lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
        else:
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
            if entry.confidence == "low":
                lines.extend(["", _low_confidence_warning(mode)])
            if record_result and record_result.possible_duplicate_seconds is not None:
                lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
            else:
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
            if entry.confidence == "low":
                lines.extend(["", _low_confidence_warning(mode)])
            if record_result and record_result.possible_duplicate_seconds is not None:
                lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
            else:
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
        if entry.confidence == "low":
            lines.extend(["", _low_confidence_warning(mode)])
        if record_result and record_result.possible_duplicate_seconds is not None:
            lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
        else:
            lines.extend(["", "_Aika da kalmar *SOKE* idan kuskure ne._"])
        return "\n".join(lines)

    if entry.intent == "debt_payment":
        who = cust_display or ("Kwastoma" if mode == "ha" else "Customer")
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
                f"💵 *Paid:* {_naira(entry.amount_paid)}{ch_badge}",
            ]
            if remaining is not None:
                if remaining == 0:
                    lines.append("🎉 *Remaining balance:* ₦0 (Fully cleared!)")
                else:
                    lines.append(f"📌 *Remaining balance:* {_naira(remaining)}")
            if entry.confidence == "low":
                lines.extend(["", _low_confidence_warning(mode)])
            if record_result and record_result.possible_duplicate_seconds is not None:
                lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
            else:
                lines.extend(["", "_Reply *UNDO* if wrong._"])
            return "\n".join(lines)

        if mode == "mixed":
            lines = [
                "💰 *Biyan Bashi Logged*",
                "",
                f"👤 *Customer:* {who}",
                f"💵 *Paid:* {_naira(entry.amount_paid)}{ch_badge}",
            ]
            if remaining is not None:
                if remaining == 0:
                    lines.append("🎉 *Remaining bashi:* ₦0 (Cleared!)")
                else:
                    lines.append(f"📌 *Remaining bashi:* {_naira(remaining)}")
            if entry.confidence == "low":
                lines.extend(["", _low_confidence_warning(mode)])
            if record_result and record_result.possible_duplicate_seconds is not None:
                lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
            else:
                lines.extend(["", "_Reply *SOKE* or *UNDO* if wrong._"])
            return "\n".join(lines)

        lines = [
            "💰 *An Rubuta Biyan Bashi*",
            "",
            f"👤 *Sunan Mutum:* {who}",
            f"💵 *Ya biya:* {_naira(entry.amount_paid)}{ch_badge}",
        ]
        if remaining is not None:
            if remaining == 0:
                lines.append("🎉 *Ragowar bashi:* ₦0 (Ya gama biya!)")
            else:
                lines.append(f"📌 *Ragowar bashi:* {_naira(remaining)}")
        if entry.confidence == "low":
            lines.extend(["", _low_confidence_warning(mode)])
        if record_result and record_result.possible_duplicate_seconds is not None:
            lines.extend(["", _duplicate_warning(record_result.possible_duplicate_seconds, entry.intent, mode)])
        else:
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


def format_multi_entry_reply(
    items: list[tuple[LedgerEntry, RecordResult]],
    language: str = "ha",
    incomplete_note: Optional[str] = None,
) -> str:
    """Format 2+ transactions captured from a single voice note into 1 crisp receipt card."""
    mode = _lang_mode(language)
    count = len(items)
    any_low = any(e.confidence == "low" for e, _ in items)
    last_result = items[-1][1]

    if mode == "en":
        lines = [f"✅ *{count} Entries Logged*", ""]
    elif mode == "mixed":
        lines = [f"✅ *{count} Entries Logged (An Rubuta)*", ""]
    else:
        lines = [f"✅ *An Rubuta Abubuwa {count}*", ""]

    for idx, (entry, res) in enumerate(items, start=1):
        label = _format_item_fields(entry.item, entry.quantity, entry.unit, mode)
        who = res.matched_customer_name or entry.customer_name
        if entry.intent == "sale":
            extra = ""
            if entry.balance_owed > 0:
                debt_lbl = "Owed" if mode == "en" else "Bashi"
                who_str = f" — {who}" if who else ""
                extra = f" ({debt_lbl}: {_naira(entry.balance_owed)}{who_str})"
            lines.append(f"{idx}. 🛍️ *{label}* — {_naira(entry.total_amount)}{extra}")
        elif entry.intent == "expense":
            exp_lbl = "Expense" if mode == "en" else "Kashe kudi"
            lines.append(f"{idx}. 💸 *{exp_lbl}:* {label} — {_naira(entry.total_amount)}")
        elif entry.intent == "debt_payment":
            pay_lbl = "Debt paid" if mode == "en" else "Biyan bashi"
            rem = (
                f" (Left: {_naira(res.customer_remaining_debt)})"
                if mode == "en" and res.customer_remaining_debt is not None
                else (
                    f" (Ya rage: {_naira(res.customer_remaining_debt)})"
                    if res.customer_remaining_debt is not None
                    else ""
                )
            )
            lines.append(f"{idx}. 💰 *{pay_lbl}:* {who or 'Customer'} — {_naira(entry.amount_paid)}{rem}")

    lines.append("")
    if incomplete_note:
        lines.append(f"💬 _{incomplete_note}_")
        lines.append("")

    dup_hit = next(
        ((e, r.possible_duplicate_seconds) for e, r in items if r.possible_duplicate_seconds is not None),
        None,
    )

    if mode == "en":
        lines.append(f"📊 *Today's sales:* {_naira(last_result.today_sales_total)}")
        if any_low:
            lines.extend(["", _low_confidence_warning(mode)])
        if dup_hit is not None:
            lines.extend(["", _duplicate_warning(dup_hit[1], dup_hit[0].intent, mode)])
        else:
            lines.extend(["", "_Reply *UNDO* to cancel these entries._"])
    elif mode == "mixed":
        lines.append(f"📊 *Today's sales:* {_naira(last_result.today_sales_total)}")
        if any_low:
            lines.extend(["", _low_confidence_warning(mode)])
        if dup_hit is not None:
            lines.extend(["", _duplicate_warning(dup_hit[1], dup_hit[0].intent, mode)])
        else:
            lines.extend(["", "_Reply *SOKE* or *UNDO* to cancel these entries._"])
    else:
        lines.append(f"📊 *Cinikin yau:* {_naira(last_result.today_sales_total)}")
        if any_low:
            lines.extend(["", _low_confidence_warning(mode)])
        if dup_hit is not None:
            lines.extend(["", _duplicate_warning(dup_hit[1], dup_hit[0].intent, mode)])
        else:
            lines.extend(["", "_Aika *SOKE* idan kana son goge wadannan rubutun._"])

    return "\n".join(lines)


def _summary_title(summary: DailySummary, mode: str) -> str:
    tf = summary.timeframe
    shop_suffix = f" — {summary.shop_name}" if summary.shop_name else ""
    if mode == "en":
        labels = {
            "today": "Today's Summary",
            "yesterday": "Yesterday's Summary",
            "this_week": "This Week's Summary",
            "this_month": "This Month's Summary",
        }
        return f"📊 *{labels.get(tf, 'Summary')}{shop_suffix}*\n_{summary.date_label}_"
    if mode == "mixed":
        labels = {
            "today": "Today's Summary (Lissafin Yau)",
            "yesterday": "Yesterday's Summary (Lissafin Jiya)",
            "this_week": "This Week (Lissafin Mako)",
            "this_month": "This Month (Lissafin Wata)",
        }
        return f"📊 *{labels.get(tf, 'Summary')}{shop_suffix}*\n_{summary.date_label}_"
    labels = {
        "today": "Lissafin Yau",
        "yesterday": "Lissafin Jiya",
        "this_week": "Lissafin Wannan Satin",
        "this_month": "Lissafin Wannan Watan",
    }
    return f"📊 *{labels.get(tf, 'Lissafi')}{shop_suffix}*\n_{summary.date_label}_"


def _format_summary_items(summary: DailySummary, mode: str) -> list[str]:
    """Render an itemized numbered breakdown capped at the 15 most recent items."""
    if not summary.items:
        if mode == "en":
            return ["_No sales or expenses recorded for this period._", ""]
        if mode == "mixed":
            return ["_No ciniki or expenses recorded for this period._", ""]
        return ["_Babu ciniki ko kashe kudi a wannan lokacin._", ""]

    max_shown = 15
    total_items = len(summary.items)
    earlier_count = max(0, total_items - max_shown)
    shown_items = summary.items[-max_shown:] if earlier_count > 0 else summary.items

    lines: list[str] = []
    if earlier_count > 0:
        if mode == "en":
            lines.append(f"_Showing the {max_shown} most recent items (+{earlier_count} earlier):_")
        elif mode == "mixed":
            lines.append(f"_Showing the {max_shown} most recent items (+{earlier_count} earlier):_")
        else:
            lines.append(f"_Ana nuna sabbin rubutu {max_shown} na karshe (+{earlier_count} na baya):_")

    for idx, it in enumerate(shown_items, start=1):
        intent = it.get("intent")
        label = _format_item_fields(it.get("item"), it.get("quantity"), it.get("unit"), mode)
        total = int(it.get("total_amount") or 0)
        paid = int(it.get("amount_paid") or 0)
        owed = int(it.get("balance_owed") or 0)
        customer = it.get("customer_name")
        pm = (it.get("payment_method") or "").lower()
        ch_tag = " (Transfer)" if pm == "transfer" else (" (POS)" if pm == "pos" else "")

        if intent == "sale":
            if owed > 0:
                debt_lbl = "Owed" if mode == "en" else "Bashi"
                who = f" — {customer}" if customer else ""
                lines.append(f"{idx}. 🛍️ *{label}* — {_naira(total)} ({debt_lbl}: {_naira(owed)}{who})")
            else:
                lines.append(f"{idx}. 🛍️ *{label}* — {_naira(total)}{ch_tag}")
        elif intent == "expense":
            exp_lbl = "Expense" if mode == "en" else "Kashe kudi"
            lines.append(f"{idx}. 💸 *{exp_lbl}:* {label} — {_naira(total)}")
        elif intent == "debt_payment":
            pay_lbl = "Debt paid" if mode == "en" else "Biyan bashi"
            who = customer or ("Kwastoma" if mode == "ha" else "Customer")
            lines.append(f"{idx}. 💰 *{pay_lbl}:* {who} — {_naira(paid)}{ch_tag}")

    if earlier_count > 0:
        if mode == "en":
            lines.append(f"_...and {earlier_count} earlier entries included in totals below._")
        elif mode == "mixed":
            lines.append(f"_...and {earlier_count} earlier entries included in totals below._")
        else:
            lines.append(f"_...da sauran rubutu {earlier_count} na baya a cikin jimillar kasa._")

    lines.append("")
    return lines


def format_daily_summary(
    summary: DailySummary,
    language: str = "ha",
    include_items: bool = False,
) -> str:
    """Format sales, Cash vs Transfer/POS split, expenses, and bashi for any timeframe."""
    mode = _lang_mode(language)
    header = _summary_title(summary, mode)
    item_lines = _format_summary_items(summary, mode) if include_items else []

    if mode == "en":
        lines = [
            header,
            "",
            *item_lines,
            f"🛍️ *Total Sales:* {_naira(summary.total_sales)} ({summary.sales_count})",
            f"💵 *Cash Received:* {_naira(summary.cash_collected)}",
            f"📲 *Transfer / POS:* {_naira(summary.transfer_pos_collected)}",
        ]
        if summary.debt_collected > 0:
            lines.append(f"💰 *Debt Repaid (incl. above):* {_naira(summary.debt_collected)}")
        lines.extend(
            [
                f"📌 *New Credit Owed:* {_naira(summary.new_bashi)}",
                f"💸 *Total Expenses:* {_naira(summary.total_expenses)} ({summary.expenses_count})",
                "───────────────",
                f"🏦 *Net Balance:* {_naira(summary.net_cash_in_hand)}",
            ]
        )
        return "\n".join(lines)

    if mode == "mixed":
        lines = [
            header,
            "",
            *item_lines,
            f"🛍️ *Total Sales:* {_naira(summary.total_sales)} ({summary.sales_count})",
            f"💵 *Cash Received:* {_naira(summary.cash_collected)}",
            f"📲 *Transfer / POS:* {_naira(summary.transfer_pos_collected)}",
        ]
        if summary.debt_collected > 0:
            lines.append(f"💰 *Biyan Bashi (incl. above):* {_naira(summary.debt_collected)}")
        lines.extend(
            [
                f"📌 *New Bashi:* {_naira(summary.new_bashi)}",
                f"💸 *Expenses:* {_naira(summary.total_expenses)} ({summary.expenses_count})",
                "───────────────",
                f"🏦 *Net Balance:* {_naira(summary.net_cash_in_hand)}",
            ]
        )
        return "\n".join(lines)

    lines = [
        header,
        "",
        *item_lines,
        f"🛍️ *Jimillar Ciniki:* {_naira(summary.total_sales)} ({summary.sales_count})",
        f"💵 *Kudin Hannu (Cash):* {_naira(summary.cash_collected)}",
        f"📲 *Transfer / POS:* {_naira(summary.transfer_pos_collected)}",
    ]
    if summary.debt_collected > 0:
        lines.append(f"💰 *Biyan tsohon bashi:* {_naira(summary.debt_collected)}")
    lines.extend(
        [
            f"📌 *Sabon Bashi:* {_naira(summary.new_bashi)}",
            f"💸 *Kashe Kudi:* {_naira(summary.total_expenses)} ({summary.expenses_count})",
            "───────────────",
            f"🏦 *Jimillar Kudi (Net):* {_naira(summary.net_cash_in_hand)}",
        ]
    )
    return "\n".join(lines)


def format_debtor_list(
    debtors: list[DebtorItem],
    language: str = "ha",
    public_base_url: Optional[str] = None,
    shop_name: Optional[str] = None,
) -> str:
    """Format active debtors with shop header and clean short redirect reminder links."""
    mode = _lang_mode(language)
    shop_suffix = f" — {shop_name}" if shop_name else ""

    if not debtors:
        if mode == "en":
            return f"📋 *Debtor List{shop_suffix}*\n\n✅ Nobody owes you right now!"
        if mode == "mixed":
            return f"📋 *Debtor List{shop_suffix}*\n\n✅ Nobody owes you right now!"
        return f"📋 *Masu Bashi{shop_suffix}*\n\n✅ Babu wanda ke da bashi a yanzu!"

    total_owed = sum(d.balance for d in debtors)
    if mode == "en":
        lines = [
            f"📋 *Debtor List ({len(debtors)}){shop_suffix}*",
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
            f"📋 *Masu Bashi ({len(debtors)}){shop_suffix}*",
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
        f"📋 *Masu Bashi ({len(debtors)}){shop_suffix}*",
        f"💵 *Jimillar Bashi:* {_naira(total_owed)}",
        "",
    ]
    for idx, d in enumerate(debtors[:15], start=1):
        link = build_short_reminder_link(d, language="ha", public_base_url=public_base_url)
        lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
        lines.append(f"   📩 {link}")
    lines.extend(["", "_Danna link din don tura tunatarwa kyauta daga WhatsApp dinka._"])
    return "\n".join(lines)


def format_ambiguous_debtor_prompt(
    queried_name: str,
    amount_paid: int,
    matches: list[DebtorItem],
    language: str = "ha",
) -> str:
    """Ask the trader to clarify which debtor paid when 2+ active debtors match a partial name."""
    mode = _lang_mode(language)
    example_name = matches[0].customer_name
    if mode == "en":
        lines = [f"❓ *Which {queried_name} paid {_naira(amount_paid)}?*", ""]
        for idx, d in enumerate(matches[:5], start=1):
            lines.append(f"{idx}. *{d.customer_name}* — owes {_naira(d.balance)}")
        lines.extend(
            [
                "",
                f'_Nothing logged yet. Please repeat with full name (e.g., "{example_name} paid {amount_paid:,}")._',
            ]
        )
        return "\n".join(lines)

    if mode == "mixed":
        lines = [f"❓ *Which {queried_name} paid {_naira(amount_paid)}?*", ""]
        for idx, d in enumerate(matches[:5], start=1):
            lines.append(f"{idx}. *{d.customer_name}* — bashi {_naira(d.balance)}")
        lines.extend(
            [
                "",
                f'_Not logged yet. Please repeat with full name (e.g., "{example_name} ya biya {amount_paid:,}")._',
            ]
        )
        return "\n".join(lines)

    lines = [f"❓ *Wane {queried_name} ne ya biya {_naira(amount_paid)}?*", ""]
    for idx, d in enumerate(matches[:5], start=1):
        lines.append(f"{idx}. *{d.customer_name}* — bashi {_naira(d.balance)}")
    lines.extend(
        [
            "",
            f'_Ba a rubuta ba tukuna. Don Allah sake fada da cikakken sunan sa (misali: "{example_name} ya biya {amount_paid:,}")._',
        ]
    )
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


def format_undo_reply(
    result: UndoResult,
    language: str = "ha",
    missing_target: Optional[str] = None,
) -> str:
    """Confirm which transaction(s) were undone (supports single, targeted, and multi-entry batches)."""
    mode = _lang_mode(language)
    batch = result.cancelled_batch or ([result.cancelled] if result.cancelled else [])
    if not batch:
        if missing_target:
            if mode == "en":
                return (
                    "ℹ️ *Entry Not Found*\n\n"
                    f"I couldn't find a recent entry matching *{missing_target}* to cancel."
                )
            if mode == "mixed":
                return (
                    "ℹ️ *Entry Not Found*\n\n"
                    f"Ban samu rubutun kwanan nan matching *{missing_target}* da za a soke ba."
                )
            return (
                "ℹ️ *Ba a Samu Rubutun Ba*\n\n"
                f"Ban samu rubutun kwanan nan mai suna *{missing_target}* da za a goge ba."
            )
        if mode == "en":
            return "ℹ️ *Nothing to Undo*\n\nYou have no recent entry to cancel."
        return "ℹ️ *Babu abin sokewa*\n\nBabu rubutun baya da za a goge."

    def _tx_label(t: object) -> str:
        if getattr(t, "intent", None) == "debt_payment":
            cust = getattr(t, "customer_name", None) or ("Kwastoma" if mode == "ha" else "Customer")
            return f"Biyan bashi ({cust})" if mode == "ha" else f"Debt payment ({cust})"
        return _format_item_fields(
            getattr(t, "item", None),
            getattr(t, "quantity", None),
            getattr(t, "unit", None),
            mode,
        )

    had_sale = any(getattr(t, "intent", None) == "sale" for t in batch)

    if len(batch) >= 2:
        count = len(batch)
        if mode == "en":
            lines = [f"↩️ *Last {count} Entries Cancelled*", ""]
        elif mode == "mixed":
            lines = [f"↩️ *{count} Entries Cancelled (An Soke)*", ""]
        else:
            lines = [f"↩️ *An Soke Rubutu {count} na Karshe*", ""]
        for idx, t in enumerate(batch, start=1):
            amt = int(getattr(t, "total_amount", 0) or getattr(t, "amount_paid", 0))
            lines.append(f"{idx}. 🗑️ *{_tx_label(t)}* — {_naira(amt)}")
        if had_sale and result.today_sales_total is not None:
            sales_lbl = "Today's sales" if mode in ("en", "mixed") else "Cinikin yau"
            lines.extend(["", f"📊 *{sales_lbl}:* {_naira(result.today_sales_total)}"])
        return "\n".join(lines)

    tx = batch[0]
    label = _tx_label(tx)
    amt = int(tx.total_amount or tx.amount_paid)

    if mode == "en":
        lines = [
            "↩️ *Entry Cancelled*",
            "",
            f"🗑️ *Removed:* {label} — {_naira(amt)}",
        ]
        if result.customer_remaining_debt is not None and tx.customer_name:
            lines.append(
                f"📌 *{tx.customer_name}'s updated balance:* {_naira(result.customer_remaining_debt)}"
            )
        if had_sale and result.today_sales_total is not None:
            lines.append(f"📊 *Today's sales:* {_naira(result.today_sales_total)}")
        return "\n".join(lines)

    if mode == "mixed":
        lines = [
            "↩️ *Cancelled (An Soke)*",
            "",
            f"🗑️ *Removed:* {label} — {_naira(amt)}",
        ]
        if result.customer_remaining_debt is not None and tx.customer_name:
            lines.append(
                f"📌 *{tx.customer_name}'s updated bashi:* {_naira(result.customer_remaining_debt)}"
            )
        if had_sale and result.today_sales_total is not None:
            lines.append(f"📊 *Today's sales:* {_naira(result.today_sales_total)}")
        return "\n".join(lines)

    lines = [
        "↩️ *An Soke Rubutu*",
        "",
        f"🗑️ *An goge:* {label} — {_naira(amt)}",
    ]
    if result.customer_remaining_debt is not None and tx.customer_name:
        lines.append(
            f"📌 *Sabon bashin {tx.customer_name}:* {_naira(result.customer_remaining_debt)}"
        )
    if had_sale and result.today_sales_total is not None:
        lines.append(f"📊 *Cinikin yau:* {_naira(result.today_sales_total)}")
    return "\n".join(lines)


def format_swipe_status(status: str, language: str = "ha", missing_target: Optional[str] = None) -> str:
    """Clear reply when a user swipes-to-reply on an already-cancelled or non-transaction message."""
    mode = _lang_mode(language)
    if status == "already_cancelled":
        if mode == "en":
            return "ℹ️ *Already Cancelled*\n\nThat entry was already removed earlier — nothing else was touched."
        if mode == "mixed":
            return "ℹ️ *Already Cancelled*\n\nAn riga an soke wannan rubutun da baya — nothing else was touched."
        return "ℹ️ *An Riga An Soke*\n\nAn riga an goge wannan rubutun da baya — ba a taba wani abu ba."
    if status == "target_not_in_batch" and missing_target:
        if mode == "en":
            return f"ℹ️ *Not Found in That Message*\n\nI couldn't find *{missing_target}* in the message you replied to."
        if mode == "mixed":
            return f"ℹ️ *Not Found in That Message*\n\nBan samu *{missing_target}* a cikin sakon da ka amsa ba."
        return f"ℹ️ *Ba a Samu Ba*\n\nBan samu *{missing_target}* a cikin sakon da ka nuna ba."
    if mode == "en":
        return (
            "ℹ️ *No Logged Entry Found*\n\n"
            "The message you replied to isn't a logged sale, expense, or payment — nothing was changed.\n"
            "_Swipe-reply directly on a *Sale/Expense Logged* card or your original log message._"
        )
    if mode == "mixed":
        return (
            "ℹ️ *No Logged Entry Found*\n\n"
            "Sakon da ka amsa ba rubutun ciniki ko kashe kudi ba ne — nothing was changed.\n"
            "_Swipe-reply directly on a *Sale/Expense Logged* card or your original message._"
        )
    return (
        "ℹ️ *Ba a Samu Rubutun Ciniki Ba*\n\n"
        "Sakon da ka nuna ba rubutun ciniki ko kashe kudi ba ne — ba a taba komai ba.\n"
        "_Amsa kai tsaye a kan katin *An Rubuta* ko sakonka na asali._"
    )


def synthesize_missing_price_question(entry: LedgerEntry) -> Optional[str]:
    """Build a friendly price follow-up if Gemini parsed a ₦0 sale/expense but omitted incomplete_note."""
    if entry.intent not in ("sale", "expense"):
        return None
    if entry.total_amount > 0 or entry.amount_paid > 0 or entry.balance_owed > 0:
        return None
    if not entry.item and not entry.customer_name:
        return None

    mode = _lang_mode(entry.language)
    item_label = _format_item_fields(entry.item, entry.quantity, entry.unit, mode) if entry.item else None
    who = entry.customer_name.strip() if entry.customer_name else None

    if entry.intent == "expense":
        target = item_label or ("that expense" if mode == "en" else "wannan kashe kudin")
        if mode == "en":
            return f"How much did you spend on {target}?"
        if mode == "mixed":
            return f"How much did you spend on {target}?"
        return f"Nawa ka kashe a kan {target}?"

    if item_label and who:
        if mode == "en":
            return f"How much was the {item_label} for {who}?"
        if mode == "mixed":
            return f"Nawa ne kudin {item_label} na {who}?"
        return f"Nawa ne kudin {item_label} da {who} ya dauka?"
    if item_label:
        if mode == "en":
            return f"How much was the {item_label}?"
        if mode == "mixed":
            return f"How much was the {item_label}?"
        return f"Nawa ne kudin {item_label}?"
    if mode == "en":
        return f"How much did {who} collect?"
    if mode == "mixed":
        return f"How much did {who} collect?"
    return f"Nawa ne kudin abin da {who} ya dauka?"


def format_follow_up_question(question: str, language: str = "ha") -> str:
    """Clean, warm follow-up prompt when an entry is missing a price/detail (no 'Didn't Catch That')."""
    mode = _lang_mode(language)
    q = question.strip()
    if mode == "en":
        return f"💬 *{q}*\n\n_Just reply with the price or missing detail — I'll finish logging it for you._"
    if mode == "mixed":
        return f"💬 *{q}*\n\n_Just reply with the price or missing detail — zan karasa rubuta maka._"
    return f"💬 *{q}*\n\n_Aika kudin ko karin bayani kawai — zan karasa rubuta maka._"


def format_edit_confirmation(
    old_tx: object,
    new_entry: LedgerEntry,
    new_result: RecordResult,
    language: str = "ha",
) -> str:
    """Confirm a 1-step edit of the previous entry (old -> new) cleanly."""
    mode = _lang_mode(language)
    old_label = _format_item_fields(
        getattr(old_tx, "item", None),
        getattr(old_tx, "quantity", None),
        getattr(old_tx, "unit", None),
        mode,
    )
    old_amount = int(getattr(old_tx, "total_amount", 0) or getattr(old_tx, "amount_paid", 0))
    if getattr(old_tx, "intent", None) == "debt_payment":
        old_cust = getattr(old_tx, "customer_name", None) or ("Kwastoma" if mode == "ha" else "Customer")
        old_label = f"Biyan bashi ({old_cust})" if mode == "ha" else f"Debt payment ({old_cust})"

    new_label = _format_item_fields(new_entry.item, new_entry.quantity, new_entry.unit, mode)
    new_amount = new_entry.total_amount or new_entry.amount_paid
    cust_display = new_result.matched_customer_name or new_entry.customer_name
    if new_entry.intent == "debt_payment":
        who = cust_display or ("Kwastoma" if mode == "ha" else "Customer")
        new_label = f"Biyan bashi ({who})" if mode == "ha" else f"Debt payment ({who})"

    if mode == "en":
        lines = [
            "✏️ *Entry Updated*",
            "",
            f"~{old_label} — {_naira(old_amount)}~",
            f"✅ *Now:* {new_label} — {_naira(new_amount)}",
        ]
        if new_entry.balance_owed > 0:
            who = f" ({cust_display})" if cust_display else ""
            lines.append(f"📌 *Balance Owed:* {_naira(new_entry.balance_owed)}{who}")
        if new_entry.intent == "sale":
            lines.append(f"📊 *Today's sales:* {_naira(new_result.today_sales_total)}")
        elif new_entry.intent == "expense":
            lines.append(f"📊 *Today's expenses:* {_naira(new_result.today_expenses_total)}")
        elif new_result.customer_remaining_debt is not None and cust_display:
            lines.append(
                f"📌 *{cust_display}'s remaining balance:* {_naira(new_result.customer_remaining_debt)}"
            )
        lines.extend(["", "_Reply *UNDO* if still wrong._"])
        return "\n".join(lines)

    if mode == "mixed":
        lines = [
            "✏️ *Entry Updated (An Gyara)*",
            "",
            f"~{old_label} — {_naira(old_amount)}~",
            f"✅ *Now:* {new_label} — {_naira(new_amount)}",
        ]
        if new_entry.balance_owed > 0:
            who = f" ({cust_display})" if cust_display else ""
            lines.append(f"📌 *Bashi:* {_naira(new_entry.balance_owed)}{who}")
        if new_entry.intent == "sale":
            lines.append(f"📊 *Today's sales:* {_naira(new_result.today_sales_total)}")
        elif new_entry.intent == "expense":
            lines.append(f"📊 *Today's expenses:* {_naira(new_result.today_expenses_total)}")
        elif new_result.customer_remaining_debt is not None and cust_display:
            lines.append(
                f"📌 *Remaining bashi ({cust_display}):* {_naira(new_result.customer_remaining_debt)}"
            )
        lines.extend(["", "_Reply *SOKE* or *UNDO* if still wrong._"])
        return "\n".join(lines)

    lines = [
        "✏️ *An Gyara Rubutun Karshe*",
        "",
        f"~{old_label} — {_naira(old_amount)}~",
        f"✅ *Yanzu:* {new_label} — {_naira(new_amount)}",
    ]
    if new_entry.balance_owed > 0:
        who = f" ({cust_display})" if cust_display else ""
        lines.append(f"📌 *Bashi:* {_naira(new_entry.balance_owed)}{who}")
    if new_entry.intent == "sale":
        lines.append(f"📊 *Cinikin yau:* {_naira(new_result.today_sales_total)}")
    elif new_entry.intent == "expense":
        lines.append(f"📊 *Kashe kudin yau:* {_naira(new_result.today_expenses_total)}")
    elif new_result.customer_remaining_debt is not None and cust_display:
        lines.append(
            f"📌 *Ragowar bashin {cust_display}:* {_naira(new_result.customer_remaining_debt)}"
        )
    lines.extend(["", "_Aika *SOKE* idan har yanzu akwai kuskure._"])
    return "\n".join(lines)


def format_edit_too_old(
    last_tx: object,
    max_age_minutes: int = 15,
    language: str = "ha",
) -> str:
    """Protect older entries from accidental overwrite if an edit arrives after max_age_minutes."""
    mode = _lang_mode(language)
    label = _format_item_fields(
        getattr(last_tx, "item", None),
        getattr(last_tx, "quantity", None),
        getattr(last_tx, "unit", None),
        mode,
    )
    amount = int(getattr(last_tx, "total_amount", 0) or getattr(last_tx, "amount_paid", 0))
    if getattr(last_tx, "intent", None) == "debt_payment":
        cust = getattr(last_tx, "customer_name", None) or ("Kwastoma" if mode == "ha" else "Customer")
        label = f"Biyan bashi ({cust})" if mode == "ha" else f"Debt payment ({cust})"

    if mode == "en":
        return (
            "⏰ *Too Old to Auto-Edit*\n\n"
            f"Your last entry (*{label} — {_naira(amount)}*) was logged over {max_age_minutes} minutes ago, "
            "so I didn't overwrite it automatically.\n\n"
            "_Reply *UNDO* to remove it, or send the corrected entry directly._"
        )
    if mode == "mixed":
        return (
            "⏰ *Too Old to Auto-Edit*\n\n"
            f"Your last entry (*{label} — {_naira(amount)}*) was logged over {max_age_minutes} minutes ago, "
            "so ban canza shi da kaina ba.\n\n"
            "_Reply *SOKE* or *UNDO* to remove it, or send the corrected entry directly._"
        )
    return (
        "⏰ *Ya Wuce Lokacin Gyara Kai Tsaye*\n\n"
        f"Rubutun karshe (*{label} — {_naira(amount)}*) ya wuce minti {max_age_minutes} da yi, "
        "don haka ban canza shi da kaina ba.\n\n"
        "_Aika *SOKE* don goge shi, ko tura sabon rubutun kai tsaye._"
    )


def format_send_reminder_help(
    debtors: list[DebtorItem],
    language: str = "ha",
    public_base_url: Optional[str] = None,
    shop_name: Optional[str] = None,
) -> str:
    """Explain how to send free 1-tap WhatsApp reminders from the trader's own number."""
    mode = _lang_mode(language)
    shop_suffix = f" — {shop_name}" if shop_name else ""

    if not debtors:
        if mode == "en":
            return f"📩 *Debt Reminders{shop_suffix}*\n\n✅ Nobody owes you right now, so there are no reminders to send!"
        if mode == "mixed":
            return f"📩 *Debt Reminders{shop_suffix}*\n\n✅ Nobody owes you right now — babu wanda za a tura wa tunatarwa!"
        return f"📩 *Tunatarwar Bashi{shop_suffix}*\n\n✅ Babu wanda ke da bashi a yanzu!"

    if mode == "en":
        lines = [
            f"📩 *Send Free Debt Reminders{shop_suffix}*",
            "",
            "To keep reminders *100% free* and sent directly from your own WhatsApp, tap any customer's link below — the polite message is ready, just pick their chat and hit *Send*!",
            "",
        ]
        for idx, d in enumerate(debtors[:15], start=1):
            link = build_short_reminder_link(d, language="en", public_base_url=public_base_url)
            lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
            lines.append(f"   📩 {link}")
        return "\n".join(lines)

    if mode == "mixed":
        lines = [
            f"📩 *Send Free Debt Reminders{shop_suffix}*",
            "",
            "Don tura tunatarwa *kyauta* daga WhatsApp dinka, tap any link below — an riga an rubuta sakon, just pick their chat and hit *Send*!",
            "",
        ]
        for idx, d in enumerate(debtors[:15], start=1):
            link = build_short_reminder_link(d, language="mixed", public_base_url=public_base_url)
            lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
            lines.append(f"   📩 {link}")
        return "\n".join(lines)

    lines = [
        f"📩 *Tura Tunatarwar Bashi Kyauta{shop_suffix}*",
        "",
        "Don tura tunatarwa *kyauta* daga lambar WhatsApp dinka, danna link din mutumin a kasa — an riga an shirya sakon, sai ka zabi sunan sa ka danna *Send* kawai!",
        "",
    ]
    for idx, d in enumerate(debtors[:15], start=1):
        link = build_short_reminder_link(d, language="ha", public_base_url=public_base_url)
        lines.append(f"{idx}. *{d.customer_name}* — {_naira(d.balance)}")
        lines.append(f"   📩 {link}")
    return "\n".join(lines)


def format_single_reminder_cta_body(debtor: DebtorItem, language: str = "ha") -> str:
    """Friendly body above the native WhatsApp CTA button for a single debtor reminder."""
    mode = _lang_mode(language)
    if mode == "en":
        return (
            f"📩 *Ready to Remind {debtor.customer_name}*\n\n"
            f"💵 *Balance Owed:* {_naira(debtor.balance)}\n\n"
            "Tap the button below to open your pre-written reminder in WhatsApp — just pick their chat and hit *Send*!"
        )
    if mode == "mixed":
        return (
            f"📩 *Ready to Remind {debtor.customer_name}*\n\n"
            f"💵 *Bashi:* {_naira(debtor.balance)}\n\n"
            "Tap the button below don bude sakon tunatarwa a WhatsApp dinka — sai ka zabi sunan sa ka danna *Send*!"
        )
    return (
        f"📩 *Tunatarwa ga {debtor.customer_name}*\n\n"
        f"💵 *Ragowar Bashi:* {_naira(debtor.balance)}\n\n"
        "Danna maballin da ke kasa don bude sakon tunatarwa a WhatsApp dinka — sai ka zabi sunan sa ka danna *Send*!"
    )
