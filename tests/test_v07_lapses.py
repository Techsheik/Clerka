"""Automated tests for all 5 Clerka v0.7.0 UX fixes from live WhatsApp testing."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as clerka_app
from clerka.formatter import format_daily_summary
from clerka.ledger import ClerkaLedger
from clerka.schema import LedgerBatch, LedgerEntry


class FakeWhatsApp:
    def __init__(self) -> None:
        self.sent_texts: list[dict[str, Any]] = []
        self.sent_ctas: list[dict[str, Any]] = []

    async def mark_as_read(self, message_id: str) -> None:
        return None

    async def send_text_message(
        self, to: str, body: str, reply_to_message_id: Optional[str] = None
    ) -> dict[str, Any]:
        bot_id = f"wamid.bot.{len(self.sent_texts) + 1}"
        self.sent_texts.append(
            {"to": to, "body": body, "reply_to": reply_to_message_id, "bot_id": bot_id}
        )
        return {"messages": [{"id": bot_id}]}

    async def send_cta_url_message(
        self,
        to: str,
        body: str,
        button_text: str,
        url: str,
        footer: Optional[str] = None,
        reply_to_message_id: Optional[str] = None,
    ) -> dict[str, Any]:
        self.sent_ctas.append(
            {
                "to": to,
                "body": body,
                "button_text": button_text,
                "url": url,
                "footer": footer,
                "reply_to": reply_to_message_id,
            }
        )
        return {"ok": True}


class SequenceBrain:
    """Test double that returns pre-scripted LedgerBatch responses and records prompts."""

    def __init__(self, responses: list[LedgerBatch]) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []

    def parse_text_batch_result(self, message: str) -> LedgerBatch:
        self.prompts.append(message)
        return self.responses.pop(0)


def _setup_env(tmp_db: Path, brain: SequenceBrain) -> tuple[ClerkaLedger, FakeWhatsApp]:
    if tmp_db.exists():
        tmp_db.unlink()
    ledger = ClerkaLedger(database_url=f"sqlite:///{tmp_db}")
    wa = FakeWhatsApp()
    clerka_app._ledger = ledger
    clerka_app._wa_client = wa
    clerka_app._brain = brain
    return ledger, wa


def _cleanup(ledger: Optional[ClerkaLedger], tmp_db: Path) -> None:
    if ledger is not None:
        ledger.engine.dispose()
    if tmp_db.exists():
        tmp_db.unlink()


def _text_msg(sender: str, msg_id: str, body: str) -> dict[str, Any]:
    return {
        "from": sender,
        "id": msg_id,
        "type": "text",
        "text": {"body": body},
        "_profile_name": "Abdallah",
    }


def test_1_itemized_summary() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_items.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        if tmp_db.exists():
            tmp_db.unlink()
        ledger = ClerkaLedger(database_url=f"sqlite:///{tmp_db}")
        phone = "2347081127005"
        ledger.complete_shop_onboarding(phone, "Tekshek Provision shop", "Abdallah")
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                item="Rice",
                quantity=2,
                unit="bags",
                total_amount=60000,
                amount_paid=60000,
                balance_owed=0,
                language="en",
                confidence="high",
                transcript="Sold 2 bags of rice 30k each",
            ),
            whatsapp_message_id="m1",
        )
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                item="Red oil",
                quantity=4,
                unit="gallons",
                total_amount=40000,
                amount_paid=20000,
                balance_owed=20000,
                customer_name="Haruna Yusuf",
                language="en",
                confidence="high",
                transcript="4 gallons red oil 10k each Haruna paid 20k",
            ),
            whatsapp_message_id="m2",
        )
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="expense",
                item="Generator fuel",
                total_amount=10000,
                amount_paid=10000,
                language="en",
                confidence="high",
                transcript="Bought fuel 10k",
            ),
            whatsapp_message_id="m3",
        )

        summary = ledger.get_daily_summary(phone, timeframe="today")
        assert len(summary.items) == 3

        plain = format_daily_summary(summary, language="en", include_items=False)
        assert "Rice (2 bags)" not in plain
        assert "₦100,000" in plain

        itemized = format_daily_summary(summary, language="en", include_items=True)
        assert "1. 🛍️ *Rice (2 bags)* — ₦60,000" in itemized
        assert "2. 🛍️ *Red oil (4 gallons)* — ₦40,000 (Owed: ₦20,000 — Haruna Yusuf)" in itemized
        assert "3. 💸 *Expense:* Generator fuel — ₦10,000" in itemized
        assert "Total Sales:* ₦100,000 (2)" in itemized
        print("PASS: test_1_itemized_summary")
    finally:
        _cleanup(ledger, tmp_db)


def test_2_multi_query_single_reply() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_multiquery.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        brain = SequenceBrain(
            [
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="query_summary",
                            timeframe="today",
                            include_items=True,
                            language="en",
                            confidence="high",
                            transcript="List what I sold today and tell me who owes me",
                        ),
                        LedgerEntry(
                            intent="query_debtors",
                            language="en",
                            confidence="high",
                            transcript="List what I sold today and tell me who owes me",
                        ),
                    ]
                )
            ]
        )
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"
        ledger.complete_shop_onboarding(phone, "Tekshek Provision shop", "Abdallah")
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                item="Toothbrush",
                quantity=2,
                unit="pieces",
                total_amount=400,
                amount_paid=0,
                balance_owed=400,
                customer_name="Saleh",
                language="en",
                confidence="high",
                transcript="Saleh collected 2 toothbrush 200 each",
            ),
            whatsapp_message_id="m_saleh",
        )

        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_q", "Give me list of what I sold today and who is owing me"),
                public_base_url="https://clerka.vercel.app",
            )
        )

        assert len(wa.sent_texts) == 1, f"Expected 1 combined reply, got {len(wa.sent_texts)}"
        body = wa.sent_texts[0]["body"]
        assert "Toothbrush (2 pieces)" in body
        assert "₦400" in body
        assert "Saleh" in body
        assert "Debtor List" in body or "Debt Check" in body
        assert "───────────────" in body
        print("PASS: test_2_multi_query_single_reply")
    finally:
        _cleanup(ledger, tmp_db)


def test_3_smart_edit_last_one_step() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_edit.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        brain = SequenceBrain(
            [
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="sale",
                            item="Parle G biscuit",
                            quantity=10,
                            unit="cartons",
                            total_amount=100000,
                            amount_paid=100000,
                            balance_owed=0,
                            language="en",
                            confidence="high",
                            transcript="10 cartons of parle G biscuit ..100k total",
                        )
                    ]
                ),
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="edit_last",
                            language="en",
                            confidence="high",
                            transcript="Oh I made a mistake, it 15k each",
                        )
                    ]
                ),
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="sale",
                            item="Parle G biscuit",
                            quantity=10,
                            unit="cartons",
                            total_amount=150000,
                            amount_paid=150000,
                            balance_owed=0,
                            language="en",
                            confidence="high",
                            transcript="Parle G biscuit 10 cartons 15k each",
                        )
                    ]
                ),
            ]
        )
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"

        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_1", "10 cartons of parle G biscuit ..100k total")
            )
        )
        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_2", "Oh I made a mistake, it 15k each")
            )
        )

        assert len(wa.sent_texts) == 2
        edit_reply = wa.sent_texts[1]["body"]
        assert "Entry Updated" in edit_reply
        assert "~Parle G biscuit (10 cartons) — ₦100,000~" in edit_reply
        assert "₦150,000" in edit_reply
        assert "PREVIOUS ENTRY:" in brain.prompts[2]
        assert "Parle G biscuit" in brain.prompts[2]
        summary = ledger.get_daily_summary(phone, timeframe="today")
        assert summary.sales_count == 1
        assert summary.total_sales == 150000
        print("PASS: test_3_smart_edit_last_one_step")
    finally:
        _cleanup(ledger, tmp_db)


def test_4_pending_draft_and_clean_followup() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_draft.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        brain = SequenceBrain(
            [
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="unknown",
                            item="Rice",
                            quantity=2,
                            unit="bags",
                            language="en",
                            confidence="high",
                            transcript="I sold two bag of rice today.",
                        )
                    ],
                    incomplete_note="How much were the two bags of rice?",
                ),
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="sale",
                            item="Rice",
                            quantity=2,
                            unit="bags",
                            total_amount=60000,
                            amount_paid=60000,
                            balance_owed=0,
                            language="en",
                            confidence="high",
                            transcript="I sold two bags of rice at 30k each",
                        )
                    ]
                ),
            ]
        )
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"

        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_d1", "I sold two bag of rice today.")
            )
        )
        assert len(wa.sent_texts) == 1
        first_reply = wa.sent_texts[0]["body"]
        assert "Didn't Catch That" not in first_reply, f"Should drop Didn't Catch That: {first_reply}"
        assert "How much were the two bags of rice?" in first_reply
        assert ledger.get_active_pending_draft(phone) == "I sold two bag of rice today."

        asyncio.run(
            clerka_app.process_incoming_message(_text_msg(phone, "m_d2", "30k each"))
        )
        assert len(wa.sent_texts) == 2
        assert "EARLIER INCOMPLETE MESSAGE: I sold two bag of rice today." in brain.prompts[1]
        assert "TRADER FOLLOW-UP: 30k each" in brain.prompts[1]
        assert ledger.get_active_pending_draft(phone) is None
        assert "Sale Logged" in wa.sent_texts[1]["body"]
        assert "₦60,000" in wa.sent_texts[1]["body"]
        print("PASS: test_4_pending_draft_and_clean_followup")
    finally:
        _cleanup(ledger, tmp_db)


def test_5_send_reminder_intent() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_remind.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        brain = SequenceBrain(
            [
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="send_reminder",
                            language="en",
                            confidence="high",
                            transcript="Send reminder to them",
                        )
                    ]
                ),
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="send_reminder",
                            customer_name="Malam Haruna",
                            language="en",
                            confidence="high",
                            transcript="Remind Malam Haruna",
                        )
                    ]
                ),
            ]
        )
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"
        ledger.complete_shop_onboarding(phone, "Tekshek Provision shop", "Abdallah")
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                item="Sugar",
                total_amount=100000,
                amount_paid=0,
                balance_owed=100000,
                customer_name="Malam Haruna",
                language="en",
                confidence="high",
                transcript="Malam Haruna sugar 100k credit",
            ),
            whatsapp_message_id="m_h1",
        )
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                item="Oil",
                total_amount=20000,
                amount_paid=0,
                balance_owed=20000,
                customer_name="Haruna Yusuf",
                language="en",
                confidence="high",
                transcript="Haruna Yusuf oil 20k credit",
            ),
            whatsapp_message_id="m_h2",
        )

        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_r1", "Send reminder to them"),
                public_base_url="https://clerka.vercel.app",
            )
        )
        assert len(wa.sent_texts) == 1
        r1 = wa.sent_texts[0]["body"]
        assert "Didn't Catch That" not in r1
        assert "100% free" in r1
        assert "Malam Haruna" in r1
        assert "Haruna Yusuf" in r1

        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_r2", "Remind Malam Haruna"),
                public_base_url="https://clerka.vercel.app",
            )
        )
        assert len(wa.sent_ctas) == 1
        assert "Malam Haruna" in wa.sent_ctas[0]["body"]
        assert wa.sent_ctas[0]["url"].startswith("https://wa.me/")
        print("PASS: test_5_send_reminder_intent")
    finally:
        _cleanup(ledger, tmp_db)


def test_6_pending_draft_expiry_and_clear_on_unrelated() -> None:
    from datetime import datetime, timedelta, timezone
    from clerka.db import User

    tmp_db = ROOT / "tests" / "_tmp_v07_draft_ttl.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        brain = SequenceBrain([])
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"
        ledger.complete_shop_onboarding(phone, "Tekshek Provision shop", "Abdallah")

        # 1. Draft older than 10 minutes auto-expires
        ledger.set_pending_draft(phone, "I sold two bag of rice today.")
        with ledger.session_factory() as session:
            u = session.get(User, phone)
            u.pending_draft_at = datetime.now(timezone.utc) - timedelta(minutes=11)
            session.commit()
        assert ledger.get_active_pending_draft(phone) is None

        # 2. Fresh draft is auto-cleared when trader sends unrelated SUMMARY shortcut
        ledger.set_pending_draft(phone, "I sold two bag of rice today.")
        assert ledger.get_active_pending_draft(phone) == "I sold two bag of rice today."
        asyncio.run(clerka_app.process_incoming_message(_text_msg(phone, "m_sum", "SUMMARY")))
        assert ledger.get_active_pending_draft(phone) is None
        assert len(wa.sent_texts) == 1
        assert "Summary" in wa.sent_texts[0]["body"]
        print("PASS: test_6_pending_draft_expiry_and_clear_on_unrelated")
    finally:
        _cleanup(ledger, tmp_db)


def test_7_edit_last_rejects_old_entry() -> None:
    from datetime import datetime, timedelta, timezone
    from clerka.db import Transaction

    tmp_db = ROOT / "tests" / "_tmp_v07_edit_ttl.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        brain = SequenceBrain(
            [
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="edit_last",
                            language="en",
                            confidence="high",
                            transcript="Oh I made a mistake, it 15k each",
                        )
                    ]
                )
            ]
        )
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"
        res = ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                item="Parle G biscuit",
                quantity=10,
                unit="cartons",
                total_amount=100000,
                amount_paid=100000,
                balance_owed=0,
                language="en",
                confidence="high",
                transcript="10 cartons Parle G 100k",
            ),
            whatsapp_message_id="m_old",
        )
        # Backdate entry by 20 minutes (> 15m edit safety window)
        with ledger.session_factory() as session:
            tx = session.get(Transaction, res.transaction.id)
            tx.created_at = datetime.now(timezone.utc) - timedelta(minutes=20)
            session.commit()

        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_late_edit", "Oh I made a mistake, it 15k each")
            )
        )
        assert len(wa.sent_texts) == 1
        body = wa.sent_texts[0]["body"]
        assert "Too Old to Auto-Edit" in body
        assert "UNDO" in body
        # Original ₦100,000 transaction MUST remain intact!
        still_last = ledger.get_last_transaction(phone)
        assert still_last is not None and still_last.total_amount == 100000
        print("PASS: test_7_edit_last_rejects_old_entry")
    finally:
        _cleanup(ledger, tmp_db)


def test_8_itemized_list_capped_at_15_most_recent() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_cap15.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        if tmp_db.exists():
            tmp_db.unlink()
        ledger = ClerkaLedger(database_url=f"sqlite:///{tmp_db}")
        phone = "2347081127005"
        for i in range(1, 21):
            ledger.record_entry(
                phone,
                LedgerEntry(
                    intent="sale",
                    item=f"Product #{i}",
                    total_amount=1000 * i,
                    amount_paid=1000 * i,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript=f"Sold Product #{i}",
                ),
                whatsapp_message_id=f"m_cap_{i}",
            )

        summary = ledger.get_daily_summary(phone, timeframe="today")
        itemized = format_daily_summary(summary, language="en", include_items=True)
        assert "Product #20" in itemized
        assert "Product #6" in itemized
        assert "Product #5" not in itemized
        assert "Product #1*" not in itemized
        assert "+5 earlier" in itemized
        assert "5 earlier entries" in itemized
        assert "Total Sales:* ₦210,000 (20)" in itemized
        assert len(itemized) < 4096
        print("PASS: test_8_itemized_list_capped_at_15_most_recent")
    finally:
        _cleanup(ledger, tmp_db)


def test_9_nigerian_title_and_spelling_matching() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_mallam.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        brain = SequenceBrain(
            [
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="send_reminder",
                            customer_name="Mallam Haruna",
                            language="en",
                            confidence="high",
                            transcript="Remind mallam haruna",
                        )
                    ]
                )
            ]
        )
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                item="Sugar",
                total_amount=100000,
                amount_paid=0,
                balance_owed=100000,
                customer_name="Malam Haruna",
                language="en",
                confidence="high",
                transcript="Malam Haruna sugar 100k",
            ),
            whatsapp_message_id="m_mh",
        )
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                item="Oil",
                total_amount=20000,
                amount_paid=0,
                balance_owed=20000,
                customer_name="Haruna Yusuf",
                language="en",
                confidence="high",
                transcript="Haruna Yusuf oil 20k",
            ),
            whatsapp_message_id="m_hy",
        )

        # 1. 'Remind mallam haruna' matches 'Malam Haruna' and sends CTA button!
        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_rem_mh", "Remind mallam haruna")
            )
        )
        assert len(wa.sent_ctas) == 1, f"Expected CTA button, got texts={wa.sent_texts}"
        assert "Malam Haruna" in wa.sent_ctas[0]["body"]
        assert "₦100,000" in wa.sent_ctas[0]["body"]

        # 2. Variants ('Mal. Haruna', 'Mallam Harunna') match 'Malam Haruna'; 'Malam Musa' does NOT!
        d1, ok1 = ledger.get_customer_debt(phone, "Mal. Haruna")
        assert ok1 and d1 and d1.customer_name == "Malam Haruna"
        d2, ok2 = ledger.get_customer_debt(phone, "Mallam Harunna")
        assert ok2 and d2 and d2.customer_name == "Malam Haruna"
        d3, ok3 = ledger.get_customer_debt(phone, "Malam Musa")
        assert not ok3 and d3 is None

        # 3. 'Haruna' alone is still flagged as ambiguous (2 Harunas), while 'Mallam Haruna' is exact!
        assert len(ledger.find_ambiguous_debtors(phone, "Haruna")) == 2
        assert ledger.find_ambiguous_debtors(phone, "Mallam Haruna") == []

        # 4. Repayment under 'Mallam Haruna' reduces 'Malam Haruna' without creating duplicate row
        res = ledger.record_entry(
            phone,
            LedgerEntry(
                intent="debt_payment",
                total_amount=40000,
                amount_paid=40000,
                balance_owed=0,
                customer_name="Mallam Haruna",
                language="en",
                confidence="high",
                transcript="Mallam Haruna paid 40k",
            ),
            whatsapp_message_id="m_pay_mh",
        )
        assert res.matched_customer_name == "Malam Haruna"
        assert res.customer_remaining_debt == 60000
        assert len(ledger.get_debtors(phone)) == 2
        print("PASS: test_9_nigerian_title_and_spelling_matching")
    finally:
        _cleanup(ledger, tmp_db)


def test_10_synthesized_followup_and_partial_batch_draft() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_synth.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        brain = SequenceBrain(
            [
                # Case A: 0-price credit sale where Gemini forgot incomplete_note
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="sale",
                            item="Red oil",
                            quantity=2,
                            unit="gallons",
                            total_amount=0,
                            amount_paid=0,
                            balance_owed=0,
                            customer_name="Mallam Musa",
                            language="en",
                            confidence="high",
                            transcript="Mallam Musa collected 2 gallons of red oil , and haven't paid",
                        )
                    ],
                    incomplete_note=None,
                ),
                # Case B: Partial batch (Rice 100k logged + Red oil 2 gallons missing price)
                LedgerBatch(
                    entries=[
                        LedgerEntry(
                            intent="sale",
                            item="Rice",
                            quantity=2,
                            unit="bags",
                            total_amount=100000,
                            amount_paid=100000,
                            balance_owed=0,
                            language="en",
                            confidence="high",
                            transcript="I sold 2 bags of rice at 50k each and Mallam Musa collected 2 gallons of red oil debt",
                        ),
                        LedgerEntry(
                            intent="sale",
                            item="Red oil",
                            quantity=2,
                            unit="gallons",
                            total_amount=0,
                            amount_paid=0,
                            balance_owed=0,
                            customer_name="Mallam Musa",
                            payment_method="credit",
                            language="en",
                            confidence="high",
                            transcript="Mallam Musa collected 2 gallons of red oil debt",
                        ),
                    ],
                    incomplete_note="How much is the total amount for Mallam Musa's credit?",
                ),
            ]
        )
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"

        # Case A: Never 'Didn't Catch That' — synthesizes clean question & saves draft!
        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "m_s1", "Mallam Musa collected 2 gallons of red oil , and haven't paid")
            )
        )
        assert len(wa.sent_texts) == 1
        r1 = wa.sent_texts[0]["body"]
        assert "Didn't Catch That" not in r1
        assert "How much was the Red oil (2 gallons) for Mallam Musa?" in r1
        assert ledger.get_active_pending_draft(phone) is not None

        # Clear draft then test Case B
        ledger.set_pending_draft(phone, None)
        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(
                    phone,
                    "m_s2",
                    "I sold 2 bags of rice today at the rate of 50k each , and Mallam Musa collected 2 gallons of red oil debt",
                )
            )
        )
        assert len(wa.sent_texts) == 2
        r2 = wa.sent_texts[1]["body"]
        assert "Sale Logged" in r2 and "₦100,000" in r2
        assert "Mallam Musa" in r2
        saved_draft = ledger.get_active_pending_draft(phone) or ""
        assert "item=Red oil" in saved_draft
        assert "quantity=2.0" in saved_draft
        assert "unit=gallons" in saved_draft
        assert "customer=Mallam Musa" in saved_draft
        assert "unpaid credit" in saved_draft
        print("PASS: test_10_synthesized_followup_and_partial_batch_draft")
    finally:
        _cleanup(ledger, tmp_db)


def test_11_three_minute_soft_duplicate_warning() -> None:
    from datetime import datetime, timedelta, timezone
    from clerka.db import Transaction
    from clerka.formatter import format_whatsapp_reply

    tmp_db = ROOT / "tests" / "_tmp_v07_dup.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        if tmp_db.exists():
            tmp_db.unlink()
        ledger = ClerkaLedger(database_url=f"sqlite:///{tmp_db}")
        phone = "2347081127005"

        sale_rice = LedgerEntry(
            intent="sale",
            item="Rice",
            quantity=2,
            unit="bags",
            total_amount=100000,
            amount_paid=100000,
            balance_owed=0,
            language="en",
            confidence="high",
            transcript="Sold 2 bags of rice 50k each",
        )

        # 1. First sale -> NO duplicate warning
        r1 = ledger.record_entry(phone, sale_rice, whatsapp_message_id="m_dup1")
        assert r1.possible_duplicate_seconds is None
        msg1 = format_whatsapp_reply(sale_rice, r1)
        assert "Heads up" not in msg1

        # 2. Identical sale logged immediately -> STILL logged + soft warning!
        r2 = ledger.record_entry(phone, sale_rice, whatsapp_message_id="m_dup2")
        assert r2.possible_duplicate_seconds is not None
        assert r2.today_sales_total == 200000
        msg2 = format_whatsapp_reply(sale_rice, r2)
        assert "Heads up:" in msg2
        assert "Reply *UNDO* if this was a mistake." in msg2

        # 3. Same item/amount for a DIFFERENT customer -> NO false warning
        sale_musa = sale_rice.model_copy(
            update={"amount_paid": 0, "balance_owed": 100000, "customer_name": "Mallam Musa"}
        )
        sale_haruna = sale_rice.model_copy(
            update={"amount_paid": 0, "balance_owed": 100000, "customer_name": "Malam Haruna"}
        )
        r3 = ledger.record_entry(phone, sale_musa, whatsapp_message_id="m_dup3")
        assert r3.possible_duplicate_seconds is None
        r4 = ledger.record_entry(phone, sale_haruna, whatsapp_message_id="m_dup4")
        assert r4.possible_duplicate_seconds is None

        # 4. Cancelled entry does NOT trigger a false warning if re-logged
        ledger.undo_last(phone)  # cancels Malam Haruna's entry
        r5 = ledger.record_entry(phone, sale_haruna, whatsapp_message_id="m_dup5")
        assert r5.possible_duplicate_seconds is None

        # 5. Entry older than 3 minutes does NOT trigger warning
        with ledger.session_factory() as session:
            for tx in session.query(Transaction).all():
                tx.created_at = datetime.now(timezone.utc) - timedelta(minutes=4)
            session.commit()
        r6 = ledger.record_entry(phone, sale_rice, whatsapp_message_id="m_dup6")
        assert r6.possible_duplicate_seconds is None
        print("PASS: test_11_three_minute_soft_duplicate_warning")
    finally:
        _cleanup(ledger, tmp_db)


def test_12_undo_cancels_entire_multi_entry_message() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_undo_batch.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        tomato_and_maggi = LedgerBatch(
            entries=[
                LedgerEntry(
                    intent="sale",
                    item="Tomato",
                    total_amount=30000,
                    amount_paid=30000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="I sold tomato for 30k with 4 packs of maggi, 1500 each",
                ),
                LedgerEntry(
                    intent="sale",
                    item="Maggi",
                    quantity=4,
                    unit="packs",
                    total_amount=6000,
                    amount_paid=6000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="I sold tomato for 30k with 4 packs of maggi, 1500 each",
                ),
            ]
        )
        brain = SequenceBrain([tomato_and_maggi, tomato_and_maggi])
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"

        # 1st send: logs 2 entries (₦36,000)
        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "wamid.batch1", "I sold tomato for 30k with 4 packs of maggi, 1500 each")
            )
        )
        # 2nd duplicate send: logs 2 entries (₦72,000) + soft duplicate warning
        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "wamid.batch2", "I sold tomato for 30k with 4 packs of maggi, 1500 each")
            )
        )
        assert "Heads up:" in wa.sent_texts[1]["body"]
        assert ledger.get_daily_summary(phone).total_sales == 72000

        # 1 UNDO removes BOTH duplicate entries from wamid.batch2 -> back to exact ₦36,000!
        asyncio.run(clerka_app.process_incoming_message(_text_msg(phone, "wamid.u1", "Undo")))
        undo_body = wa.sent_texts[2]["body"]
        assert "Last 2 Entries Cancelled" in undo_body
        assert "Tomato" in undo_body
        assert "Maggi (4 packs)" in undo_body
        summary = ledger.get_daily_summary(phone)
        assert summary.sales_count == 2
        assert summary.total_sales == 36000
        print("PASS: test_12_undo_cancels_entire_multi_entry_message")
    finally:
        _cleanup(ledger, tmp_db)


def test_13_targeted_single_item_undo() -> None:
    tmp_db = ROOT / "tests" / "_tmp_v07_undo_one.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        tomato_and_maggi = LedgerBatch(
            entries=[
                LedgerEntry(
                    intent="sale",
                    item="Tomato",
                    total_amount=30000,
                    amount_paid=30000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="I sold tomato for 30k with 4 packs of maggi, 1500 each",
                ),
                LedgerEntry(
                    intent="sale",
                    item="Maggi",
                    quantity=4,
                    unit="packs",
                    total_amount=6000,
                    amount_paid=6000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="I sold tomato for 30k with 4 packs of maggi, 1500 each",
                ),
            ]
        )
        brain = SequenceBrain([tomato_and_maggi, tomato_and_maggi])
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"

        # 1. Log 2 entries -> Undo ONLY item #2 ('Undo 2') -> keeps Tomato (₦30,000), removes Maggi!
        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "wamid.t1", "I sold tomato for 30k with 4 packs of maggi, 1500 each")
            )
        )
        asyncio.run(clerka_app.process_incoming_message(_text_msg(phone, "wamid.u2", "Undo 2")))
        body_u2 = wa.sent_texts[1]["body"]
        assert "Entry Cancelled" in body_u2
        assert "Maggi (4 packs)" in body_u2
        assert "₦30,000" in body_u2
        s1 = ledger.get_daily_summary(phone)
        assert s1.sales_count == 1 and s1.total_sales == 30000

        # 2. Log 2 more entries -> 'Undo tomato' removes ONLY Tomato, keeps Maggi (₦6,000)!
        asyncio.run(
            clerka_app.process_incoming_message(
                _text_msg(phone, "wamid.t2", "I sold tomato for 30k with 4 packs of maggi, 1500 each")
            )
        )
        asyncio.run(clerka_app.process_incoming_message(_text_msg(phone, "wamid.ut", "Undo tomato")))
        body_ut = wa.sent_texts[3]["body"]
        assert "Removed:* Tomato — ₦30,000" in body_ut
        s2 = ledger.get_daily_summary(phone)
        assert s2.sales_count == 2 and s2.total_sales == 36000

        # 3. Non-existent target ('Undo banana') -> Entry Not Found, does NOT delete anything!
        asyncio.run(clerka_app.process_incoming_message(_text_msg(phone, "wamid.ub", "Undo banana")))
        assert "Entry Not Found" in wa.sent_texts[4]["body"]
        assert ledger.get_daily_summary(phone).total_sales == 36000
        print("PASS: test_13_targeted_single_item_undo")
    finally:
        _cleanup(ledger, tmp_db)


def test_14_swipe_to_reply_undo_and_edit() -> None:
    from datetime import datetime, timedelta, timezone
    from clerka.db import Transaction

    tmp_db = ROOT / "tests" / "_tmp_v08_swipe.db"
    ledger: Optional[ClerkaLedger] = None
    try:
        rice_50k = LedgerBatch(
            entries=[
                LedgerEntry(
                    intent="sale",
                    item="Rice",
                    quantity=1,
                    unit="bag",
                    total_amount=50000,
                    amount_paid=50000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="Sold 1 bag of rice 50k",
                )
            ]
        )
        rice_60k = LedgerBatch(
            entries=[
                LedgerEntry(
                    intent="sale",
                    item="Rice",
                    quantity=1,
                    unit="bag",
                    total_amount=60000,
                    amount_paid=60000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="Sold 1 bag of rice 60k",
                )
            ]
        )
        tomato_maggi = LedgerBatch(
            entries=[
                LedgerEntry(
                    intent="sale",
                    item="Tomato",
                    total_amount=30000,
                    amount_paid=30000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="Tomato 30k and 4 maggi 6k",
                ),
                LedgerEntry(
                    intent="sale",
                    item="Maggi",
                    quantity=4,
                    unit="packs",
                    total_amount=6000,
                    amount_paid=6000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="Tomato 30k and 4 maggi 6k",
                ),
            ]
        )
        edit_intent = LedgerBatch(
            entries=[
                LedgerEntry(
                    intent="edit_last",
                    language="en",
                    confidence="high",
                    transcript="Change it to 75k",
                )
            ]
        )
        rice_75k = LedgerBatch(
            entries=[
                LedgerEntry(
                    intent="sale",
                    item="Rice",
                    quantity=1,
                    unit="bag",
                    total_amount=75000,
                    amount_paid=75000,
                    balance_owed=0,
                    language="en",
                    confidence="high",
                    transcript="Sold 1 bag of rice 75k",
                )
            ]
        )

        brain = SequenceBrain([rice_50k, tomato_maggi, rice_60k, edit_intent, rice_75k])
        ledger, wa = _setup_env(tmp_db, brain)
        phone = "2347081127005"

        # Log 3 messages: Rice 50k (old!), Tomato+Maggi 36k, Rice 60k (newest!)
        asyncio.run(clerka_app.process_incoming_message(_text_msg(phone, "wamid.old_rice", "Rice 50k")))
        bot_old_rice_id = wa.sent_texts[0]["bot_id"]

        asyncio.run(clerka_app.process_incoming_message(_text_msg(phone, "wamid.mid_batch", "Tomato 30k and 4 maggi 6k")))
        bot_mid_batch_id = wa.sent_texts[1]["bot_id"]

        asyncio.run(clerka_app.process_incoming_message(_text_msg(phone, "wamid.new_rice", "Rice 60k")))
        assert ledger.get_daily_summary(phone).total_sales == 146000

        # 1. Swipe-reply 'Undo 2' on Clerka's older 2-item receipt -> removes ONLY Maggi (₦6k)!
        swipe_u2 = {**_text_msg(phone, "wamid.sw1", "Undo 2"), "context": {"id": bot_mid_batch_id}}
        asyncio.run(clerka_app.process_incoming_message(swipe_u2))
        assert "Maggi (4 packs)" in wa.sent_texts[3]["body"]
        assert ledger.get_daily_summary(phone).total_sales == 140000

        # 2. Swipe-reply 'Undo' on trader's own older 'wamid.old_rice' -> removes ONLY ₦50k Rice, keeps newer ₦60k Rice!
        swipe_old = {**_text_msg(phone, "wamid.sw2", "Undo"), "context": {"id": "wamid.old_rice"}}
        asyncio.run(clerka_app.process_incoming_message(swipe_old))
        assert "₦50,000" in wa.sent_texts[4]["body"]
        assert ledger.get_daily_summary(phone).total_sales == 90000  # 30k Tomato + 60k newer Rice!

        # 3. Swipe-reply 'Undo' AGAIN on the same already-cancelled bubble -> 'Already Cancelled', untouched!
        swipe_again = {**_text_msg(phone, "wamid.sw3", "Undo"), "context": {"id": bot_old_rice_id}}
        asyncio.run(clerka_app.process_incoming_message(swipe_again))
        assert "Already Cancelled" in wa.sent_texts[5]["body"]
        assert ledger.get_daily_summary(phone).total_sales == 90000

        # 4. Backdate newer Rice 60k to 2 hours ago, then swipe-reply 'Change it to 75k' -> bypasses 15m cap & preserves timestamp!
        old_ts = datetime.now(timezone.utc) - timedelta(hours=2)
        with ledger.session_factory() as session:
            tx = session.query(Transaction).filter(Transaction.whatsapp_message_id == "wamid.new_rice").one()
            tx.created_at = old_ts
            session.commit()

        swipe_edit = {**_text_msg(phone, "wamid.sw4", "Change it to 75k"), "context": {"id": "wamid.new_rice"}}
        asyncio.run(clerka_app.process_incoming_message(swipe_edit))
        assert "Entry Updated" in wa.sent_texts[6]["body"]
        assert "₦75,000" in wa.sent_texts[6]["body"]
        assert ledger.get_daily_summary(phone).total_sales == 105000  # 30k Tomato + 75k edited Rice!

        # Verify preserved timestamp on the edited row
        with ledger.session_factory() as session:
            edited = session.query(Transaction).filter(Transaction.whatsapp_message_id == "wamid.sw4").one()
            assert edited.created_at.replace(tzinfo=timezone.utc) == old_ts
        print("PASS: test_14_swipe_to_reply_undo_and_edit")
    finally:
        _cleanup(ledger, tmp_db)


if __name__ == "__main__":
    test_1_itemized_summary()
    test_2_multi_query_single_reply()
    test_3_smart_edit_last_one_step()
    test_4_pending_draft_and_clean_followup()
    test_5_send_reminder_intent()
    test_6_pending_draft_expiry_and_clear_on_unrelated()
    test_7_edit_last_rejects_old_entry()
    test_8_itemized_list_capped_at_15_most_recent()
    test_9_nigerian_title_and_spelling_matching()
    test_10_synthesized_followup_and_partial_batch_draft()
    test_11_three_minute_soft_duplicate_warning()
    test_12_undo_cancels_entire_multi_entry_message()
    test_13_targeted_single_item_undo()
    test_14_swipe_to_reply_undo_and_edit()
    print("\nALL 14 v0.8.0 TESTS PASSED!")
