"""Tests for Milestone 1: deterministic seed data generator (seed.py)."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

import seed

EXPECTED_FILES = (
    "orders.csv",
    "tracking.json",
    "invoices.csv",
    "rate_card.csv",
    "fx_rates.csv",
    "answer_key.md",
)


def _read_raw_csv(path: Path) -> list[list[str]]:
    with path.open("r", newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def test_minimum_row_counts(tmp_path: Path) -> None:
    counts = seed.generate_all(tmp_path)
    assert counts["orders"] >= 60
    assert counts["tracking_events"] >= 200
    assert counts["invoices"] >= 70
    assert counts["rate_card"] == 4
    assert counts["fx_rates"] == 4


def test_seed_is_byte_deterministic(tmp_path: Path) -> None:
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"
    seed.generate_all(dir_a)
    seed.generate_all(dir_b)

    for filename in EXPECTED_FILES:
        bytes_a = (dir_a / filename).read_bytes()
        bytes_b = (dir_b / filename).read_bytes()
        assert bytes_a == bytes_b, f"{filename} differed between runs"
        # Committed data/ directory must also match freshly generated output
        assert bytes_a == (seed.DEFAULT_DATA_DIR / filename).read_bytes(), (
            f"Committed data/{filename} is out of sync with seed.py"
        )


def test_required_statuses_and_record_types(tmp_path: Path) -> None:
    seed.generate_all(tmp_path)

    events = json.loads((tmp_path / "tracking.json").read_text(encoding="utf-8"))
    statuses = {e["status"] for e in events}
    required_statuses = {"PickedUp", "InTransit", "Delayed", "OutForDelivery", "Delivered"}
    assert required_statuses.issubset(statuses)

    inv_rows = _read_raw_csv(tmp_path / "invoices.csv")[1:]
    record_types = {row[3] for row in inv_rows}
    assert record_types == {"carrier_charge", "customer_refund"}


def test_planted_ingestion_faults_exist_in_raw_files(tmp_path: Path) -> None:
    seed.generate_all(tmp_path)

    order_rows = _read_raw_csv(tmp_path / "orders.csv")[1:]
    invoice_rows = _read_raw_csv(tmp_path / "invoices.csv")[1:]
    events = json.loads((tmp_path / "tracking.json").read_text(encoding="utf-8"))

    # Exact duplicate order row (ORD-1001)
    ord_1001_rows = [r for r in order_rows if r and r[0] == "ORD-1001"]
    assert len(ord_1001_rows) == 2
    assert ord_1001_rows[0] == ord_1001_rows[1]

    # Conflicting order row (ORD-1002)
    ord_1002_rows = [r for r in order_rows if r and r[0] == "ORD-1002"]
    assert len(ord_1002_rows) == 2
    assert ord_1002_rows[0] != ord_1002_rows[1]

    # Invalid first occurrence followed by valid occurrence (ORD-1056)
    ord_1056_rows = [r for r in order_rows if r and r[0] == "ORD-1056"]
    assert len(ord_1056_rows) == 2
    assert ord_1056_rows[0][7] == "12/25/2026"
    assert ord_1056_rows[1][7] == "2026-12-20"

    # Missing carrier code (ORD-1057)
    ord_1057 = next(r for r in order_rows if r and r[0] == "ORD-1057")
    assert ord_1057[3] == ""

    # Malformed CSV row (wrong column count)
    assert any(len(r) != len(seed.ORDERS_HEADER) for r in order_rows)

    # Mixed date formats
    promised_dates = {r[7] for r in order_rows if len(r) == len(seed.ORDERS_HEADER)}
    assert "15/12/2026" in promised_dates
    assert "18-Dec-2026" in promised_dates
    assert "2026-12-20" in promised_dates

    # Mixed currency formats
    currencies = {r[5] for r in order_rows if len(r) == len(seed.ORDERS_HEADER)}
    assert {"USD", "EUR", "GBP", "INR"}.issubset(currencies)
    values = {r[4] for r in order_rows if len(r) == len(seed.ORDERS_HEADER)}
    assert any(v.startswith("€") for v in values)
    assert any(v.startswith("£") for v in values)
    assert any("," in v for v in values)

    # Duplicate and conflicting tracking event IDs
    event_counts = Counter(e["event_id"] for e in events)
    assert event_counts["EVT-1001"] == 2
    assert event_counts["EVT-1002"] == 2
    evt_1002_items = [e for e in events if e["event_id"] == "EVT-1002"]
    assert evt_1002_items[0]["status"] != evt_1002_items[1]["status"]

    # Out-of-order events on ORD-1010 (Delivered appears before PickedUp in JSON)
    ord_1010_statuses = [e["status"] for e in events if e["order_id"] == "ORD-1010"]
    assert ord_1010_statuses.index("Delivered") < ord_1010_statuses.index("PickedUp")

    # Orphans: ORD-9991 (event) and ORD-9992 (invoice) do not exist in orders.csv
    known_order_ids = {r[0] for r in order_rows if r}
    assert "ORD-9991" not in known_order_ids
    assert "ORD-9992" not in known_order_ids
    assert any(e["order_id"] == "ORD-9991" for e in events)
    assert any(r[1] == "ORD-9992" for r in invoice_rows)


def test_answer_key_totals_and_coverage(tmp_path: Path) -> None:
    seed.generate_all(tmp_path)
    text = (tmp_path / "answer_key.md").read_text(encoding="utf-8")

    # Parse the Expected Business-Rule Exceptions table
    in_table = False
    parsed_rows: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("| fault_id | exception_type |"):
            in_table = True
            continue
        if in_table:
            if line.startswith("| ---"):
                continue
            if not line.startswith("|"):
                break
            cells = [c.strip() for c in line.strip("|").split("|")]
            parsed_rows.append(cells)

    assert len(parsed_rows) == 18
    exception_types = {r[1] for r in parsed_rows}
    assert exception_types == {
        "sla_breach",
        "stalled_shipment",
        "billing_overcharge",
        "orphan_conflict",
    }
    total_cents = sum(int(r[6]) for r in parsed_rows)
    assert total_cents == 1824100
    assert "$18,241.00" in text
