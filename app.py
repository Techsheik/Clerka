"""Clerka v0.5.0 — FastAPI WhatsApp Cloud API server with onboarding, plan gating, and Admin Panel."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections import deque
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel

from clerka.admin_ui import ADMIN_HTML
from clerka.brain import ClerkaBrain
from clerka.formatter import (
    build_debt_reminder_link,
    format_access_denied,
    format_ambiguous_debtor_prompt,
    format_daily_summary,
    format_debtor_list,
    format_multi_entry_reply,
    format_onboarding_completed,
    format_pos_unsupported,
    format_single_debtor_status,
    format_undo_reply,
    format_welcome_message,
    format_whatsapp_reply,
)
from clerka.ledger import ClerkaLedger
from clerka.schema import LedgerEntry
from clerka.whatsapp import WhatsAppClient, verify_webhook_signature

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("clerka.app")

app = FastAPI(
    title="Clerka WhatsApp Bookkeeping API",
    version="0.6.1",
    description="Voice-first Hausa/English bookkeeping assistant for Nigerian market traders.",
)

# Bounded in-memory deduplication cache (backed by DB unique constraint on whatsapp_message_id).
_SEEN_IDS_ORDER: deque[str] = deque(maxlen=1000)
_SEEN_IDS_SET: set[str] = set()

# Zero-AI instant text shortcuts (0 tokens, <300ms response).
_UNDO_WORDS = {"soke", "goge", "undo", "cancel"}
_SUMMARY_WORDS = {"summary", "lissafi", "lissafin yau", "report"}
_DEBTOR_WORDS = {"debtors", "bashi", "masu bashi", "debtor"}
_EN_GREETINGS = {"hi", "hello", "helo", "hey", "yo", "help", "start", "good morning", "good afternoon", "good evening", "morning", "evening"}
_HA_GREETINGS = {
    "salam",
    "salama",
    "slm",
    "salamu alaikum",
    "assalamu alaikum",
    "asalamu alaikum",
    "sannu",
    "sanu",
    "sannu da aiki",
    "sanu da aiki",
    "sannu da zuwa",
    "barka",
    "barka dai",
    "barka da safe",
    "barka da safiya",
    "barka da rana",
    "barka da yamma",
    "barka da aiki",
    "barka da warhaka",
    "barka da zuwa",
    "ina kwana",
    "ina wuni",
    "ya aiki",
    "yaya aiki",
    "taimako",
}


def _detect_greeting_language(text_body: str) -> Optional[str]:
    """Match greetings even with stretched letters or punctuation (e.g. 'Hiii!', 'Hellooo', 'Sannuuu')."""
    if not text_body:
        return None
    stripped = re.sub(r"[^a-zA-Z\s]", "", text_body).strip().lower()
    normalized = " ".join(stripped.split())
    if not normalized:
        return None
    collapsed = re.sub(r"(.)\1+", r"\1", normalized)
    if normalized in _EN_GREETINGS or collapsed in _EN_GREETINGS:
        return "en"
    if normalized in _HA_GREETINGS or collapsed in _HA_GREETINGS:
        return "ha"
    return None

# Lazy singletons (also easy to override in tests).
_brain: Optional[ClerkaBrain] = None
_wa_client: Optional[WhatsAppClient] = None
_ledger: Optional[ClerkaLedger] = None


class AdminShopUpdate(BaseModel):
    phone: str
    shop_name: Optional[str] = None
    owner_name: Optional[str] = None
    plan: str = "pilot"
    status: Optional[str] = None
    days: Optional[int] = None
    monthly_limit: Optional[int] = None


class AdminInviteRequest(BaseModel):
    phone: str
    template_name: Optional[str] = None
    language_code: str = "en_US"


def get_brain() -> ClerkaBrain:
    global _brain
    if _brain is None:
        _brain = ClerkaBrain()
    return _brain


def get_whatsapp_client() -> WhatsAppClient:
    global _wa_client
    if _wa_client is None:
        _wa_client = WhatsAppClient()
    return _wa_client


def get_ledger() -> ClerkaLedger:
    global _ledger
    if _ledger is None:
        _ledger = ClerkaLedger()
    return _ledger


def _is_duplicate(message_id: str) -> bool:
    if message_id in _SEEN_IDS_SET:
        return True
    if len(_SEEN_IDS_ORDER) == _SEEN_IDS_ORDER.maxlen:
        oldest = _SEEN_IDS_ORDER.popleft()
        _SEEN_IDS_SET.discard(oldest)
    _SEEN_IDS_ORDER.append(message_id)
    _SEEN_IDS_SET.add(message_id)
    return False


def _verify_admin_key(x_admin_key: Optional[str]) -> None:
    expected_key = os.getenv("ADMIN_API_KEY", "").strip()
    if not expected_key:
        raise HTTPException(status_code=503, detail="ADMIN_API_KEY not configured")
    if x_admin_key != expected_key:
        raise HTTPException(status_code=403, detail="Forbidden")


def extract_incoming_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Pull individual trader messages + WhatsApp profile names out of Meta's webhook JSON."""
    messages: list[dict[str, Any]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts_map: dict[str, str] = {}
            for contact in value.get("contacts", []):
                wa_id = contact.get("wa_id")
                profile_name = (contact.get("profile") or {}).get("name")
                if wa_id and profile_name:
                    contacts_map[wa_id] = profile_name

            for msg in value.get("messages", []):
                sender = msg.get("from")
                enriched = dict(msg)
                if sender and sender in contacts_map:
                    enriched["_profile_name"] = contacts_map[sender]
                messages.append(enriched)
    return messages


def _match_text_shortcut(text_body: str, default_lang: str) -> Optional[LedgerEntry]:
    lowered = " ".join(text_body.strip().lower().split())
    if lowered in _UNDO_WORDS:
        lang = "ha" if lowered in {"soke", "goge"} else "en"
        return LedgerEntry(intent="undo", transcript=text_body, language=lang, confidence="high")
    if lowered in _SUMMARY_WORDS:
        lang = (
            "ha"
            if lowered in {"lissafi", "lissafin yau"}
            else ("en" if lowered in {"summary", "report"} else default_lang)
        )
        return LedgerEntry(
            intent="query_summary", transcript=text_body, language=lang, confidence="high"
        )
    if lowered in _DEBTOR_WORDS:
        lang = "ha" if lowered in {"bashi", "masu bashi"} else "en"
        return LedgerEntry(
            intent="query_debtors", transcript=text_body, language=lang, confidence="high"
        )
    return None


def _looks_like_shop_name(text_body: str) -> bool:
    """Heuristic: short plain text with no Naira digits and not a command is likely a shop name."""
    cleaned = text_body.strip()
    if not cleaned or len(cleaned) > 70 or len(cleaned.split()) > 8:
        return False
    if any(ch.isdigit() for ch in cleaned):
        return False
    lowered = " ".join(cleaned.lower().split())
    if lowered in _UNDO_WORDS | _SUMMARY_WORDS | _DEBTOR_WORDS | _EN_GREETINGS | _HA_GREETINGS:
        return False
    return True


def _cta_button_for_debtor(debtor: Any, language: str) -> dict[str, Any]:
    reminder_url = build_debt_reminder_link(debtor, language=language)
    if language == "en":
        btn = "📩 Send Reminder"
        footer = "Free reminder from your WhatsApp"
    elif language == "mixed":
        btn = "📩 Send Reminder"
        footer = "Kyauta daga WhatsApp dinka"
    else:
        btn = "📩 Tura Tunatarwa"
        footer = "Kyauta daga WhatsApp dinka"
    return {"button_text": btn, "url": reminder_url, "footer": footer}


def _execute_ledger_action(
    ledger: ClerkaLedger,
    sender: str,
    entry: LedgerEntry,
    message_id: str,
    public_base_url: Optional[str] = None,
    owner_name: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Execute DB action (with monthly quota check for new logs) and return reply payload dict."""
    # Safety guardrail: never log a ₦0 debt_payment; if a customer name was mentioned, treat as debt check!
    if (
        entry.intent == "debt_payment"
        and entry.amount_paid == 0
        and entry.total_amount == 0
    ):
        if entry.customer_name:
            entry = entry.model_copy(update={"intent": "query_debtors"})
        else:
            entry = entry.model_copy(update={"intent": "unknown"})

    # Safety guardrail: never log a ₦0 sale or expense.
    if (
        entry.intent in ("sale", "expense")
        and entry.total_amount == 0
        and entry.amount_paid == 0
        and entry.balance_owed == 0
    ):
        entry = entry.model_copy(update={"intent": "unknown"})

    if entry.intent == "pos_unsupported":
        return {"kind": "text", "body": format_pos_unsupported(language=entry.language)}

    if entry.intent == "greeting":
        user = ledger.get_user(sender)
        saved_shop = user.shop_name if user else None
        needs_shop = not bool(saved_shop)
        ledger.touch_user_onboarding(sender, owner_name, entry.language, needs_shop)
        return {
            "kind": "text",
            "body": format_welcome_message(
                language=entry.language, ask_shop_name=needs_shop, shop_name=saved_shop
            ),
        }

    if entry.intent in ("sale", "expense", "debt_payment"):
        # Safety guardrail: if a debt repayment matches 2+ active debtors (e.g. 'Malam Bala' & 'Bala Mai Shayi'), ask!
        if entry.intent == "debt_payment" and entry.customer_name and entry.amount_paid > 0:
            ambiguous = ledger.find_ambiguous_debtors(sender, entry.customer_name)
            if ambiguous:
                return {
                    "kind": "text",
                    "body": format_ambiguous_debtor_prompt(
                        entry.customer_name,
                        entry.amount_paid,
                        ambiguous,
                        language=entry.language,
                    ),
                }
        quota_check = ledger.check_user_access(
            sender, owner_name=owner_name, check_monthly_limit=True
        )
        if not quota_check.allowed:
            return {
                "kind": "text",
                "body": format_access_denied(quota_check, language=entry.language),
            }
        result = ledger.record_entry(
            sender, entry, whatsapp_message_id=message_id, owner_name=owner_name
        )
        if result.already_processed:
            logger.info("Skipping duplicate message %s (already in DB)", message_id)
            return None
        return {"kind": "text", "body": format_whatsapp_reply(entry, record_result=result)}

    if entry.intent == "undo":
        undo_res = ledger.undo_last(sender)
        return {"kind": "text", "body": format_undo_reply(undo_res, language=entry.language)}

    if entry.intent == "query_summary":
        summary = ledger.get_daily_summary(sender, timeframe=entry.timeframe)
        return {"kind": "text", "body": format_daily_summary(summary, language=entry.language)}

    if entry.intent == "query_debtors":
        user = ledger.get_user(sender)
        shop_name = user.shop_name if user else None
        if entry.customer_name:
            debtor, has_record = ledger.get_customer_debt(sender, entry.customer_name)
            if has_record and debtor is not None and debtor.balance > 0:
                body = format_single_debtor_status(
                    entry.customer_name,
                    debtor,
                    has_record,
                    language=entry.language,
                    include_inline_link=False,
                )
                return {"kind": "cta", "body": body, **_cta_button_for_debtor(debtor, entry.language)}
            return {
                "kind": "text",
                "body": format_single_debtor_status(
                    entry.customer_name, debtor, has_record, language=entry.language
                ),
            }
        debtors = ledger.get_debtors(sender)
        if len(debtors) == 1:
            only = debtors[0]
            body = format_single_debtor_status(
                only.customer_name,
                only,
                has_record=True,
                language=entry.language,
                include_inline_link=False,
            )
            return {"kind": "cta", "body": body, **_cta_button_for_debtor(only, entry.language)}
        return {
            "kind": "text",
            "body": format_debtor_list(
                debtors,
                language=entry.language,
                public_base_url=public_base_url,
                shop_name=shop_name,
            ),
        }

    return {"kind": "text", "body": format_whatsapp_reply(entry)}


def _execute_ledger_batch(
    ledger: ClerkaLedger,
    sender: str,
    entries: list[LedgerEntry],
    message_id: str,
    public_base_url: Optional[str] = None,
    owner_name: Optional[str] = None,
    incomplete_note: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Handle either 1 entry (normal path) or 2+ financial entries from a single voice note."""
    if not entries:
        return None
    if len(entries) == 1:
        res = _execute_ledger_action(
            ledger, sender, entries[0], message_id, public_base_url, owner_name
        )
        if res and res["kind"] == "text" and incomplete_note:
            res["body"] = f"{res['body']}\n\n💬 _{incomplete_note}_"
        return res

    # Filter out accidental ₦0 entries inside a multi-entry batch
    loggable = [
        e
        for e in entries
        if e.intent in ("sale", "expense", "debt_payment")
        and (e.total_amount > 0 or e.amount_paid > 0 or e.balance_owed > 0)
    ]
    if len(loggable) <= 1:
        target = loggable[0] if loggable else entries[0]
        res = _execute_ledger_action(
            ledger, sender, target, message_id, public_base_url, owner_name
        )
        if res and res["kind"] == "text" and incomplete_note:
            res["body"] = f"{res['body']}\n\n💬 _{incomplete_note}_"
        return res

    quota_check = ledger.check_user_access(
        sender, owner_name=owner_name, check_monthly_limit=True
    )
    if not quota_check.allowed:
        return {
            "kind": "text",
            "body": format_access_denied(quota_check, language=loggable[0].language),
        }

    recorded: list[tuple[LedgerEntry, Any]] = []
    for idx, entry in enumerate(loggable):
        sub_id = message_id if idx == 0 else f"{message_id}#{idx}"
        res = ledger.record_entry(
            sender, entry, whatsapp_message_id=sub_id, owner_name=owner_name
        )
        if not res.already_processed:
            recorded.append((entry, res))

    if not recorded:
        return None
    return {
        "kind": "text",
        "body": format_multi_entry_reply(
            recorded, language=loggable[0].language, incomplete_note=incomplete_note
        ),
    }


async def process_incoming_message(
    msg: dict[str, Any], public_base_url: Optional[str] = None
) -> None:
    """Download audio (if voice note), check access, parse with ClerkaBrain, update DB, reply."""
    wa = get_whatsapp_client()
    ledger = get_ledger()
    sender = msg.get("from")
    message_id = msg.get("id")
    msg_type = msg.get("type")
    owner_name = msg.get("_profile_name")

    if not sender or not message_id:
        return

    logger.info("Processing %s message %s from %s", msg_type, message_id, sender)
    asyncio.create_task(wa.mark_as_read(message_id))

    try:
        # 1. Handle greetings cleanly before access check (supports 'Hiii', 'Hellooo', 'Sannuuu'!)
        text_body = (msg.get("text", {}).get("body") or "").strip() if msg_type == "text" else ""
        greeting_lang = _detect_greeting_language(text_body) if text_body else None

        # 2. Check authorization (new users automatically get 14-day free trial unless invite-only)
        access = await asyncio.to_thread(
            ledger.check_user_access, sender, owner_name, False
        )
        user_lang = greeting_lang or (access.user.preferred_language if access.user else "ha")

        if not access.allowed:
            await wa.send_text_message(
                to=sender,
                body=format_access_denied(access, language=user_lang),
                reply_to_message_id=message_id,
            )
            return

        # 3. Greeting -> Language-matched Welcome (or personalized 'Welcome back, <Shop>!')
        if msg_type == "text" and greeting_lang is not None:
            saved_shop = access.user.shop_name if access.user else None
            needs_shop = not bool(saved_shop)
            await asyncio.to_thread(
                ledger.touch_user_onboarding,
                sender,
                owner_name,
                greeting_lang,
                needs_shop,
            )
            await wa.send_text_message(
                to=sender,
                body=format_welcome_message(
                    language=greeting_lang,
                    ask_shop_name=needs_shop,
                    shop_name=saved_shop,
                ),
                reply_to_message_id=message_id,
            )
            return

        # 4. If awaiting shop name and trader replies with their shop name -> complete registration!
        if (
            msg_type == "text"
            and access.user
            and access.user.onboarding_step == "awaiting_shop_name"
            and _looks_like_shop_name(text_body)
        ):
            updated_user = await asyncio.to_thread(
                ledger.complete_shop_onboarding, sender, text_body, owner_name
            )
            await wa.send_text_message(
                to=sender,
                body=format_onboarding_completed(
                    updated_user.shop_name or text_body, language=updated_user.preferred_language
                ),
                reply_to_message_id=message_id,
            )
            return

        # 5. Parse voice note or text message (supports 1 or multiple transactions in one breath!)
        entries: list[LedgerEntry] = []
        incomplete_note: Optional[str] = None
        if msg_type == "audio":
            audio_meta = msg.get("audio", {})
            media_id = audio_meta.get("id")
            if not media_id:
                logger.warning("Audio message %s missing media id", message_id)
                return
            audio_bytes, mime_type = await wa.download_media(media_id)
            brain = get_brain()
            if type(brain).__name__ == "ClerkaBrain":
                batch = await asyncio.to_thread(
                    brain.parse_audio_batch_result, audio_bytes, mime_type
                )
                entries = batch.entries
                incomplete_note = batch.incomplete_note
            else:
                entries = [
                    await asyncio.to_thread(brain.parse_audio_bytes, audio_bytes, mime_type)
                ]

        elif msg_type == "text":
            if not text_body:
                return
            shortcut = _match_text_shortcut(text_body, user_lang)
            if shortcut is not None:
                entries = [shortcut]
            else:
                brain = get_brain()
                if type(brain).__name__ == "ClerkaBrain":
                    batch = await asyncio.to_thread(brain.parse_text_batch_result, text_body)
                    entries = batch.entries
                    incomplete_note = batch.incomplete_note
                else:
                    entries = [await asyncio.to_thread(brain.parse_text, text_body)]

        else:
            if user_lang == "en":
                unsupported_reply = "🎙️ *Clerka*\n\nPlease send a *voice note* or *text message*."
            else:
                unsupported_reply = "🎙️ *Clerka*\n\nDon Allah aika *muryar magana (voice note)* ko *rubutu*."
            await wa.send_text_message(
                to=sender, body=unsupported_reply, reply_to_message_id=message_id
            )
            return

        if entries:
            for e in entries:
                logger.info(
                    "Parsed [%s] intent=%s lang=%s tf=%s ch=%s total=%s paid=%s bashi=%s customer=%s",
                    message_id,
                    e.intent,
                    e.language,
                    e.timeframe,
                    e.effective_payment_channel,
                    e.total_amount,
                    e.amount_paid,
                    e.balance_owed,
                    e.customer_name,
                )
            reply = await asyncio.to_thread(
                _execute_ledger_batch,
                ledger,
                sender,
                entries,
                message_id,
                public_base_url,
                owner_name,
                incomplete_note,
            )
            if reply:
                if reply["kind"] == "cta":
                    await wa.send_cta_url_message(
                        to=sender,
                        body=reply["body"],
                        button_text=reply["button_text"],
                        url=reply["url"],
                        footer=reply.get("footer"),
                        reply_to_message_id=message_id,
                    )
                else:
                    await wa.send_text_message(
                        to=sender, body=reply["body"], reply_to_message_id=message_id
                    )

    except Exception as exc:
        logger.exception("Failed processing message %s from %s: %s", message_id, sender, exc)
        try:
            lang = await asyncio.to_thread(ledger.get_user_language, sender)
            if lang == "en":
                error_reply = "⚠️ *Temporary Issue*\n\nPlease try sending that again in a moment."
            else:
                error_reply = "⚠️ *An samu tangarda kadan*\n\nDon Allah sake tura sakon bayan dakika kadan."
            await wa.send_text_message(
                to=sender, body=error_reply, reply_to_message_id=message_id
            )
        except Exception:
            logger.exception("Failed sending fallback error reply to %s", sender)


def _detect_public_base_url(request: Request) -> Optional[str]:
    """Use PUBLIC_BASE_URL from .env if set, otherwise auto-detect HTTPS host from incoming webhook."""
    configured = os.getenv("PUBLIC_BASE_URL", "").strip()
    if configured:
        return configured.rstrip("/")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    if not host or host.startswith(("127.0.0.1", "localhost", "testserver")):
        return None
    proto = request.headers.get("x-forwarded-proto") or "https"
    return f"{proto}://{host}".rstrip("/")


@app.get("/")
async def root() -> dict[str, str]:
    return {"service": "Clerka", "status": "ok", "version": "0.6.1"}


@app.get("/r/{debt_id}")
async def redirect_debt_reminder(
    debt_id: int,
    l: Optional[str] = Query(default=None),
) -> RedirectResponse:
    """Short, clean reminder URL (/r/{debt_id}) that redirects straight to pre-filled wa.me."""
    ledger = get_ledger()
    found = await asyncio.to_thread(ledger.get_debt_by_id, debt_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Debt already cleared or not found")
    debtor, user_lang = found
    lang = l or user_lang
    wa_url = build_debt_reminder_link(debtor, language=lang)
    return RedirectResponse(url=wa_url, status_code=302)


@app.get("/admin", response_class=HTMLResponse)
async def admin_panel() -> HTMLResponse:
    """Clerka Owner Admin Panel (password-protected in browser via ADMIN_API_KEY)."""
    return HTMLResponse(content=ADMIN_HTML)


@app.get("/admin/stats")
async def admin_stats(x_admin_key: Optional[str] = Header(default=None)) -> dict[str, Any]:
    """Protected pilot & SaaS metrics, shop list, and recent transactions."""
    _verify_admin_key(x_admin_key)
    ledger = get_ledger()
    return await asyncio.to_thread(ledger.get_admin_stats)


@app.post("/admin/shops")
async def admin_upsert_shop(
    body: AdminShopUpdate, x_admin_key: Optional[str] = Header(default=None)
) -> dict[str, Any]:
    """Pre-register, approve, upgrade, or block a shop from the Owner Admin Panel."""
    _verify_admin_key(x_admin_key)
    ledger = get_ledger()
    try:
        return await asyncio.to_thread(
            ledger.admin_upsert_shop,
            body.phone,
            body.shop_name,
            body.owner_name,
            body.plan,
            body.status,
            body.days,
            body.monthly_limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/admin/shops/invite")
async def admin_invite_shop(
    body: AdminInviteRequest, x_admin_key: Optional[str] = Header(default=None)
) -> dict[str, Any]:
    """Send Meta's starter hello_world template to pop Clerka into a new pilot shop's WhatsApp."""
    _verify_admin_key(x_admin_key)
    from clerka.ledger import normalize_phone

    clean_phone = normalize_phone(body.phone)
    if not clean_phone:
        raise HTTPException(status_code=400, detail="Valid phone number is required")

    wa = get_whatsapp_client()
    template_name = (
        body.template_name
        or os.getenv("WHATSAPP_INVITE_TEMPLATE", "hello_world").strip()
        or "hello_world"
    )
    try:
        res = await wa.send_template_message(
            to=clean_phone,
            template_name=template_name,
            language_code=body.language_code,
        )
        return {"status": "sent", "phone": clean_phone, "meta_response": res}
    except Exception as exc:
        detail = str(exc)
        if hasattr(exc, "response") and getattr(exc, "response") is not None:
            detail = f"{detail} | {exc.response.text}"
        raise HTTPException(status_code=502, detail=detail)


@app.get("/health")
async def health() -> dict[str, Any]:
    wa = get_whatsapp_client()
    ledger = get_ledger()
    return {
        "status": "ok",
        "service": "clerka",
        "version": "0.6.1",
        "whatsapp_configured": wa.is_configured,
        "database_backend": ledger.engine.dialect.name,
    }


@app.get("/webhook")
async def verify_webhook(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
) -> PlainTextResponse:
    """Meta WhatsApp Cloud API webhook verification handshake."""
    expected_token = os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip()
    if not expected_token:
        logger.error("WHATSAPP_VERIFY_TOKEN is not set in .env")
        raise HTTPException(status_code=500, detail="Webhook verify token not configured")

    if hub_mode == "subscribe" and hub_verify_token == expected_token and hub_challenge:
        logger.info("Meta webhook verified successfully!")
        return PlainTextResponse(content=hub_challenge, status_code=200)

    logger.warning("Webhook verification failed (mode=%s)", hub_mode)
    raise HTTPException(status_code=403, detail="Verification token mismatch")


@app.post("/webhook")
async def receive_webhook(
    request: Request, background_tasks: BackgroundTasks
) -> dict[str, str]:
    """Receive incoming WhatsApp messages (inline on Vercel serverless, background on containers)."""
    raw_body = await request.body()
    app_secret = os.getenv("WHATSAPP_APP_SECRET")
    signature = request.headers.get("X-Hub-Signature-256")

    if not verify_webhook_signature(raw_body, signature, app_secret):
        logger.warning("Rejected webhook with invalid X-Hub-Signature-256")
        raise HTTPException(status_code=403, detail="Invalid signature")

    payload = await request.json()
    incoming = extract_incoming_messages(payload)
    public_base_url = _detect_public_base_url(request)

    queued = 0
    is_serverless = bool(os.getenv("VERCEL") or os.getenv("CLERKA_SYNC_WEBHOOK"))
    for msg in incoming:
        msg_id = msg.get("id")
        if not msg_id or _is_duplicate(msg_id):
            continue
        if is_serverless:
            await process_incoming_message(msg, public_base_url)
        else:
            background_tasks.add_task(process_incoming_message, msg, public_base_url)
        queued += 1

    return {"status": "ok", "queued": str(queued)}
