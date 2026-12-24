"""Automated local tests for Phase 2 + Phase 3 FastAPI WhatsApp webhook."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import app as clerka_app
from clerka.ledger import ClerkaLedger
from clerka.schema import LedgerEntry


def _make_whatsapp_payload(msg: dict) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA_ID",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": "123456789"},
                            "messages": [msg],
                        },
                    }
                ],
            }
        ],
    }


def run_all_tests() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    os.environ["WHATSAPP_VERIFY_TOKEN"] = "clerka_test_secret"
    os.environ.pop("WHATSAPP_APP_SECRET", None)
    clerka_app._SEEN_IDS_ORDER.clear()
    clerka_app._SEEN_IDS_SET.clear()

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "webhook_test.db"
        ledger = ClerkaLedger(database_url=f"sqlite:///{db_path.as_posix()}")
        clerka_app._ledger = ledger

        client = TestClient(clerka_app.app)

        # 1. Health check
        r = client.get("/health")
        assert r.status_code == 200 and r.json()["status"] == "ok", r.text
        print("[PASS] GET /health")

        # 2. Webhook verification (valid token)
        r = client.get(
            "/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "clerka_test_secret",
                "hub.challenge": "987654321",
            },
        )
        assert r.status_code == 200 and r.text == "987654321", (r.status_code, r.text)
        print("[PASS] GET /webhook (valid verify token)")

        # 3. Webhook verification (wrong token -> 403)
        r = client.get(
            "/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong_token",
                "hub.challenge": "987654321",
            },
        )
        assert r.status_code == 403, r.status_code
        print("[PASS] GET /webhook (rejects bad verify token)")

        mock_wa = MagicMock()
        mock_wa.is_configured = True
        mock_wa.mark_as_read = AsyncMock(return_value=None)
        mock_wa.send_text_message = AsyncMock(return_value={"messages": [{"id": "wamid.out1"}]})
        mock_wa.download_media = AsyncMock(return_value=(b"OggSfakeaudio", "audio/ogg; codecs=opus"))
        clerka_app._wa_client = mock_wa

        mock_brain = MagicMock()
        mock_brain.parse_audio_bytes.return_value = LedgerEntry(
            intent="sale",
            transcript="Na sayar da shinkafa buhu biyu a dubu dari da sittin, Malam Bala ya biya dubu dari.",
            item="Shinkafa",
            quantity=2,
            unit="buhu",
            total_amount=160000,
            amount_paid=100000,
            balance_owed=60000,
            customer_name="Malam Bala",
            payment_method="partial",
            language="ha",
            confidence="high",
        )
        clerka_app._brain = mock_brain

        # 4. Audio voice note end-to-end webhook -> DB save -> Hausa receipt with Today's Sales
        audio_payload = _make_whatsapp_payload(
            {
                "from": "2348012345678",
                "id": "wamid.audio1",
                "timestamp": "1735000000",
                "type": "audio",
                "audio": {"id": "media_999", "mime_type": "audio/ogg; codecs=opus"},
            }
        )
        r = client.post("/webhook", json=audio_payload)
        assert r.status_code == 200 and r.json()["queued"] == "1", r.text
        mock_wa.download_media.assert_awaited_once_with("media_999")
        mock_brain.parse_audio_bytes.assert_called_once_with(b"OggSfakeaudio", "audio/ogg; codecs=opus")
        mock_wa.send_text_message.assert_awaited_once()
        sent_kwargs = mock_wa.send_text_message.await_args.kwargs
        assert sent_kwargs["to"] == "2348012345678"
        assert "₦160,000" in sent_kwargs["body"] and "Malam Bala" in sent_kwargs["body"]
        assert "Cinikin yau:" in sent_kwargs["body"]
        print("[PASS] POST /webhook (audio -> brain -> DB -> Hausa receipt reply)")

        # 5. Deduplication
        r = client.post("/webhook", json=audio_payload)
        assert r.status_code == 200 and r.json()["queued"] == "0", r.text
        assert mock_wa.send_text_message.await_count == 1
        print("[PASS] POST /webhook (deduplicates retried Meta message IDs)")

        # 6. Zero-AI instant SOKE shortcut actually cancels the saved sale + rolls back bashi!
        mock_brain.parse_text.reset_mock()
        mock_wa.send_text_message.reset_mock()
        soke_payload = _make_whatsapp_payload(
            {
                "from": "2348012345678",
                "id": "wamid.soke1",
                "timestamp": "1735000010",
                "type": "text",
                "text": {"body": "SOKE"},
            }
        )
        r = client.post("/webhook", json=soke_payload)
        assert r.status_code == 200 and r.json()["queued"] == "1"
        mock_brain.parse_text.assert_not_called()
        undo_body = mock_wa.send_text_message.await_args.kwargs["body"]
        assert "An Soke" in undo_body and "Shinkafa" in undo_body
        assert ledger.get_debtors("2348012345678") == []
        print("[PASS] POST /webhook (instant zero-AI SOKE rolls back DB & bashi)")

        # 7. Status-only webhook cleanly ignored
        mock_wa.send_text_message.reset_mock()
        status_payload = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.out1", "status": "read"}]}}]}],
        }
        r = client.post("/webhook", json=status_payload)
        assert r.status_code == 200 and r.json()["queued"] == "0"
        mock_wa.send_text_message.assert_not_awaited()
        print("[PASS] POST /webhook (ignores delivery/read status callbacks)")

        print("\nALL 7 WEBHOOK TESTS PASSED!")
        ledger.engine.dispose()


if __name__ == "__main__":
    run_all_tests()
