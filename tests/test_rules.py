"""Tests for Milestone 3: SQL reconciliation rules, deduplication, and answer_key check."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import exceptions
import ingest
import seed


def _make_memory_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    ingest.create_schema(conn)
    conn.execute(
        "INSERT INTO rate_card (carrier_code, base_cents, per_kg_cents) VALUES (?, ?, ?)",
        ("FAST", 1000, 100),  # $10.00 + $1.00/kg
    )
    return conn


def _add_order(
    conn: sqlite3.Connection,
    order_id: str,
    *,
    tier: str = "Enterprise",
    carrier: str = "FAST",
    value_cents: int = 100000,
    weight_kg: int = 40,  # contracted = 1000 + 4000 = 5000 ($50.00)
    promised_date: str = "2026-12-20",
    status: str = "Open",
) -> None:
    conn.execute(
        "INSERT INTO orders "
        "(order_id, customer_name, tier, carrier_code, value_cents, weight_kg, "
        "promised_date, status, row_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (order_id, "Test Co", tier, carrier, value_cents, weight_kg, promised_date, status, "h"),
    )


def _add_event(
    conn: sqlite3.Connection,
    event_id: str,
    order_id: str,
    status: str,
    event_time: str,
    *,
    carrier: str = "FAST",
    arrival_seq: int = 1,
) -> None:
    conn.execute(
        "INSERT INTO events "
        "(event_id, order_id, carrier_code, status, event_time, arrival_seq, row_hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (event_id, order_id, carrier, status, event_time, arrival_seq, "h"),
    )


def _add_invoice(
    conn: sqlite3.Connection,
    invoice_id: str,
    order_id: str,
    amount_cents: int,
    *,
    carrier: str = "FAST",
    record_type: str = "carrier_charge",
    invoice_date: str = "2026-12-20",
) -> None:
    conn.execute(
        "INSERT INTO invoices "
        "(invoice_id, order_id, carrier_code, record_type, amount_cents, invoice_date, row_hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (invoice_id, order_id, carrier, record_type, amount_cents, invoice_date, "h"),
    )


# ------------------------------------------------------------------
# Hand-worked rule & boundary tests
# ------------------------------------------------------------------


def test_sla_breach_boundaries_and_rounding() -> None:
    conn = _make_memory_db()
    # Enterprise $1,234.55 delivered 1s after midnight -> 10% = $123.455 -> $123.46 (12346 cents)
    _add_order(conn, "ORD-1", tier="Enterprise", value_cents=123455, promised_date="2026-12-14")
    _add_event(conn, "EVT-1", "ORD-1", "Delivered", "2026-12-15T00:00:01Z")

    # Delivered at 23:59:59 on promised_date -> NOT breached
    _add_order(conn, "ORD-2", tier="Enterprise", value_cents=100000, promised_date="2026-12-14")
    _add_event(conn, "EVT-2", "ORD-2", "Delivered", "2026-12-14T23:59:59Z")

    # Undelivered with promised_date 2026-12-30 (deadline 2026-12-31T00:00:00Z <= AS_OF) -> Standard 5%
    _add_order(conn, "ORD-3", tier="Standard", value_cents=200000, promised_date="2026-12-30")
    _add_event(conn, "EVT-3", "ORD-3", "InTransit", "2026-12-30T12:00:00Z")

    # Undelivered with promised_date 2026-12-31 (deadline 2027-01-01 > AS_OF) -> NOT breached
    _add_order(conn, "ORD-4", tier="Standard", value_cents=200000, promised_date="2026-12-31")
    _add_event(conn, "EVT-4", "ORD-4", "InTransit", "2026-12-30T12:00:00Z")

    exceptions.rebuild_exceptions(conn)
    rows = conn.execute(
        "SELECT order_id, type, reason, tier, amount_cents FROM exceptions ORDER BY order_id"
    ).fetchall()

    assert rows == [
        ("ORD-1", "sla_breach", "delivered_late", "Enterprise", 12346),
        ("ORD-3", "sla_breach", "past_due_undelivered", "Standard", 10000),
    ]


def test_stalled_exact_48h_boundary() -> None:
    conn = _make_memory_db()
    # Exactly 48h00m00s before 2026-12-31T00:00:00Z -> NOT stalled
    _add_order(conn, "ORD-EXACT", tier="Standard", value_cents=100000, promised_date="2026-12-31")
    _add_event(conn, "EVT-E1", "ORD-EXACT", "InTransit", "2026-12-29T00:00:00Z")

    # 48h00m01s before AS_OF -> STALLED (5% of $1,000 = $50.00)
    _add_order(conn, "ORD-OVER", tier="Standard", value_cents=100000, promised_date="2026-12-31")
    _add_event(conn, "EVT-O1", "ORD-OVER", "InTransit", "2026-12-28T23:59:59Z")

    exceptions.rebuild_exceptions(conn)
    rows = conn.execute(
        "SELECT order_id, type, amount_cents FROM exceptions ORDER BY order_id"
    ).fetchall()
    assert rows == [("ORD-OVER", "stalled_shipment", 5000)]


def test_rate_overcharge_exact_102_percent_boundary() -> None:
    conn = _make_memory_db()
    # Contracted = $50.00 (5000 cents). 102% = $51.00 (5100 cents).
    _add_order(conn, "ORD-OK", weight_kg=40, promised_date="2026-12-20")
    _add_event(conn, "EVT-OK", "ORD-OK", "Delivered", "2026-12-19T12:00:00Z")
    _add_invoice(conn, "INV-OK", "ORD-OK", 5100)  # exactly 102% -> NOT flagged

    _add_order(conn, "ORD-HIGH", weight_kg=40, promised_date="2026-12-20")
    _add_event(conn, "EVT-HIGH", "ORD-HIGH", "Delivered", "2026-12-19T12:00:00Z")
    _add_invoice(conn, "INV-HIGH", "ORD-HIGH", 5101)  # 1 cent above 102% -> excess = 101 cents

    exceptions.rebuild_exceptions(conn)
    rows = conn.execute(
        "SELECT invoice_id, type, reason, amount_cents FROM exceptions"
    ).fetchall()
    assert rows == [("INV-HIGH", "billing_overcharge", "rate_overcharge", 101)]


def test_no_double_counting_rules() -> None:
    conn = _make_memory_db()

    # 1. Both SLA breached AND stalled -> penalty counted once under sla_breach
    _add_order(conn, "ORD-BOTH", tier="Enterprise", value_cents=100000, promised_date="2026-12-20")
    _add_event(conn, "EVT-B1", "ORD-BOTH", "InTransit", "2026-12-21T00:00:00Z")

    # 2. Invoice both duplicate AND > 102% of contracted -> counted once under duplicate_invoice
    _add_order(conn, "ORD-DUP", weight_kg=40, promised_date="2026-12-20")
    _add_event(conn, "EVT-D1", "ORD-DUP", "Delivered", "2026-12-19T10:00:00Z")
    _add_invoice(conn, "INV-D1", "ORD-DUP", 5000, invoice_date="2026-12-19")
    _add_invoice(conn, "INV-D2", "ORD-DUP", 9000, invoice_date="2026-12-21")

    # 3. Cancelled order with movement AND bill -> excluded from SLA/stalled, bill counted once
    _add_order(conn, "ORD-CAN", status="Cancelled", value_cents=100000, promised_date="2026-12-10")
    _add_event(conn, "EVT-C1", "ORD-CAN", "PickedUp", "2026-12-11T10:00:00Z")
    _add_invoice(conn, "INV-C1", "ORD-CAN", 7500, invoice_date="2026-12-12")

    # 4. Customer refund claim -> excluded from total
    _add_invoice(conn, "INV-REF", "ORD-BOTH", 2500, record_type="customer_refund")

    exceptions.rebuild_exceptions(conn)
    rows = conn.execute(
        "SELECT type, reason, order_id, invoice_id, amount_cents FROM exceptions "
        "ORDER BY order_id, type"
    ).fetchall()

    assert rows == [
        ("sla_breach", "past_due_undelivered", "ORD-BOTH", None, 10000),
        ("stalled_shipment", "stalled_over_48h", "ORD-BOTH", None, 0),
        ("billing_overcharge", "cancelled_order", "ORD-CAN", "INV-C1", 7500),
        ("orphan_conflict", "movement_on_cancelled", "ORD-CAN", None, 0),
        ("billing_overcharge", "duplicate_invoice", "ORD-DUP", "INV-D2", 9000),
    ]
    summary = exceptions.get_summary(conn)
    assert summary["total_cents"] == 10000 + 7500 + 9000
    assert len(exceptions.get_customer_refunds(conn)) == 1


def test_latest_status_by_event_time_and_delivered_stays_effective() -> None:
    conn = _make_memory_db()
    # Out-of-order arrival: Delivered arrives first (seq=1), PickedUp arrives second (seq=2)
    _add_order(conn, "ORD-OOO", promised_date="2026-12-20")
    _add_event(conn, "EVT-O1", "ORD-OOO", "Delivered", "2026-12-19T15:00:00Z", arrival_seq=1)
    _add_event(conn, "EVT-O2", "ORD-OOO", "PickedUp", "2026-12-17T08:00:00Z", arrival_seq=2)

    # Decision #2: non-Delivered after Delivered -> stays Delivered (no SLA/stall), $0 conflict
    _add_order(conn, "ORD-CONTRA", promised_date="2026-12-20")
    _add_event(conn, "EVT-K1", "ORD-CONTRA", "Delivered", "2026-12-19T14:00:00Z", arrival_seq=1)
    _add_event(conn, "EVT-K2", "ORD-CONTRA", "InTransit", "2026-12-20T09:00:00Z", arrival_seq=2)

    exceptions.rebuild_exceptions(conn)

    facts = dict(
        conn.execute(
            "SELECT order_id, latest_status FROM v_order_facts"
        ).fetchall()
    )
    assert facts["ORD-OOO"] == "Delivered"
    assert facts["ORD-CONTRA"] == "InTransit"

    # Both events preserved in events table
    assert conn.execute(
        "SELECT COUNT(*) FROM events WHERE order_id = 'ORD-CONTRA'"
    ).fetchone()[0] == 2

    # Only the $0 contradiction exception is raised
    exc_rows = conn.execute(
        "SELECT type, reason, order_id, event_id, amount_cents FROM exceptions"
    ).fetchall()
    assert exc_rows == [("orphan_conflict", "status_after_delivered", "ORD-CONTRA", "EVT-K2", 0)]


def test_unknown_order_carrier_falls_back_to_invoice_carrier_and_tie_breaks_by_arrival() -> None:
    conn = _make_memory_db()
    # Order loaded with missing carrier ('UNKNOWN'), billed $9,999.00 by FAST (contracted $20.00)
    _add_order(conn, "ORD-UNK", carrier="UNKNOWN", weight_kg=10, promised_date="2026-12-20")
    # Same-second tie: EVT-9 arrives first (PickedUp), EVT-10 arrives second (Delivered)
    _add_event(
        conn, "EVT-9", "ORD-UNK", "PickedUp", "2026-12-19T12:00:00Z", carrier="UNKNOWN", arrival_seq=1
    )
    _add_event(
        conn, "EVT-10", "ORD-UNK", "Delivered", "2026-12-19T12:00:00Z", carrier="UNKNOWN", arrival_seq=2
    )
    _add_invoice(conn, "INV-UNK", "ORD-UNK", 999900, carrier="FAST")

    exceptions.rebuild_exceptions(conn)

    latest = conn.execute(
        "SELECT latest_status FROM v_order_facts WHERE order_id = 'ORD-UNK'"
    ).fetchone()[0]
    assert latest == "Delivered"

    exc_rows = conn.execute(
        "SELECT type, reason, order_id, invoice_id, carrier_code, amount_cents FROM exceptions"
    ).fetchall()
    assert exc_rows == [
        ("billing_overcharge", "rate_overcharge", "ORD-UNK", "INV-UNK", "FAST", 997900)
    ]


# ------------------------------------------------------------------
# End-to-end verification against data/answer_key.md
# ------------------------------------------------------------------


def _parse_answer_key_exceptions(path: Path) -> set[tuple[str, str, str, str, str, int]]:
    expected: set[tuple[str, str, str, str, str, int]] = set()
    in_table = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("| fault_id | exception_type |"):
            in_table = True
            continue
        if in_table:
            if line.startswith("| ---"):
                continue
            if not line.startswith("|"):
                break
            cells = [c.strip() for c in line.strip("|").split("|")]
            _, exc_type, reason, order_id, invoice_id, event_id, amount_str = cells
            expected.add((exc_type, reason, order_id, invoice_id, event_id, int(amount_str)))
    return expected


def test_reconciliation_matches_answer_key_exactly(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    seed.generate_all(data_dir)
    ingest.ingest_all(data_dir=data_dir, db_path=db_path)

    result = exceptions.run_reconciliation(db_path=db_path)
    expected = _parse_answer_key_exceptions(data_dir / "answer_key.md")

    with sqlite3.connect(db_path) as conn:
        actual = {
            (r[0], r[1], r[2] or "", r[3] or "", r[4] or "", r[5])
            for r in conn.execute(
                "SELECT type, reason, order_id, invoice_id, event_id, amount_cents FROM exceptions"
            ).fetchall()
        }

    assert actual == expected
    summary = result["summary"]
    assert summary["total_cents"] == 1824100
    assert sum(summary["by_type"].values()) == summary["total_cents"]
    assert sum(summary["by_carrier"].values()) == summary["total_cents"]
    assert len(result["top_fixes"]) == 3
    assert result["top_fixes"][0]["amount_cents"] >= result["top_fixes"][1]["amount_cents"]
    assert result["top_fixes"][1]["amount_cents"] >= result["top_fixes"][2]["amount_cents"]
    assert len(result["customer_refunds"]) == 2
