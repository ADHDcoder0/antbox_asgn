"""Tests for Stretch 6B: Approve Dispute, Mark Resolved, and Escalate audit_log persistence."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import exceptions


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
