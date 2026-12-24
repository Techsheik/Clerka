"""Clerka Phase 3 — FastAPI WhatsApp Cloud API server with persistent ledger & core commands."""

from __future__ import annotations

import asyncio
import logging
import os
from collections import deque
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

from clerka.brain import ClerkaBrain
from clerka.formatter import (
    build_debt_reminder_link,
    build_short_reminder_link,
    format_daily_summary,
    format_debtor_list,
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
    version="0.4.0",
    description="Voice-first Hausa/English bookkeeping assistant for Nigerian market traders.",
)

# Bounded in-memory deduplication cache (backed by DB unique constraint on whatsapp_message_id).
_SEEN_IDS_ORDER: deque[str] = deque(maxlen=1000)
_SEEN_IDS_SET: set[str] = set()

# Zero-AI instant text shortcuts (0 tokens, <300ms response).
_UNDO_WORDS = {"soke", "goge", "undo", "cancel"}
_SUMMARY_WORDS = {"summary", "lissafi", "lissafin yau", "report"}
_DEBTOR_WORDS = {"debtors", "bashi", "masu bashi", "debtor"}
_GREETING_WORDS = {"hi", "hello", "hey", "salamu alaikum", "assalamu alaikum", "sannu", "help", "taimako", "start"}

# Lazy singletons (also easy to override in tests).
_brain: Optional[ClerkaBrain] = None
_wa_client: Optional[WhatsAppClient] = None
_ledger: Optional[ClerkaLedger] = None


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


