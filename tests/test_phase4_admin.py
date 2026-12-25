"""Automated tests for v0.5.0: 3-way language mirroring, onboarding, gating, and Admin Panel."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import app as clerka_app
from clerka.formatter import format_whatsapp_reply
from clerka.ledger import ClerkaLedger
from clerka.schema import LedgerEntry


def _payload(msg: dict, profile_name: str = "Ibrahim Musa") -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "contacts": [{"wa_id": msg["from"], "profile": {"name": profile_name}}],
                            "messages": [msg],
                        }
                    }
                ]
            }
        ],
    }


def run_tests() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    # 1. Pure English reply has ZERO Hausa words (no Bashi, no SOKE)
    en_sale = LedgerEntry(
        intent="sale",
        transcript="Sold 4 yards of lace for 60,000, Miss Ade paid 40,000.",
        item="Lace",
        quantity=4,
        unit="yards",
        total_amount=60000,
        amount_paid=40000,
        balance_owed=20000,
        customer_name="Miss Ade",
        payment_method="partial",
        language="en",
        confidence="high",
    )
    en_text = format_whatsapp_reply(en_sale)
    assert "Balance Owed:" in en_text and "Bashi" not in en_text and "SOKE" not in en_text
    print("[PASS] 1. Pure English replies contain 100% English (no Hausa translation clutter)")

    # 2. Mixed Hausa/English reply blends cleanly
    mixed_sale = en_sale.model_copy(update={"language": "mixed"})
    mixed_text = format_whatsapp_reply(mixed_sale)
    assert "Sale Logged (An Rubuta)" in mixed_text and "Bashi:" in mixed_text and "SOKE" in mixed_text
    print("[PASS] 2. Code-switched 'mixed' replies blend Hausa & English naturally")

    # 3. Pure Hausa reply is 100% native Hausa
    ha_sale = en_sale.model_copy(update={"language": "ha"})
    ha_text = format_whatsapp_reply(ha_sale)
    assert "An Rubuta Ciniki" in ha_text and "Aika da kalmar *SOKE*" in ha_text
    print("[PASS] 3. Pure Hausa replies remain 100% native Hausa")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "phase4_test.db"
        ledger = ClerkaLedger(database_url=f"sqlite:///{db_path.as_posix()}")

        os.environ["ADMIN_API_KEY"] = "test_admin_secret"
        os.environ["CLERKA_INVITE_ONLY"] = "false"
        os.environ["VERCEL"] = "1"
        clerka_app._SEEN_IDS_ORDER.clear()
        clerka_app._SEEN_IDS_SET.clear()
        clerka_app._ledger = ledger

        mock_wa = MagicMock()
        mock_wa.is_configured = True
        mock_wa.mark_as_read = AsyncMock(return_value=None)
        mock_wa.send_text_message = AsyncMock(return_value={"messages": [{"id": "wamid.out"}]})
        mock_wa.send_cta_url_message = AsyncMock(return_value={"messages": [{"id": "wamid.cta"}]})
        mock_wa.send_template_message = AsyncMock(return_value={"messages": [{"id": "wamid.tpl"}]})
        clerka_app._wa_client = mock_wa

        client = TestClient(clerka_app.app)

        # 4. Pilot user says 'Hi' -> Pure English welcome + asks shop name (NOT blocked!)
        phone = "2348099988877"
        r = client.post(
            "/webhook",
            json=_payload(
                {"from": phone, "id": "wamid.hi", "type": "text", "text": {"body": "Hi"}},
                profile_name="Alhaji Bello",
            ),
        )
        assert r.status_code == 200
        body = mock_wa.send_text_message.await_args.kwargs["body"]
        assert "Welcome to Clerka" in body and "shop name" in body and "Barka da zuwa" not in body
        print("[PASS] 4. New English pilot user gets instant English welcome + shop-name onboarding")

        # 5. Trader replies with their shop name -> Saved to DB!
        mock_wa.send_text_message.reset_mock()
        r = client.post(
            "/webhook",
            json=_payload(
                {"from": phone, "id": "wamid.shop", "type": "text", "text": {"body": "Bello Fabrics"}},
                profile_name="Alhaji Bello",
            ),
        )
        assert r.status_code == 200
        body = mock_wa.send_text_message.await_args.kwargs["body"]
        assert "Shop Registered: Bello Fabrics" in body
        user = ledger.get_user(phone)
        assert user is not None and user.shop_name == "Bello Fabrics" and user.owner_name == "Alhaji Bello"
        assert user.status == "trial" and user.monthly_limit == 150
        print("[PASS] 5. Shop name + WhatsApp profile name saved automatically to Neon/DB")

        # 5b. Returning registered shop says 'Hello' -> Personalized 'Welcome back, Bello Fabrics!'
        mock_wa.send_text_message.reset_mock()
        r = client.post(
            "/webhook",
            json=_payload(
                {"from": phone, "id": "wamid.hello2", "type": "text", "text": {"body": "Hello"}},
                profile_name="Alhaji Bello",
            ),
        )
        assert r.status_code == 200
        body2 = mock_wa.send_text_message.await_args.kwargs["body"]
        assert "Bello Fabrics!" in body2 and any(
            g in body2 for g in ("Good morning", "Good afternoon", "Good evening")
        )
        print("[PASS] 5b. Returning shop gets personalized time-of-day greeting with shop name")

        # 6. Admin Panel HTML & Admin APIs (block -> rejected -> activate pro -> allowed)
        r_ui = client.get("/admin")
        assert r_ui.status_code == 200 and "Clerka Admin Panel" in r_ui.text

        # Block the user via POST /admin/shops
        r_blk = client.post(
            "/admin/shops",
            headers={"X-Admin-Key": "test_admin_secret"},
            json={"phone": phone, "plan": "trial", "status": "blocked"},
        )
        assert r_blk.status_code == 200 and r_blk.json()["status"] == "blocked"

        # Blocked user gets polite paused message
        mock_wa.send_text_message.reset_mock()
        client.post(
            "/webhook",
            json=_payload({"from": phone, "id": "wamid.blk1", "type": "text", "text": {"body": "SUMMARY"}}),
        )
        assert "Account Paused" in mock_wa.send_text_message.await_args.kwargs["body"]
        print("[PASS] 6. Admin Panel blocked user cleanly")

        # Activate Shop Pro via POST /admin/shops -> Access restored!
        r_pro = client.post(
            "/admin/shops",
            headers={"X-Admin-Key": "test_admin_secret"},
            json={"phone": phone, "plan": "pro", "status": "active"},
        )
        assert r_pro.status_code == 200 and r_pro.json()["monthly_limit"] == 500
        stats = client.get("/admin/stats", headers={"X-Admin-Key": "test_admin_secret"}).json()
        assert stats["total_shops"] == 1 and stats["shops"][0]["shop_name"] == "Bello Fabrics"
        print("[PASS] 7. Admin Panel upgraded shop to Pro (500 logs) & stats show shop + owner")

        # 7b. 1-Click Admin WhatsApp Invite button (POST /admin/shops/invite)
        r_inv = client.post(
            "/admin/shops/invite",
            headers={"X-Admin-Key": "test_admin_secret"},
            json={"phone": phone},
        )
        assert r_inv.status_code == 200 and r_inv.json()["status"] == "sent"
        mock_wa.send_template_message.assert_awaited_once_with(
            to=phone, template_name="hello_world", language_code="en_US"
        )
        print("[PASS] 7b. Admin 1-click Invite sends hello_world template cleanly")

        # 8. Monthly quota gating check
        ledger.admin_upsert_shop(phone, plan="starter", status="active", monthly_limit=1)
        ledger.record_entry(phone, en_sale, whatsapp_message_id="wamid.tx1")
        limit_res = clerka_app._execute_ledger_action(ledger, phone, en_sale, "wamid.tx2")
        assert limit_res is not None and "Monthly Limit Reached" in limit_res["body"]
        print("[PASS] 8. Monthly quota gate cleanly stops logging once plan limit is reached")

        print("\nALL 8 PHASE 4 ADMIN, ONBOARDING & LANGUAGE TESTS PASSED!")
        ledger.engine.dispose()


if __name__ == "__main__":
    run_tests()
