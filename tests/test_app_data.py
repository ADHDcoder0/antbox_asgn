"""Tests for Milestone 4: dashboard KPIs, filters, side-by-side detail, and UI smoke."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import exceptions


def test_ensure_database_bootstraps_from_empty_directory(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"

    assert not db_path.exists()
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)
    assert db_path.exists()
    assert (data_dir / "orders.csv").exists()

    # Calling a second time must be a safe no-op
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM exceptions").fetchone()[0] == 18


def test_dashboard_kpis_exact_values(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)

    with sqlite3.connect(db_path) as conn:
        kpis = exceptions.get_dashboard_kpis(conn)

    assert kpis["total_at_risk_cents"] == 1824100
    assert kpis["sla_breached_count"] == 4
    assert kpis["sla_eligible_count"] == 57
    assert kpis["sla_breach_rate"] == pytest.approx(4 / 57)
    assert kpis["overcharge_count"] == 6
    assert kpis["overcharge_cents"] == 519100
    assert kpis["quarantined_count"] == 11


def test_filtered_exceptions_by_carrier_tier_and_type(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)

    with sqlite3.connect(db_path) as conn:
        bolt_only = exceptions.get_filtered_exceptions(conn, carriers=["BOLT"])
        assert len(bolt_only) > 0
        assert all(e["carrier_code"] == "BOLT" for e in bolt_only)

        orphans_na_tier = exceptions.get_filtered_exceptions(conn, tiers=["N/A"])
        assert len(orphans_na_tier) == 2
        assert all(e["tier"] == "N/A" for e in orphans_na_tier)

        sla_enterprise = exceptions.get_filtered_exceptions(
            conn, tiers=["Enterprise"], types=["sla_breach"]
        )
        assert len(sla_enterprise) == 3
        assert all(e["tier"] == "Enterprise" and e["type"] == "sla_breach" for e in sla_enterprise)


def test_exception_context_side_by_side_for_order_and_orphan(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)

    with sqlite3.connect(db_path) as conn:
        # Normal order exception (ORD-2001)
        exc_id_2001 = conn.execute(
            "SELECT id FROM exceptions WHERE order_id = 'ORD-2001'"
        ).fetchone()[0]
        ctx = exceptions.get_exception_context(conn, exc_id_2001)
        assert ctx["erp_order"] is not None
        assert ctx["erp_order"]["order_id"] == "ORD-2001"
        assert ctx["erp_order"]["contracted_cents"] == 4200
        assert len(ctx["tracking_events"]) == 3
        # Verify chronological ordering of tracking events
        event_times = [e["event_time"] for e in ctx["tracking_events"]]
        assert event_times == sorted(event_times)
        assert len(ctx["invoices"]) == 2  # carrier_charge + customer_refund

        # Orphan invoice exception (INV-8001)
        exc_id_orphan = conn.execute(
            "SELECT id FROM exceptions WHERE invoice_id = 'INV-8001'"
        ).fetchone()[0]
        orphan_ctx = exceptions.get_exception_context(conn, exc_id_orphan)
        assert orphan_ctx["erp_order"] is None
        assert len(orphan_ctx["invoices"]) == 1
        assert orphan_ctx["invoices"][0]["invoice_id"] == "INV-8001"

        # Quarantine records helper
        q_rows = exceptions.get_quarantine_records(conn)
        assert len(q_rows) == 11


def test_streamlit_app_renders_without_errors() -> None:
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()
    assert not at.exception
    metric_labels = [m.label for m in at.metric]
    assert metric_labels == [
        "Total $ at Risk",
        "SLA Breach Rate",
        "Overcharges Found",
        "Quarantined Records",
    ]
    assert at.metric[0].value == "$18,241.00"
    assert at.metric[1].value == "7.02%"
    assert at.metric[2].value == "$5,191.00"
    assert at.metric[3].value == "11"
