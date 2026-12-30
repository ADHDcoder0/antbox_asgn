"""Tests for dashboard KPIs, filters, Graph/Table shared data, labels, and UI render."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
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

        q_rows = exceptions.get_quarantine_records(conn)
        assert len(q_rows) == 11


def test_graph_aggregations_reconcile_and_sort_descending(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)

    with sqlite3.connect(db_path) as conn:
        all_rows = exceptions.get_filtered_exceptions(conn)
        shared_df = exceptions.build_exceptions_dataframe(all_rows)

    by_type = exceptions.aggregate_exposure_by_type(shared_df)
    by_carrier = exceptions.aggregate_exposure_by_carrier(shared_df)

    # Exact reconciliation with total at risk ($18,241.00)
    assert int(by_type["amount_cents"].sum()) == 1824100
    assert int(by_carrier["amount_cents"].sum()) == 1824100
    assert list(by_type["amount_cents"]) == sorted(by_type["amount_cents"], reverse=True)
    assert list(by_carrier["amount_cents"]) == sorted(by_carrier["amount_cents"], reverse=True)

    # Human-readable labels on Graph view while internal keys remain intact
    assert list(by_type["type"]) == [
        "sla_breach",
        "billing_overcharge",
        "stalled_shipment",
        "orphan_conflict",
    ]
    assert list(by_type["label"]) == [
        "SLA Breach",
        "Billing Overcharge",
        "Stalled Shipment",
        "Orphan / Conflict",
    ]
    assert list(by_carrier["carrier_code"]) == ["BOLT", "FAST", "APEX", "NOVA"]
    assert list(by_carrier["amount_label"]) == ["$6,648.00", "$5,943.00", "$4,050.00", "$1,600.00"]


def test_graph_and_table_share_identical_filtered_data(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = tmp_path / "swiftship.db"
    exceptions.ensure_database(db_path=db_path, data_dir=data_dir)

    with sqlite3.connect(db_path) as conn:
        filtered_rows = exceptions.get_filtered_exceptions(
            conn, carriers=["BOLT", "FAST"], tiers=["Enterprise"]
        )
        filtered_df = exceptions.build_exceptions_dataframe(filtered_rows)

    original_snapshot = filtered_df.copy(deep=True)
    table_df = exceptions.format_exceptions_for_display(filtered_df)
    by_type = exceptions.aggregate_exposure_by_type(filtered_df)
    by_carrier = exceptions.aggregate_exposure_by_carrier(filtered_df)

    # Original DataFrame and internal identifiers must not be mutated
    pd.testing.assert_frame_equal(filtered_df, original_snapshot)
    assert set(filtered_df["type"]).issubset(
        {"sla_breach", "billing_overcharge", "stalled_shipment", "orphan_conflict"}
    )

    # Table and both Graph aggregations reconcile to the exact same filtered total
    expected_total = int(filtered_df["amount_cents"].sum())
    assert expected_total > 0
    assert int(by_type["amount_cents"].sum()) == expected_total
    assert int(by_carrier["amount_cents"].sum()) == expected_total
    assert len(table_df) == len(filtered_df)
    assert list(table_df.columns) == [
        "Exception ID",
        "Order ID",
        "Carrier",
        "Exception Type",
        "Customer Tier",
        "Amount at Risk",
        "Status",
    ]


def test_empty_dataset_and_missing_categories_handled_gracefully() -> None:
    empty_df = exceptions.build_exceptions_dataframe([])
    assert empty_df.empty
    assert exceptions.format_exceptions_for_display(empty_df).empty
    assert exceptions.aggregate_exposure_by_type(empty_df).empty
    assert exceptions.aggregate_exposure_by_carrier(empty_df).empty

    # Missing carrier and unknown exception type fallback cleanly
    messy_rows = [
        {
            "id": 1,
            "order_id": "ORD-1",
            "invoice_id": "",
            "event_id": "",
            "carrier_code": "",
            "type": "custom_discrepancy",
            "reason": "test",
            "tier": None,
            "amount_cents": 12500,
            "note": "",
        },
        {
            "id": 2,
            "order_id": "",
            "invoice_id": "INV-2",
            "event_id": "",
            "carrier_code": None,
            "type": None,
            "reason": "test",
            "tier": "",
            "amount_cents": 2500,
            "note": "",
        },
    ]
    df = exceptions.build_exceptions_dataframe(messy_rows)
    by_type = exceptions.aggregate_exposure_by_type(df)
    by_carrier = exceptions.aggregate_exposure_by_carrier(df)
    display_df = exceptions.format_exceptions_for_display(df)

    assert list(by_carrier["carrier_code"]) == ["UNKNOWN"]
    assert int(by_carrier["amount_cents"].iloc[0]) == 15000
    assert list(by_type["label"]) == ["Custom Discrepancy", "Unknown"]
    assert display_df.iloc[1]["Order ID"] == "—"
    assert display_df.iloc[0]["Customer Tier"] == "N/A"


def test_explain_quarantine_reason_extracts_id_and_plain_summary() -> None:
    rec_id, summary = exceptions.explain_quarantine_reason(
        "orders",
        "ORD-1002,Meridian Health,Standard,APEX,99999.00,USD,22,2026-12-15,Open",
        "conflict: order_id ORD-1002 already loaded with different values",
    )
    assert rec_id == "ORD-1002"
    assert "Conflicting duplicate ID" in summary

    rec_id_2, summary_2 = exceptions.explain_quarantine_reason(
        "invoices",
        "INV-9002,ORD-1001,FAST,carrier_charge,50.00,USD,12/25/2026",
        "invalid DD/MM/YYYY date '12/25/2026'",
    )
    assert rec_id_2 == "INV-9002"
    assert "date format" in summary_2.lower()


def test_streamlit_app_renders_table_and_graph_views_preserving_filters() -> None:
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(app_path, default_timeout=15)
    at.run()
    assert not at.exception

    # Verify all 4 KPI labels and exact baseline values
    metric_labels = [m.label for m in at.metric]
    assert metric_labels == [
        "Total Amount at Risk",
        "SLA Breach Rate",
        "Overcharges",
        "Quarantined Records",
    ]
    assert at.metric[0].value == "$18,241.00"
    assert at.metric[1].value == "7.02%"
    assert at.metric[2].value == "$5,191.00"
    assert at.metric[3].value == "11"

    # Narrow carrier filter, then switch Table -> Graph and confirm filter persists
    at.sidebar.multiselect(key="filter_carriers").set_value(["BOLT"]).run()
    assert not at.exception
    assert at.sidebar.multiselect(key="filter_carriers").value == ["BOLT"]
    at.session_state["exception_view_mode"] = "Graph"
    at.run()
    assert not at.exception
    assert at.sidebar.multiselect(key="filter_carriers").value == ["BOLT"]


def test_streamlit_email_card_escapes_untrusted_html() -> None:
    def _card_app() -> None:
        import app as app_mod

        payload_email = {
            "subject": "Update <script>alert(1)</script>",
            "body": (
                "To: <img src=x onerror=alert(1)> Logistics Team\n"
                "From: SwiftShip Ops\n"
                "Subject: Update <script>alert(1)</script>\n\n"
                "Hello <b>Team</b> & Co."
            ),
        }
        app_mod._render_email_card("Test Card", payload_email)

    at = AppTest.from_function(_card_app)
    at.run()
    assert not at.exception
    rendered_blocks = "\n".join(m.value for m in at.markdown)
    assert "<script>" not in rendered_blocks
    assert "<img src=x" not in rendered_blocks
    assert "&lt;script&gt;" in rendered_blocks
    assert "&lt;img src=x" in rendered_blocks
