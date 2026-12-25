"""Automated tests for Clerka v0.6.0: Cash/Transfer split, Multi-tx, Fuzzy debt, Timeframes, Personalization."""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as clerka_app
from clerka.db import Transaction
from clerka.formatter import (
    format_daily_summary,
    format_debtor_list,
    format_welcome_message,
    format_whatsapp_reply,
)
from clerka.ledger import WAT, ClerkaLedger
from clerka.schema import LedgerEntry


def run_v06_tests() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "v06_test.db"
        ledger = ClerkaLedger(database_url=f"sqlite:///{db_path.as_posix()}")
        phone = "2347081127005"
        ledger.admin_upsert_shop(phone, shop_name="Tekshek Provision shop", owner_name="Abdallah", plan="pilot")

        # 1. Cash vs Transfer/POS split (exact 24k cash + 40k transfer/20k bashi + 15k expense)
        s_cash = LedgerEntry(
            intent="sale",
            transcript="Sold 3 cartons Indomie 24,000 cash",
            item="Indomie",
            quantity=3,
            unit="cartons",
            total_amount=24000,
            amount_paid=24000,
            balance_owed=0,
            payment_method="cash",
            payment_channel="cash",
            language="en",
            confidence="high",
        )
        s_transfer_partial = LedgerEntry(
            intent="sale",
            transcript="Miss Ade bought 4 yards of lace for 60,000, transferred 40,000, owes 20,000",
            item="Lace",
            quantity=4,
            unit="yards",
            total_amount=60000,
            amount_paid=40000,
            balance_owed=20000,
            customer_name="Miss Ade",
            payment_method="partial",
            payment_channel="transfer",
            language="en",
            confidence="high",
        )
        e_fuel = LedgerEntry(
            intent="expense",
            transcript="Bought generator fuel 15,000 cash",
            item="Generator fuel",
            total_amount=15000,
            amount_paid=15000,
            payment_method="cash",
            payment_channel="cash",
            language="en",
            confidence="high",
        )
        ledger.record_entry(phone, s_cash, "m1")
        ledger.record_entry(phone, s_transfer_partial, "m2")
        ledger.record_entry(phone, e_fuel, "m3")

        summary = ledger.get_daily_summary(phone, timeframe="today")
        assert summary.total_sales == 84000
        assert summary.cash_collected == 24000
        assert summary.transfer_pos_collected == 40000
        assert summary.new_bashi == 20000
        assert summary.total_expenses == 15000
        assert summary.net_cash_in_hand == 49000
        assert summary.shop_name == "Tekshek Provision shop"

        sum_card = format_daily_summary(summary, language="en")
        assert "Tekshek Provision shop" in sum_card
        assert "Cash Received:* ₦24,000" in sum_card
        assert "Transfer / POS:* ₦40,000" in sum_card
        print("[PASS] 1. Cash vs Transfer/POS split & Shop Name header verified")

        # 2. Multi-transaction voice note batch
        batch = [
            LedgerEntry(
                intent="sale",
                transcript="batch",
                item="Shinkafa",
                total_amount=80000,
                amount_paid=80000,
                payment_method="cash",
                payment_channel="cash",
                language="ha",
                confidence="high",
            ),
            LedgerEntry(
                intent="sale",
                transcript="batch",
                item="Sukari",
                total_amount=75000,
                amount_paid=0,
                balance_owed=75000,
                customer_name="Malam Musa",
                payment_method="credit",
                language="ha",
                confidence="high",
            ),
            LedgerEntry(
                intent="expense",
                transcript="batch",
                item="Pure water",
                total_amount=1000,
                amount_paid=1000,
                payment_method="cash",
                language="ha",
                confidence="high",
            ),
        ]
        batch_reply = clerka_app._execute_ledger_batch(ledger, phone, batch, "m_batch1")
        assert batch_reply is not None and "An Rubuta Abubuwa 3" in batch_reply["body"]
        assert "Shinkafa" in batch_reply["body"] and "Sukari" in batch_reply["body"] and "Pure water" in batch_reply["body"]
        print("[PASS] 2. Multi-transaction voice note saved all 3 entries & returned 1 combined card")

        # 3. Fuzzy debtor matching on repayment ('Musa' -> 'Malam Musa'!)
        repay = LedgerEntry(
            intent="debt_payment",
            transcript="Musa paid 25,000 transfer",
            total_amount=25000,
            amount_paid=25000,
            customer_name="Musa",
            payment_method="transfer",
            payment_channel="transfer",
            language="en",
            confidence="high",
        )
        r_pay = ledger.record_entry(phone, repay, "m_repay1")
        assert r_pay.matched_customer_name == "Malam Musa"
        assert r_pay.customer_remaining_debt == 50000
        debtors = ledger.get_debtors(phone)
        assert len(debtors) == 2  # Malam Musa (50k) & Miss Ade (20k) — NO duplicate 'Musa' row!
        debt_card = format_debtor_list(debtors, language="en", shop_name="Tekshek Provision shop")
        assert "Tekshek Provision shop" in debt_card
        print("[PASS] 3. Fuzzy repayment ('Musa' -> 'Malam Musa') reduced bashi ₦75k -> ₦50k with zero duplicate rows")

        # 4. Yesterday / This Week / This Month timeframes
        yesterday_utc = (datetime.now(WAT) - timedelta(days=1)).astimezone(timezone.utc)
        with ledger.session_factory() as s:
            s.add(
                Transaction(
                    user_phone=phone,
                    whatsapp_message_id="m_yest",
                    intent="sale",
                    item="Old sale",
                    total_amount=50000,
                    amount_paid=50000,
                    balance_owed=0,
                    payment_method="cash",
                    language="ha",
                    transcript="yesterday",
                    created_at=yesterday_utc,
                )
            )
            s.commit()

        y_sum = ledger.get_daily_summary(phone, timeframe="yesterday")
        assert y_sum.total_sales == 50000
        y_card = format_daily_summary(y_sum, language="ha")
        assert "Lissafin Jiya — Tekshek Provision shop" in y_card
        m_sum = ledger.get_daily_summary(phone, timeframe="this_month")
        assert m_sum.total_sales >= 239000  # Today's sales (239k) + possibly yesterday if same month
        print("[PASS] 4. Yesterday & This Month summary timeframes verified")

        # 5. Time-of-day native greetings & low-confidence noisy-audio warning
        morning_ha = format_welcome_message("ha", shop_name="Tekshek", now_wat=datetime(2026, 12, 25, 8, 0, tzinfo=WAT))
        evening_en = format_welcome_message("en", shop_name="Tekshek", now_wat=datetime(2026, 12, 25, 19, 0, tzinfo=WAT))
        assert "Ina kwana, Tekshek!" in morning_ha
        assert "Good evening, Tekshek!" in evening_en

        noisy = s_cash.model_copy(update={"confidence": "low"})
        noisy_reply = format_whatsapp_reply(noisy)
        assert "noisy" in noisy_reply.lower() and "⚠️" in noisy_reply
        print("[PASS] 5. Time-of-day greetings & low-confidence audio warnings verified")

        # 6. Ambiguous debtor guardrail ('Bala' matches BOTH 'Malam Bala' and 'Bala Mai Shayi' -> asks instead of guessing!)
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                transcript="Malam Bala 60k credit",
                item="Rice",
                total_amount=60000,
                amount_paid=0,
                balance_owed=60000,
                customer_name="Malam Bala",
                payment_method="credit",
                language="ha",
                confidence="high",
            ),
            "m_amb1",
        )
        ledger.record_entry(
            phone,
            LedgerEntry(
                intent="sale",
                transcript="Bala Mai Shayi 25k credit",
                item="Sugar",
                total_amount=25000,
                amount_paid=0,
                balance_owed=25000,
                customer_name="Bala Mai Shayi",
                payment_method="credit",
                language="ha",
                confidence="high",
            ),
            "m_amb2",
        )
        amb_pay = LedgerEntry(
            intent="debt_payment",
            transcript="Bala ya biya 20k",
            total_amount=20000,
            amount_paid=20000,
            customer_name="Bala",
            payment_method="cash",
            language="ha",
            confidence="high",
        )
        amb_reply = clerka_app._execute_ledger_action(ledger, phone, amb_pay, "m_amb_pay")
        assert amb_reply is not None and "Wane Bala" in amb_reply["body"]
        assert "Malam Bala" in amb_reply["body"] and "Bala Mai Shayi" in amb_reply["body"]
        assert not ledger.is_message_processed("m_amb_pay")  # Neither debtor's balance was touched!
        print("[PASS] 6. Ambiguous debtor guardrail asked which Bala paid without touching balances")

        # 7. Stretched greetings ('Hiii!', 'Sannuuu') + voice greeting intent + POS unsupported guardrail
        assert clerka_app._detect_greeting_language("Hiii!!!") == "en"
        assert clerka_app._detect_greeting_language("Helloooo") == "en"
        assert clerka_app._detect_greeting_language("Sannuuu") == "ha"

        pos_entry = LedgerEntry(
            intent="pos_unsupported",
            transcript="POS float 98000 cash 123600 opay",
            language="en",
            confidence="high",
        )
        pos_reply = clerka_app._execute_ledger_action(ledger, phone, pos_entry, "m_pos1")
        assert pos_reply is not None and "POS Float Tracking Coming Soon" in pos_reply["body"]
        assert not ledger.is_message_processed("m_pos1")

        greet_entry = LedgerEntry(
            intent="greeting", transcript="Hello how does this work", language="en", confidence="high"
        )
        greet_reply = clerka_app._execute_ledger_action(ledger, phone, greet_entry, "m_grt1")
        assert greet_reply is not None and "Tekshek Provision shop" in greet_reply["body"]

        # 8. Multi-entry with cut-off incomplete_note
        cut_reply = clerka_app._execute_ledger_batch(
            ledger,
            phone,
            batch[:2],
            "m_cut1",
            incomplete_note="How much did your dad collect?",
        )
        assert cut_reply is not None and "How much did your dad collect?" in cut_reply["body"]
        print("[PASS] 7. Stretched greetings, voice greeting, POS guardrail & cut-off note verified")

        print("\nALL 7 V0.6.1 UPGRADE TESTS PASSED!")
        ledger.engine.dispose()


if __name__ == "__main__":
    run_v06_tests()