def extract_incoming_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Pull individual trader messages out of Meta's nested webhook JSON."""
    messages: list[dict[str, Any]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                messages.append(msg)
    return messages


def _match_text_shortcut(text_body: str, default_lang: str) -> Optional[LedgerEntry]:
    lowered = " ".join(text_body.strip().lower().split())
    if lowered in _UNDO_WORDS:
        lang = "ha" if lowered in {"soke", "goge"} else "en"
        return LedgerEntry(intent="undo", transcript=text_body, language=lang, confidence="high")
    if lowered in _SUMMARY_WORDS:
        lang = "ha" if lowered in {"lissafi", "lissafin yau"} else ("en" if lowered in {"summary", "report"} else default_lang)
        return LedgerEntry(intent="query_summary", transcript=text_body, language=lang, confidence="high")
    if lowered in _DEBTOR_WORDS:
        lang = "ha" if lowered in {"bashi", "masu bashi"} else "en"
        return LedgerEntry(intent="query_debtors", transcript=text_body, language=lang, confidence="high")
    return None


def _execute_ledger_action(
    ledger: ClerkaLedger,
    sender: str,
    entry: LedgerEntry,
    message_id: str,
    public_base_url: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Execute DB action and return reply payload dict: {'kind': 'text'|'cta', ...}."""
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

    if entry.intent in ("sale", "expense", "debt_payment"):
        result = ledger.record_entry(sender, entry, whatsapp_message_id=message_id)
        if result.already_processed:
            logger.info("Skipping duplicate message %s (already in DB)", message_id)
            return None
        return {"kind": "text", "body": format_whatsapp_reply(entry, record_result=result)}

    if entry.intent == "undo":
        undo_res = ledger.undo_last(sender)
        return {"kind": "text", "body": format_undo_reply(undo_res, language=entry.language)}

    if entry.intent == "query_summary":
        summary = ledger.get_daily_summary(sender)
        return {"kind": "text", "body": format_daily_summary(summary, language=entry.language)}

    if entry.intent == "query_debtors":
        if entry.customer_name:
            debtor, has_record = ledger.get_customer_debt(sender, entry.customer_name)
            is_hausa = entry.language in ("ha", "mixed")
            if has_record and debtor is not None and debtor.balance > 0:
                body = format_single_debtor_status(
                    entry.customer_name,
                    debtor,
                    has_record,
                    language=entry.language,
                    include_inline_link=False,
                )
                reminder_url = build_short_reminder_link(
                    debtor, is_hausa=is_hausa, public_base_url=public_base_url
                )
                return {
                    "kind": "cta",
                    "body": body,
                    "button_text": "📩 Tura Tunatarwa" if is_hausa else "📩 Send Reminder",
                    "url": reminder_url,
                    "footer": (
                        "Kyauta daga WhatsApp dinka"
                        if is_hausa
                        else "Free reminder from your WhatsApp"
                    ),
                }
            return {
                "kind": "text",
                "body": format_single_debtor_status(
                    entry.customer_name, debtor, has_record, language=entry.language
                ),
            }
        debtors = ledger.get_debtors(sender)
        # If there is only 1 active debtor, use a clean native WhatsApp CTA button (zero URL clutter!).
        if len(debtors) == 1:
            is_hausa = entry.language in ("ha", "mixed")
            only = debtors[0]
            body = format_single_debtor_status(
                only.customer_name,
                only,
                has_record=True,
                language=entry.language,
                include_inline_link=False,
            )
            reminder_url = build_short_reminder_link(
                only, is_hausa=is_hausa, public_base_url=public_base_url
            )
            return {
                "kind": "cta",
                "body": body,
                "button_text": "📩 Tura Tunatarwa" if is_hausa else "📩 Send Reminder",
                "url": reminder_url,
                "footer": (
                    "Kyauta daga WhatsApp dinka"
                    if is_hausa
                    else "Free reminder from your WhatsApp"
                ),
            }
        return {
            "kind": "text",
            "body": format_debtor_list(
                debtors, language=entry.language, public_base_url=public_base_url
            ),
        }

    return {"kind": "text", "body": format_whatsapp_reply(entry)}


async def process_incoming_message(
    msg: dict[str, Any], public_base_url: Optional[str] = None
) -> None:
    """Download audio (if voice note), parse with ClerkaBrain, update DB, and send 1 reply."""
    wa = get_whatsapp_client()
    ledger = get_ledger()
    sender = msg.get("from")
    message_id = msg.get("id")
    msg_type = msg.get("type")

    if not sender or not message_id:
        return

    logger.info("Processing %s message %s from %s", msg_type, message_id, sender)
    # Fire read-receipt + typing indicator in parallel so it doesn't delay audio download / AI parsing.
    asyncio.create_task(wa.mark_as_read(message_id))

    try:
        entry: Optional[LedgerEntry] = None

        if msg_type == "audio":
            audio_meta = msg.get("audio", {})
            media_id = audio_meta.get("id")
            if not media_id:
                logger.warning("Audio message %s missing media id", message_id)
                return
            audio_bytes, mime_type = await wa.download_media(media_id)
            brain = get_brain()
            entry = await asyncio.to_thread(
                brain.parse_audio_bytes, audio_bytes, mime_type
            )

        elif msg_type == "text":
            text_body = (msg.get("text", {}).get("body") or "").strip()
            if not text_body:
                return
            if " ".join(text_body.lower().split()) in _GREETING_WORDS:
                await wa.send_text_message(
                    to=sender, body=format_welcome_message(), reply_to_message_id=message_id
                )
                return
            default_lang = await asyncio.to_thread(ledger.get_user_language, sender)
            entry = _match_text_shortcut(text_body, default_lang)
            if entry is None:
                brain = get_brain()
                entry = await asyncio.to_thread(brain.parse_text, text_body)

        else:
            unsupported_reply = (
                "🎙️ *Clerka*\n\n"
                "Don Allah aika *muryar magana (voice note)* ko *rubutu (text)*.\n"
                "_Please send a voice note or text message._"
            )
            await wa.send_text_message(
                to=sender, body=unsupported_reply, reply_to_message_id=message_id
            )
            return

        if entry is not None:
            logger.info(
                "Parsed [%s] intent=%s total=%s paid=%s bashi=%s customer=%s",
                message_id,
                entry.intent,
                entry.total_amount,
                entry.amount_paid,
                entry.balance_owed,
                entry.customer_name,
            )
            reply = await asyncio.to_thread(
                _execute_ledger_action, ledger, sender, entry, message_id, public_base_url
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
            error_reply = (
                "⚠️ *An samu tangarda kadan*\n\n"
                "Don Allah sake tura sakon bayan dakika kadan.\n"
                "_Temporary issue — please try sending that again._"
            )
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
    wa_url = build_debt_reminder_link(debtor, is_hausa=(lang != "en"))
    return RedirectResponse(url=wa_url, status_code=302)


@app.get("/admin/stats")
async def admin_stats(x_admin_key: Optional[str] = Header(default=None)) -> dict[str, Any]:
    """Protected pilot metrics: active shops, monthly logs per shop, total Naira tracked."""
    expected_key = os.getenv("ADMIN_API_KEY", "").strip()
    if not expected_key:
        raise HTTPException(status_code=503, detail="ADMIN_API_KEY not configured")
    if x_admin_key != expected_key:
        raise HTTPException(status_code=403, detail="Forbidden")
    ledger = get_ledger()
    return await asyncio.to_thread(ledger.get_admin_stats)


@app.get("/health")
async def health() -> dict[str, Any]:
    wa = get_whatsapp_client()
    ledger = get_ledger()
    return {
        "status": "ok",
        "service": "clerka",
        "version": "0.4.0",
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
    expected_token = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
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
    """Receive incoming WhatsApp messages, return 200 immediately, and process in background."""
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
