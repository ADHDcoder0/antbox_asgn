"""Tests for Milestone 5: top-3 diagnoses, template emails, and DB grounding checks."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import emails
import exceptions


def _bootstrap_db(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)
    return db_path


def test_top_3_diagnoses_cite_required_fields_and_match_db(tmp_path: Path) -> None:
    db_path = _bootstrap_db(tmp_path)
    with sqlite3.connect(db_path) as conn:
        diagnoses = emails.diagnose_top_exceptions(conn, limit=3)

        assert [d["order_id"] for d in diagnoses] == ["ORD-2001", "ORD-2003", "ORD-2004"]
        assert [d["amount_cents"] for d in diagnoses] == [350000, 280000, 220000]

        for diag in diagnoses:
            text = diag["root_cause"]
            assert diag["order_id"] in text
            assert exceptions.fmt_usd(diag["amount_cents"]) in text
            assert exceptions.fmt_usd(diag["invoiced_cents"]) in text
            assert exceptions.fmt_usd(diag["contracted_cents"]) in text
            emails.verify_grounded_text(conn, text)

        # Confirm exact timestamps are cited
        assert "2026-12-10" in diagnoses[0]["root_cause"]
        assert "2026-12-12T09:15:00Z" in diagnoses[0]["root_cause"]
        assert "2026-12-30T10:00:00Z" in diagnoses[1]["root_cause"]
        assert "2026-12-25T08:00:00Z" in diagnoses[2]["root_cause"]


def test_carrier_dispute_email_matches_database(tmp_path: Path) -> None:
    db_path = _bootstrap_db(tmp_path)
    with sqlite3.connect(db_path) as conn:
        dispute = emails.carrier_dispute_email(conn)

        assert dispute["carrier_code"] == "BOLT"
        assert dispute["invoice_count"] == 3
        assert dispute["total_dispute_cents"] == 239800
        assert "$2,398.00" in dispute["body"]
        assert "INV-2008" in dispute["body"]
        assert "INV-2016" in dispute["body"]
        assert "INV-2012B" in dispute["body"]
        emails.verify_grounded_text(conn, dispute["body"])


def test_customer_update_email_is_customer_safe_and_grounded(tmp_path: Path) -> None:
    db_path = _bootstrap_db(tmp_path)
    with sqlite3.connect(db_path) as conn:
        update = emails.customer_update_email(conn)

        assert update["order_id"] == "ORD-2003"
        assert update["customer_name"] == "Cobalt Electronics"
        body = update["body"]
        assert "ORD-2003" in body
        assert "2026-12-26" in body
        assert "Delayed" in body
        assert "2026-12-30T10:00:00Z" in body

        # Decision #1: never expose internal carrier disputes or billing details
        lowered = body.lower()
        for forbidden in ("overcharge", "dispute", "contracted", "penalty", "inv-", "bolt"):
            assert forbidden not in lowered, f"Customer email leaked internal term: {forbidden}"

        emails.verify_grounded_text(conn, body)


def test_grounding_check_fails_on_tampered_values(tmp_path: Path) -> None:
    db_path = _bootstrap_db(tmp_path)
    with sqlite3.connect(db_path) as conn:
        dispute = emails.carrier_dispute_email(conn)
        update = emails.customer_update_email(conn)

        # Tamper dollar figure by 1 cent -> must fail
        tampered_money = dispute["body"].replace("$2,398.00", "$2,398.01", 1)
        with pytest.raises(ValueError, match="ungrounded dollar figure"):
            emails.verify_grounded_text(conn, tampered_money)

        # Tamper order ID -> must fail
        tampered_order = update["body"].replace("ORD-2003", "ORD-9999", 1)
        with pytest.raises(ValueError, match="ungrounded order_id"):
            emails.verify_grounded_text(conn, tampered_order)

        # Tamper invoice ID -> must fail
        tampered_invoice = dispute["body"].replace("INV-2008", "INV-9999", 1)
        with pytest.raises(ValueError, match="ungrounded invoice_id"):
            emails.verify_grounded_text(conn, tampered_invoice)


def test_diagnose_all_exception_types_cite_dates_and_pass_grounding(tmp_path: Path) -> None:
    db_path = _bootstrap_db(tmp_path)
    with sqlite3.connect(db_path) as conn:
        exc_ids = [
            r[0] for r in conn.execute("SELECT id FROM exceptions ORDER BY id").fetchall()
        ]
        assert len(exc_ids) == 18
        for exc_id in exc_ids:
            diag = emails.diagnose_exception(conn, exc_id)
            text = diag["root_cause"]
            assert "2026-12-" in text, f"Diagnosis for #{exc_id} omitted timestamp/date: {text}"
            for raw_token in ("rate_overcharge", "duplicate_invoice", "cancelled_order", "orphan_invoice"):
                assert raw_token not in text
            emails.verify_grounded_text(conn, text)
