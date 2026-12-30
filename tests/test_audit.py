"""Tests for Stretch 6B: Approve Dispute, Mark Resolved, and Escalate audit_log persistence."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import exceptions
import ingest


def _bootstrap_db(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)
    return db_path


def test_record_and_query_audit_actions(tmp_path: Path) -> None:
    db_path = _bootstrap_db(tmp_path)
    with sqlite3.connect(db_path) as conn:
        exc_id_1 = conn.execute(
            "SELECT id FROM exceptions WHERE order_id = 'ORD-2001'"
        ).fetchone()[0]
        exc_id_2 = conn.execute(
            "SELECT id FROM exceptions WHERE invoice_id = 'INV-2008'"
        ).fetchone()[0]

        id1 = exceptions.record_audit_action(conn, exc_id_1, "Escalate", "Paged carrier rep")
        id2 = exceptions.record_audit_action(conn, exc_id_2, "Approve Dispute", "Sent to BOLT")
        id3 = exceptions.record_audit_action(conn, exc_id_2, "Mark Resolved", "Credit note received")

        assert id1 < id2 < id3

        latest = exceptions.get_latest_audit_actions(conn)
        assert latest == {
            exc_id_1: "Escalate",
            exc_id_2: "Mark Resolved",
        }

        # Global log is newest-first
        all_rows = exceptions.get_audit_log(conn)
        assert [r["action"] for r in all_rows] == [
            "Mark Resolved",
            "Approve Dispute",
            "Escalate",
        ]
        assert all(r["created_at"].endswith("Z") for r in all_rows)

        # Filtered log for exc_id_2
        exc2_rows = exceptions.get_audit_log(conn, exception_id=exc_id_2)
        assert [r["action"] for r in exc2_rows] == ["Mark Resolved", "Approve Dispute"]
        assert exc2_rows[0]["note"] == "Credit note received"


def test_invalid_audit_action_or_unknown_exception_raises(tmp_path: Path) -> None:
    db_path = _bootstrap_db(tmp_path)
    with sqlite3.connect(db_path) as conn:
        exc_id = conn.execute("SELECT id FROM exceptions LIMIT 1").fetchone()[0]

        with pytest.raises(ValueError, match="invalid audit action"):
            exceptions.record_audit_action(conn, exc_id, "Ignore")

        with pytest.raises(ValueError, match="not found"):
            exceptions.record_audit_action(conn, 999999, "Escalate")


def test_audit_log_survives_quarantine_replay_and_rebuild(tmp_path: Path) -> None:
    db_path = _bootstrap_db(tmp_path)
    fx_rates = ingest.load_fx_rates(tmp_path / "data" / "fx_rates.csv")

    with sqlite3.connect(db_path) as conn:
        exc_id_before = conn.execute(
            "SELECT id FROM exceptions WHERE order_id = 'ORD-2001' AND type = 'sla_breach'"
        ).fetchone()[0]
        exceptions.record_audit_action(conn, exc_id_before, "Escalate", "Initial escalation")

        # Replay a quarantined order (which triggers rebuild_exceptions in the UI)
        q_id, raw_text = conn.execute(
            "SELECT id, raw_text FROM quarantine WHERE raw_text LIKE 'ORD-9001,%'"
        ).fetchone()
        res = ingest.replay_quarantined_record(
            conn, q_id, raw_text.replace("yesterday", "2026-12-31"), fx_rates
        )
        assert res["ok"] is True
        exceptions.rebuild_exceptions(conn)

        # Exception ID and audit_log linkage must remain 100% intact
        exc_id_after = conn.execute(
            "SELECT id FROM exceptions WHERE order_id = 'ORD-2001' AND type = 'sla_breach'"
        ).fetchone()[0]
        assert exc_id_after == exc_id_before
        assert exceptions.get_latest_audit_actions(conn)[exc_id_after] == "Escalate"

        log_entries = exceptions.get_audit_log(conn)
        assert len(log_entries) == 1
        assert log_entries[0]["order_id"] == "ORD-2001"
        assert log_entries[0]["exception_type"] == "sla_breach"

        dangling = conn.execute(
            "SELECT COUNT(*) FROM audit_log a "
            "LEFT JOIN exceptions e ON e.id = a.exception_id WHERE e.id IS NULL"
        ).fetchone()[0]
        assert dangling == 0
