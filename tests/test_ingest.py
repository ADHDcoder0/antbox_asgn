"""Tests for Milestone 2: idempotent ingestion, strict parsing, and quarantine."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

import ingest
import seed

FX = {
    "USD": Decimal("1.00"),
    "EUR": Decimal("1.08"),
    "GBP": Decimal("1.27"),
    "INR": Decimal("0.012"),
}

ALL_TABLES = (
    "orders",
    "events",
    "invoices",
    "rate_card",
    "quarantine",
    "exceptions",
    "audit_log",
)


def _table_counts(db_path: Path) -> dict[str, int]:
    with sqlite3.connect(db_path) as conn:
        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ALL_TABLES
        }


# ------------------------------------------------------------------
# Date & timestamp parsing
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-12-20", "2026-12-20"),
        ("15/12/2026", "2026-12-15"),
        ("18-Dec-2026", "2026-12-18"),
        ("2026-12-20T14:30:00Z", "2026-12-20"),
    ],
)
def test_parse_date_valid_formats(raw: str, expected: str) -> None:
    assert ingest.parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["12/25/2026", "2026/12/05", "yesterday", "", "31-Feb-2026"])
def test_parse_date_rejects_invalid_and_ambiguous(raw: str) -> None:
    with pytest.raises(ValueError):
        ingest.parse_date(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-12-17T14:30:00Z", "2026-12-17T14:30:00Z"),
        ("2026-12-17T20:00:00+05:30", "2026-12-17T14:30:00Z"),
        ("2026-12-19T16:45:00", "2026-12-19T16:45:00Z"),
        ("15/12/2026", "2026-12-15T00:00:00Z"),
    ],
)
def test_parse_timestamp_utc_normalises_to_z(raw: str, expected: str) -> None:
    assert ingest.parse_timestamp_utc(raw) == expected


# ------------------------------------------------------------------
# Money parsing & Decimal conversion
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "currency", "expected_cents"),
    [
        ("1234.50", "USD", 123450),
        ("1,234.50", "USD", 123450),
        ("€99.00", "EUR", 10692),
        ("£1,000.00", "GBP", 127000),
        ("50,000.00", "INR", 60000),
        ("0.005", "USD", 1),  # ROUND_HALF_UP boundary
        ("0.004", "USD", 0),
    ],
)
def test_parse_money_cents_valid(raw: str, currency: str, expected_cents: int) -> None:
    assert ingest.parse_money_cents(raw, currency, FX) == expected_cents


@pytest.mark.parametrize(
    ("raw", "currency"),
    [
        ("€500.00", "USD"),  # symbol disagrees with currency
        ("12,34", "USD"),    # invalid grouping
        ("-50.00", "USD"),   # negative
        ("N/A", "USD"),      # non-numeric
        ("100.00", "JPY"),   # unsupported currency
        ("", "USD"),         # empty
    ],
)
def test_parse_money_cents_rejects_invalid(raw: str, currency: str) -> None:
    with pytest.raises(ValueError):
        ingest.parse_money_cents(raw, currency, FX)


# ------------------------------------------------------------------
# End-to-end ingestion, idempotency, conflicts & quarantine
# ------------------------------------------------------------------


def test_ingestion_is_idempotent_and_loses_no_rows(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    seed.generate_all(data_dir)

    report_1 = ingest.ingest_all(data_dir=data_dir, db_path=db_path)
    counts_1 = _table_counts(db_path)

    report_2 = ingest.ingest_all(data_dir=data_dir, db_path=db_path)
    counts_2 = _table_counts(db_path)

    # Every table count must be identical across runs
    assert counts_1 == counts_2
    assert counts_1 == {
        "orders": 73,
        "events": 234,
        "invoices": 76,
        "rate_card": 4,
        "quarantine": 11,
        "exceptions": 0,
        "audit_log": 0,
    }

    # Conservation of records: nothing silently dropped on either run
    for report in (report_1, report_2):
        for source in ("orders", "events", "invoices"):
            s = report[source]
            assert s["loaded"] + s["skipped_duplicate"] + s["quarantined"] == s["total"]

    # Second run loads zero new rows
    assert report_2["rate_card"]["loaded"] == 0
    assert report_2["orders"]["loaded"] == 0
    assert report_2["events"]["loaded"] == 0
    assert report_2["invoices"]["loaded"] == 0

    # Exact duplicates were counted on Run 1 (ORD-1001 and EVT-1001)
    assert report_1["orders"]["skipped_duplicate"] == 1
    assert report_1["events"]["skipped_duplicate"] == 1


def test_first_valid_row_wins_and_conflicts_quarantined(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    seed.generate_all(data_dir)
    ingest.ingest_all(data_dir=data_dir, db_path=db_path)

    with sqlite3.connect(db_path) as conn:
        # Decision #4: ORD-1056 invalid first row did NOT block later valid row
        ord_1056 = conn.execute(
            "SELECT promised_date, value_cents FROM orders WHERE order_id = 'ORD-1056'"
        ).fetchone()
        assert ord_1056 == ("2026-12-20", 150000)

        q_1056 = conn.execute(
            "SELECT reason FROM quarantine WHERE source = 'orders' AND raw_text LIKE 'ORD-1056,%'"
        ).fetchone()
        assert q_1056 is not None
        assert "12/25/2026" in q_1056[0]

        # ORD-1002 conflict: first valid value kept, conflicting 99999.00 quarantined
        ord_1002 = conn.execute(
            "SELECT value_cents FROM orders WHERE order_id = 'ORD-1002'"
        ).fetchone()
        assert ord_1002 is not None
        assert ord_1002[0] != 9999900

        q_1002 = conn.execute(
            "SELECT reason FROM quarantine WHERE source = 'orders' AND raw_text LIKE 'ORD-1002,%'"
        ).fetchone()
        assert q_1002 is not None
        assert "conflict" in q_1002[0]

        # EVT-1002 conflict: first valid status kept, conflicting Delayed quarantined
        evt_1002 = conn.execute(
            "SELECT status FROM events WHERE event_id = 'EVT-1002'"
        ).fetchone()
        assert evt_1002 == ("InTransit",)

        q_evt_1002 = conn.execute(
            "SELECT reason FROM quarantine WHERE source = 'tracking' AND raw_text LIKE '%EVT-1002%'"
        ).fetchone()
        assert q_evt_1002 is not None
        assert "conflict" in q_evt_1002[0]


def test_missing_carrier_and_normalised_values(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    seed.generate_all(data_dir)
    ingest.ingest_all(data_dir=data_dir, db_path=db_path)

    with sqlite3.connect(db_path) as conn:
        # Missing carrier becomes UNKNOWN in orders and events
        ord_1057 = conn.execute(
            "SELECT carrier_code FROM orders WHERE order_id = 'ORD-1057'"
        ).fetchone()
        assert ord_1057 == ("UNKNOWN",)

        evt_carriers = {
            r[0]
            for r in conn.execute(
                "SELECT carrier_code FROM events WHERE order_id = 'ORD-1057'"
            ).fetchall()
        }
        assert evt_carriers == {"UNKNOWN"}

        # Mixed currency conversions stored in exact integer US cents
        values = dict(
            conn.execute(
                "SELECT order_id, value_cents FROM orders "
                "WHERE order_id IN ('ORD-1006', 'ORD-1007', 'ORD-1008', 'ORD-1009')"
            ).fetchall()
        )
        assert values == {
            "ORD-1006": 123450,
            "ORD-1007": 216000,
            "ORD-1008": 127000,
            "ORD-1009": 60000,
        }

        # Offset (+05:30) and naive timestamps on ORD-1005 stored as UTC 'Z'
        times = [
            r[0]
            for r in conn.execute(
                "SELECT event_time FROM events WHERE order_id = 'ORD-1005' ORDER BY event_time"
            ).fetchall()
        ]
        assert len(times) == 4
        assert all(t.endswith("Z") for t in times)
        # 2026-12-17T20:00:00+05:30 -> 2026-12-17T14:30:00Z
        assert "2026-12-17T14:30:00Z" in times
