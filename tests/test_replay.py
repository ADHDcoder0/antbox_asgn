"""Tests for Stretch 6A: editing and replaying quarantined records through ingest.py."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import exceptions
import ingest


def _bootstrap(tmp_path: Path) -> tuple[Path, Path]:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)
    return data_dir, db_path


def test_replay_fixed_order_loads_and_updates_counts(tmp_path: Path) -> None:
    data_dir, db_path = _bootstrap(tmp_path)
    fx_rates = ingest.load_fx_rates(data_dir / "fx_rates.csv")

    with sqlite3.connect(db_path) as conn:
        q_id, raw_text = conn.execute(
            "SELECT id, raw_text FROM quarantine WHERE raw_text LIKE 'ORD-9001,%'"
        ).fetchone()
        fixed_text = raw_text.replace("yesterday", "2026-12-31")

        result = ingest.replay_quarantined_record(conn, q_id, fixed_text, fx_rates)
        assert result["ok"] is True
        assert result["outcome"] == "loaded"

        # Order now exists in orders table
        row = conn.execute(
            "SELECT promised_date, value_cents FROM orders WHERE order_id = 'ORD-9001'"
        ).fetchone()
        assert row == ("2026-12-31", 50000)

        # Quarantine status updated to replayed, open count dropped from 11 to 10
        assert (
            conn.execute("SELECT status FROM quarantine WHERE id = ?", (q_id,)).fetchone()[0]
            == "replayed"
        )
        assert exceptions.get_dashboard_kpis(conn)["quarantined_count"] == 10

        # Second replay attempt on same row is rejected cleanly
        second = ingest.replay_quarantined_record(conn, q_id, fixed_text, fx_rates)
        assert second["ok"] is False
        assert second["outcome"] == "already_replayed"


def test_replay_fixed_tracking_event_and_invoice(tmp_path: Path) -> None:
    data_dir, db_path = _bootstrap(tmp_path)
    fx_rates = ingest.load_fx_rates(data_dir / "fx_rates.csv")

    with sqlite3.connect(db_path) as conn:
        # Fix EVT-9002 (LostInSpace -> InTransit)
        q_evt_id, evt_raw = conn.execute(
            "SELECT id, raw_text FROM quarantine WHERE raw_text LIKE '%EVT-9002%'"
        ).fetchone()
        evt_obj = json.loads(evt_raw)
        evt_obj["status"] = "InTransit"
        res_evt = ingest.replay_quarantined_record(conn, q_evt_id, json.dumps(evt_obj), fx_rates)
        assert res_evt["ok"] is True
        assert (
            conn.execute("SELECT status FROM events WHERE event_id = 'EVT-9002'").fetchone()
            == ("InTransit",)
        )

        # Fix INV-9001 (TBD -> 50.00)
        q_inv_id, inv_raw = conn.execute(
            "SELECT id, raw_text FROM quarantine WHERE raw_text LIKE 'INV-9001,%'"
        ).fetchone()
        fixed_inv = inv_raw.replace(",TBD,", ",50.00,")
        res_inv = ingest.replay_quarantined_record(conn, q_inv_id, fixed_inv, fx_rates)
        assert res_inv["ok"] is True
        assert (
            conn.execute("SELECT amount_cents FROM invoices WHERE invoice_id = 'INV-9001'").fetchone()
            == (5000,)
        )


def test_failed_replay_reports_reason_without_cluttering_quarantine(tmp_path: Path) -> None:
    data_dir, db_path = _bootstrap(tmp_path)
    fx_rates = ingest.load_fx_rates(data_dir / "fx_rates.csv")

    with sqlite3.connect(db_path) as conn:
        before_q_count = conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0]
        q_id, raw_text = conn.execute(
            "SELECT id, raw_text FROM quarantine WHERE raw_text LIKE 'ORD-9001,%'"
        ).fetchone()

        # Still invalid date -> rejected, quarantine table count unchanged, row stays open
        bad_edit = raw_text.replace("yesterday", "12/25/2026")
        res = ingest.replay_quarantined_record(conn, q_id, bad_edit, fx_rates)
        assert res["ok"] is False
        assert "12/25/2026" in res["message"]
        assert conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0] == before_q_count
        assert (
            conn.execute("SELECT status FROM quarantine WHERE id = ?", (q_id,)).fetchone()[0]
            == "open"
        )

        # Invalid JSON on tracking quarantine row -> rejected cleanly
        q_evt_id = conn.execute(
            "SELECT id FROM quarantine WHERE source = 'tracking' LIMIT 1"
        ).fetchone()[0]
        bad_json = ingest.replay_quarantined_record(conn, q_evt_id, "{not valid json", fx_rates)
        assert bad_json["ok"] is False
        assert "Invalid JSON" in bad_json["message"]
        assert conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0] == before_q_count
