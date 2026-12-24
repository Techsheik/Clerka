"""Automated end-to-end tests for Phase 3 (Database, Ledger, Summary, Debtors, wa.me, Undo)."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import app as clerka_app
from clerka.formatter import format_daily_summary, format_debtor_list, format_undo_reply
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


def run_phase3_tests() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_clerka.db"
        ledger = ClerkaLedger(database_url=f"sqlite:///{db_path.as_posix()}")
        shop_phone = "2347081127005"

        # 1. Sale with partial bashi (Malam Bala owes 60k)
        sale1 = LedgerEntry(
            intent="sale",
            transcript="Na sayar da shinkafa buhu biyu a dubu dari da sittin, Malam Bala ya biya dubu dari",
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
        r1 = ledger.record_entry(shop_phone, sale1, whatsapp_message_id="wamid.1")
        assert r1.today_sales_total == 160000
        assert r1.customer_remaining_debt == 60000
        print("[PASS] 1. Logged partial credit sale (Malam Bala bashi = ₦60,000)")

        # 2. Cash sale (Indomie 24k)
        sale2 = LedgerEntry(
            intent="sale",
            transcript="Sold 3 cartons of Indomie for 24,000 cash",
            item="Indomie",
            quantity=3,
            unit="cartons",
            total_amount=24000,
            amount_paid=24000,
            balance_owed=0,
            payment_method="cash",
            language="en",
            confidence="high",
        )
        r2 = ledger.record_entry(shop_phone, sale2, whatsapp_message_id="wamid.2")
        assert r2.today_sales_total == 184000
        print("[PASS] 2. Logged cash sale (Today's sales = ₦184,000)")

        # 3. Expense (Man fetur 15k)
        exp1 = LedgerEntry(
            intent="expense",
            transcript="Na sayi man fetur na generator dubu goma sha biyar",
            item="Man fetur na generator",
            total_amount=15000,
            amount_paid=15000,
            payment_method="cash",
            language="ha",
            confidence="high",
        )
        r3 = ledger.record_entry(shop_phone, exp1, whatsapp_message_id="wamid.3")
        assert r3.today_expenses_total == 15000
        print("[PASS] 3. Logged expense (Today's expenses = ₦15,000)")

        # 4. Debt repayment (Malam Bala pays 30k -> remaining 30k)
        pay1 = LedgerEntry(
            intent="debt_payment",
            transcript="Malam Bala ya kawo 30k",
            total_amount=30000,
            amount_paid=30000,
            customer_name="malam  bala",  # test case/spacing normalization
            payment_method="cash",
            language="ha",
            confidence="high",
        )
        r4 = ledger.record_entry(shop_phone, pay1, whatsapp_message_id="wamid.4")
        assert r4.customer_remaining_debt == 30000
        print("[PASS] 4. Debt repayment normalized customer name & reduced bashi ₦60k -> ₦30k")

        # 5. Daily Summary check
        summary = ledger.get_daily_summary(shop_phone)
        assert summary.sales_count == 2
        assert summary.total_sales == 184000
        assert summary.cash_from_sales == 124000
        assert summary.new_bashi == 60000
        assert summary.debt_collected == 30000
        assert summary.total_expenses == 15000
        # Net cash = 124k + 30k - 15k = 139k
        assert summary.net_cash_in_hand == 139000
        summary_msg = format_daily_summary(summary, language="ha")
        assert "₦184,000" in summary_msg and "₦139,000" in summary_msg
        print("[PASS] 5. Daily summary math & Hausa card verified")

        # 6. Debtor list + clickable wa.me reminder link
        debtors = ledger.get_debtors(shop_phone)
        assert len(debtors) == 1 and debtors[0].customer_name == "Malam Bala" and debtors[0].balance == 30000
        debtor_msg = format_debtor_list(debtors, language="ha")
        assert "https://wa.me/?text=" in debtor_msg and "Malam Bala" in debtor_msg
        print("[PASS] 6. Debtor list & free wa.me reminder link verified")

        # 7. SOKE / Undo debt repayment -> Malam Bala's bashi rolls back to 60k!
        undo_res = ledger.undo_last(shop_phone)
        assert undo_res.cancelled is not None and undo_res.cancelled.intent == "debt_payment"
        assert undo_res.customer_remaining_debt == 60000
        undo_msg = format_undo_reply(undo_res, language="ha")
        assert "₦60,000" in undo_msg
        debtors_after_undo = ledger.get_debtors(shop_phone)
        assert debtors_after_undo[0].balance == 60000
        print("[PASS] 7. SOKE undo cleanly restored Malam Bala's bashi back to ₦60,000")

        # 8. Webhook integration with live DB shortcuts (LISSAFI, BASHI, SOKE)
        os.environ["WHATSAPP_VERIFY_TOKEN"] = "clerka_test_secret"
        os.environ.pop("WHATSAPP_APP_SECRET", None)
        clerka_app._SEEN_IDS_ORDER.clear()
        clerka_app._SEEN_IDS_SET.clear()
        clerka_app._ledger = ledger

        mock_wa = MagicMock()
        mock_wa.is_configured = True
        mock_wa.mark_as_read = AsyncMock(return_value=None)
        mock_wa.send_text_message = AsyncMock(return_value={"messages": [{"id": "wamid.out"}]})
        mock_wa.send_cta_url_message = AsyncMock(return_value={"messages": [{"id": "wamid.cta"}]})
        clerka_app._wa_client = mock_wa

        client = TestClient(clerka_app.app)

        # Text shortcut: LISSAFI
        r = client.post(
            "/webhook",
            json=_make_whatsapp_payload(
                {"from": shop_phone, "id": "wamid.sum1", "type": "text", "text": {"body": "LISSAFI"}}
            ),
        )
        assert r.status_code == 200
        sent_body = mock_wa.send_text_message.await_args.kwargs["body"]
        assert "Lissafin Yau" in sent_body and "₦184,000" in sent_body
        print("[PASS] 8. Webhook instant shortcut 'LISSAFI' returned real DB summary")

        # Text shortcut: BASHI (with 1 active debtor -> automatically uses clean native CTA button!)
        mock_wa.send_cta_url_message.reset_mock()
        r = client.post(
            "/webhook",
            json=_make_whatsapp_payload(
                {"from": shop_phone, "id": "wamid.deb1", "type": "text", "text": {"body": "BASHI"}}
            ),
        )
        assert r.status_code == 200
        cta_kwargs = mock_wa.send_cta_url_message.await_args.kwargs
        assert "Malam Bala" in cta_kwargs["body"] and "₦60,000" in cta_kwargs["body"]
        assert cta_kwargs["button_text"] == "📩 Tura Tunatarwa"
        print("[PASS] 9. Webhook 'BASHI' with 1 debtor sent native WhatsApp CTA button (zero visible URL)")

        # 10. Single-customer debt lookup ('Has Malam Bala paid his debt?') + ₦0 guardrail -> Native CTA button!
        fake_zero_payment = LedgerEntry(
            intent="debt_payment",
            transcript="Have Malam Bala paid his debt?",
            total_amount=0,
            amount_paid=0,
            balance_owed=0,
            customer_name="Malam Bala",
            language="en",
            confidence="high",
        )
        reply_zero = clerka_app._execute_ledger_action(
            ledger, shop_phone, fake_zero_payment, "wamid.zero1", public_base_url="https://clerka.ng"
        )
        assert reply_zero is not None and reply_zero["kind"] == "cta"
        assert "Still Owing" in reply_zero["body"] and "₦60,000" in reply_zero["body"]
        assert reply_zero["button_text"] == "📩 Send Reminder"
        assert reply_zero["url"] == f"https://clerka.ng/r/{debtors_after_undo[0].id}"
        assert not ledger.is_message_processed("wamid.zero1")
        print("[PASS] 10. ₦0 guardrail returned native CTA button + clean /r/{id} link")

        # 11. Verify /r/{id} redirect endpoint works cleanly with NO query params (uses shop language!)
        debt_id = debtors_after_undo[0].id
        r_redir = client.get(f"/r/{debt_id}", follow_redirects=False)
        assert r_redir.status_code == 302
        assert r_redir.headers["location"].startswith("https://wa.me/?text=")
        print("[PASS] 11. GET /r/{id} (no query param) cleanly redirects to pre-filled wa.me")

        # 12. Bilingual Welcome message on 'Sannu' / 'Hi'
        mock_wa.send_text_message.reset_mock()
        r = client.post(
            "/webhook",
            json=_make_whatsapp_payload(
                {"from": shop_phone, "id": "wamid.hi1", "type": "text", "text": {"body": "Sannu"}}
            ),
        )
        assert r.status_code == 200
        assert "Barka da zuwa Clerka" in mock_wa.send_text_message.await_args.kwargs["body"]
        print("[PASS] 12. Greeting 'Sannu' sent Hausa/English welcome guide (0 AI tokens)")

        # 13. Protected /admin/stats endpoint + Supabase Postgres URL normalization
        from clerka.db import get_database_url
        assert get_database_url("postgres://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db"
        assert get_database_url("postgresql://u:p@host:5432/db") == "postgresql+psycopg://u:p@host:5432/db"

        os.environ["ADMIN_API_KEY"] = "secret_admin_key"
        assert client.get("/admin/stats").status_code == 403
        stats_resp = client.get("/admin/stats", headers={"X-Admin-Key": "secret_admin_key"})
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["total_shops"] == 1
        assert stats["total_sales_tracked_naira"] == 184000
        assert stats["total_open_bashi_naira"] == 60000
        print("[PASS] 13. /admin/stats auth + metrics & Supabase Postgres URL normalization verified")

        # 14. Single-customer debt lookup after full payoff
        pay_full = LedgerEntry(
            intent="debt_payment",
            transcript="Malam Bala paid 60,000",
            total_amount=60000,
            amount_paid=60000,
            customer_name="Malam Bala",
            language="en",
            confidence="high",
        )
        ledger.record_entry(shop_phone, pay_full, whatsapp_message_id="wamid.payfull")
        q_bala = LedgerEntry(
            intent="query_debtors",
            transcript="Has Malam Bala paid his debt?",
            customer_name="Malam Bala",
            language="en",
            confidence="high",
        )
        reply_cleared = clerka_app._execute_ledger_action(ledger, shop_phone, q_bala, "wamid.qbala")
        assert reply_cleared is not None and reply_cleared["kind"] == "text"
        assert "cleared" in reply_cleared["body"] and "₦0" in reply_cleared["body"]
        print("[PASS] 14. Single-customer lookup confirms Malam Bala cleared his debt (₦0)")

        print("\n--- SAMPLE HAUSA DEBTOR LIST (MULTI-DEBTOR SHORT LINK) ---")
        print(format_debtor_list(debtors, language="ha", public_base_url="https://clerka.ng"))
        print("\nALL 14 PHASE 3+4 TESTS PASSED!")
        ledger.engine.dispose()


if __name__ == "__main__":
    run_phase3_tests()
