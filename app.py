"""SwiftShip Logistics Reconciliation Dashboard (Streamlit).

Presentation layer only: reads precomputed figures from SQLite via helpers in
exceptions.py and automatically bootstraps the database on first run.

Usage:
    streamlit run app.py
"""

from __future__ import annotations

import sqlite3
from typing import Any

import streamlit as st

import emails
import exceptions
import ingest

st.set_page_config(
    page_title="SwiftShip Reconciliation Dashboard",
    page_icon="📦",
    layout="wide",
)


@st.cache_resource
def bootstrap_database() -> str:
    """Seed, ingest, and reconcile once per server startup if DB is missing."""
    exceptions.ensure_database()
    return str(exceptions.DEFAULT_DB_PATH)


def _open_db(db_path: str) -> sqlite3.Connection:
    return sqlite3.connect(db_path)


def _render_side_by_side_detail(conn: sqlite3.Connection, exception_id: int) -> None:
    ctx = exceptions.get_exception_context(conn, exception_id)
    exc = ctx["exception"]

    st.subheader(
        f"Record Detail — Exception #{exc['id']} "
        f"({exc['type']} / {exc['reason']} · {exceptions.fmt_usd(exc['amount_cents'])})"
    )
    if exc["note"]:
        st.caption(f"Rule note: {exc['note']}")

    col_erp, col_track, col_inv = st.columns(3)

    with col_erp:
        st.markdown("**1. ERP Order**")
        erp = ctx["erp_order"]
        if erp is None:
            st.warning(f"No matching ERP order found for `{exc['order_id'] or 'N/A'}`.")
        else:
            contracted_str = (
                exceptions.fmt_usd(erp["contracted_cents"])
                if erp["contracted_cents"] is not None
                else "N/A"
            )
            st.table(
                [
                    {"Field": "Order ID", "Value": erp["order_id"]},
                    {"Field": "Customer", "Value": erp["customer_name"]},
                    {"Field": "Tier", "Value": erp["tier"]},
                    {"Field": "Carrier", "Value": erp["carrier_code"]},
                    {"Field": "Order Value", "Value": exceptions.fmt_usd(erp["value_cents"])},
                    {"Field": "Weight (kg)", "Value": str(erp["weight_kg"])},
                    {"Field": "Contracted Rate", "Value": contracted_str},
                    {"Field": "Promised Date", "Value": erp["promised_date"]},
                    {"Field": "ERP Status", "Value": erp["status"]},
                    {"Field": "Delivered At", "Value": erp["delivered_at"] or "Not delivered"},
                    {"Field": "Latest Event Status", "Value": erp["latest_status"] or "None"},
                ]
            )

    with col_track:
        st.markdown("**2. Carrier Tracking (by event time)**")
        events = ctx["tracking_events"]
        if not events:
            st.info("No tracking events recorded.")
        else:
            st.dataframe(
                [
                    {
                        "Event ID": e["event_id"],
                        "Status": e["status"],
                        "Event Time (UTC)": e["event_time"],
                        "Arrival #": e["arrival_seq"],
                    }
                    for e in events
                ],
                hide_index=True,
                width="stretch",
            )

    with col_inv:
        st.markdown("**3. Billing & Invoices**")
        invoices = ctx["invoices"]
        if not invoices:
            st.info("No invoice records found.")
        else:
            st.dataframe(
                [
                    {
                        "Invoice ID": inv["invoice_id"],
                        "Type": inv["record_type"],
                        "Amount": exceptions.fmt_usd(inv["amount_cents"]),
                        "Carrier": inv["carrier_code"],
                        "Date": inv["invoice_date"],
                    }
                    for inv in invoices
                ],
                hide_index=True,
                width="stretch",
            )

    # Operator workflow actions persisted to audit_log
    st.markdown("**Operator Actions (saved to `audit_log`)**")
    action_note = st.text_input(
        "Optional note",
        key=f"audit_note_{exception_id}",
        placeholder="e.g., Dispute notice sent to BOLT billing team",
    )
    b_approve, b_resolve, b_escalate = st.columns(3)
    clicked_action: str | None = None
    if b_approve.button("Approve Dispute", key=f"btn_approve_{exception_id}", width="stretch"):
        clicked_action = "Approve Dispute"
    if b_resolve.button("Mark Resolved", key=f"btn_resolve_{exception_id}", width="stretch"):
        clicked_action = "Mark Resolved"
    if b_escalate.button("Escalate", key=f"btn_escalate_{exception_id}", width="stretch"):
        clicked_action = "Escalate"

    if clicked_action is not None:
        exceptions.record_audit_action(conn, exception_id, clicked_action, action_note)
        st.session_state["audit_feedback"] = (
            f"Recorded '{clicked_action}' for Exception #{exception_id}."
        )
        st.rerun()

    exc_history = exceptions.get_audit_log(conn, exception_id=exception_id)
    if exc_history:
        st.caption("Action history for this exception:")
        st.dataframe(
            [
                {
                    "Timestamp (UTC)": h["created_at"],
                    "Action": h["action"],
                    "Note": h["note"],
                }
                for h in exc_history
            ],
            hide_index=True,
            width="stretch",
        )


def main() -> None:
    db_path = bootstrap_database()

    st.title("SwiftShip Logistics — Revenue Leakage & Reconciliation")
    st.caption(
        f"Reconciling ERP orders, carrier tracking, and billing ledger "
        f"(fixed as-of: `{exceptions.AS_OF}`)"
    )

    with _open_db(db_path) as conn:
        kpis = exceptions.get_dashboard_kpis(conn)
        summary = exceptions.get_summary(conn)
        top_fixes = exceptions.get_top_fixes(conn, limit=3)
        refunds = exceptions.get_customer_refunds(conn)
        all_exceptions = exceptions.get_filtered_exceptions(conn)
        quarantine_rows = exceptions.get_quarantine_records(conn)
        latest_actions = exceptions.get_latest_audit_actions(conn)
        audit_rows = exceptions.get_audit_log(conn)

        # KPI Row
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Total $ at Risk", exceptions.fmt_usd(kpis["total_at_risk_cents"]))
        k2.metric(
            "SLA Breach Rate",
            f"{kpis['sla_breach_rate'] * 100:.2f}%",
            help=(
                f"{kpis['sla_breached_count']} breached out of "
                f"{kpis['sla_eligible_count']} non-cancelled orders delivered or due"
            ),
        )
        k3.metric(
            "Overcharges Found",
            exceptions.fmt_usd(kpis["overcharge_cents"]),
            delta=f"{kpis['overcharge_count']} invoices",
            delta_color="off",
        )
        k4.metric("Quarantined Records", str(kpis["quarantined_count"]))

        # Sidebar Filters
        st.sidebar.header("Filter Exceptions")
        carrier_options = sorted({e["carrier_code"] for e in all_exceptions})
        tier_options = sorted({e["tier"] for e in all_exceptions})
        type_options = sorted({e["type"] for e in all_exceptions})

        selected_carriers = st.sidebar.multiselect(
            "Carrier", options=carrier_options, default=carrier_options
        )
        selected_tiers = st.sidebar.multiselect(
            "Customer Tier", options=tier_options, default=tier_options
        )
        selected_types = st.sidebar.multiselect(
            "Exception Type", options=type_options, default=type_options
        )

        filtered = exceptions.get_filtered_exceptions(
            conn,
            carriers=selected_carriers or None,
            tiers=selected_tiers or None,
            types=selected_types or None,
        )

        tab_overview, tab_diagnosis, tab_quarantine, tab_audit = st.tabs(
            [
                f"Exceptions & Impact ({len(filtered)})",
                "Diagnosis & Emails",
                f"Quarantine ({len(quarantine_rows)})",
                f"Audit Log ({len(audit_rows)})",
            ]
        )

        with tab_overview:
            # Breakdowns side by side
            b1, b2 = st.columns(2)
            with b1:
                st.subheader("Impact by Exception Type")
                st.dataframe(
                    [
                        {"Exception Type": t, "At Risk": exceptions.fmt_usd(c)}
                        for t, c in summary["by_type"].items()
                    ],
                    hide_index=True,
                    width="stretch",
                )
            with b2:
                st.subheader("Impact by Carrier")
                st.dataframe(
                    [
                        {"Carrier": carrier, "At Risk": exceptions.fmt_usd(c)}
                        for carrier, c in summary["by_carrier"].items()
                    ],
                    hide_index=True,
                    width="stretch",
                )

            st.subheader("Top 3 Fixes Ranked by Dollars")
            st.dataframe(
                [
                    {
                        "Rank": f"#{f['rank']}",
                        "Dollars at Risk": exceptions.fmt_usd(f["amount_cents"]),
                        "Cases": f["count"],
                        "Category": f"{f['type']} / {f['reason']}",
                        "Recommended Fix": f["action"],
                    }
                    for f in top_fixes
                ],
                hide_index=True,
                width="stretch",
            )

            st.divider()
            st.subheader("Exceptions (click a row to inspect ERP, Tracking & Billing)")

            if "audit_feedback" in st.session_state:
                st.success(st.session_state.pop("audit_feedback"))

            if not filtered:
                st.info("No exceptions match the selected filters.")
            else:
                table_rows: list[dict[str, Any]] = [
                    {
                        "ID": e["id"],
                        "Type": e["type"],
                        "Reason": e["reason"],
                        "Order ID": e["order_id"],
                        "Invoice ID": e["invoice_id"],
                        "Event ID": e["event_id"],
                        "Carrier": e["carrier_code"],
                        "Tier": e["tier"],
                        "At Risk": exceptions.fmt_usd(e["amount_cents"]),
                        "Latest Action": latest_actions.get(e["id"], "Open"),
                    }
                    for e in filtered
                ]
                selection = st.dataframe(
                    table_rows,
                    hide_index=True,
                    width="stretch",
                    on_select="rerun",
                    selection_mode="single-row",
                )
                selected_indices = selection.selection.rows if selection and selection.selection else []
                chosen_exc_id = (
                    filtered[selected_indices[0]]["id"]
                    if selected_indices
                    else filtered[0]["id"]
                )
                _render_side_by_side_detail(conn, chosen_exc_id)

            st.divider()
            refund_total = sum(r["amount_cents"] for r in refunds)
            st.subheader(
                f"Customer Refund Claims — {len(refunds)} claims ({exceptions.fmt_usd(refund_total)})"
            )
            st.caption("Displayed separately for visibility; excluded from Total $ at Risk.")
            st.dataframe(
                [
                    {
                        "Invoice ID": r["invoice_id"],
                        "Order ID": r["order_id"],
                        "Carrier": r["carrier_code"],
                        "Refund Amount": exceptions.fmt_usd(r["amount_cents"]),
                        "Date": r["invoice_date"],
                    }
                    for r in refunds
                ],
                hide_index=True,
                width="stretch",
            )

        with tab_diagnosis:
            st.subheader("Top 3 Exceptions — Plain-English Root Causes")
            st.caption("Generated strictly from SQLite values (no LLM calls).")
            for idx, diag in enumerate(emails.diagnose_top_exceptions(conn, limit=3), start=1):
                st.markdown(
                    f"**#{idx} — {diag['order_id']} ({diag['type']} / {diag['reason']} · "
                    f"{exceptions.fmt_usd(diag['amount_cents'])})**"
                )
                st.write(diag["root_cause"])

            st.divider()
            col_dispute, col_customer = st.columns(2)

            with col_dispute:
                dispute = emails.carrier_dispute_email(conn)
                st.subheader(f"Carrier Dispute Notice ({dispute['carrier_code']})")
                st.code(dispute["body"], language="text")

            with col_customer:
                update = emails.customer_update_email(conn)
                st.subheader(f"Customer Update ({update['order_id']})")
                st.code(update["body"], language="text")

        with tab_quarantine:
            st.subheader("Quarantined Records (Unreadable or Conflicting)")
            st.caption("No record is silently dropped; each row keeps its raw text and exact reason.")

            if "replay_feedback" in st.session_state:
                fb_ok, fb_msg = st.session_state.pop("replay_feedback")
                if fb_ok:
                    st.success(fb_msg)
                else:
                    st.error(fb_msg)

            st.dataframe(
                [
                    {
                        "ID": q["id"],
                        "Source": q["source"],
                        "Status": q["status"],
                        "Reason": q["reason"],
                        "Raw Text": q["raw_text"],
                    }
                    for q in quarantine_rows
                ],
                hide_index=True,
                width="stretch",
            )

            open_quarantine = [q for q in quarantine_rows if q["status"] == "open"]
            st.divider()
            st.subheader("Edit & Replay Quarantined Record")
            if not open_quarantine:
                st.success("All quarantined records have been resolved.")
            else:
                labels = {
                    q["id"]: f"#{q['id']} [{q['source']}] — {q['reason'][:70]}"
                    for q in open_quarantine
                }
                chosen_qid = st.selectbox(
                    "Select an open quarantined record to fix",
                    options=[q["id"] for q in open_quarantine],
                    format_func=lambda qid: labels[qid],
                )
                chosen_row = next(q for q in open_quarantine if q["id"] == chosen_qid)
                st.caption(f"Original rejection reason: {chosen_row['reason']}")
                edited_text = st.text_area(
                    "Edit raw record (CSV line for orders/invoices, JSON object for tracking)",
                    value=chosen_row["raw_text"],
                    key=f"quarantine_edit_{chosen_qid}",
                    height=100,
                )
                if st.button("Replay Through Validation Pipeline", type="primary"):
                    fx_rates = ingest.load_fx_rates(ingest.DEFAULT_DATA_DIR / "fx_rates.csv")
                    result = ingest.replay_quarantined_record(
                        conn, chosen_qid, edited_text, fx_rates
                    )
                    if result["ok"]:
                        conn.commit()
                        exceptions.rebuild_exceptions(conn)
                        st.session_state["replay_feedback"] = (True, result["message"])
                        st.rerun()
                    else:
                        st.error(f"Replay rejected: {result['message']}")

        with tab_audit:
            st.subheader("Operator Audit Log")
            st.caption("Every Approve Dispute, Mark Resolved, and Escalate action is saved in SQLite.")
            if not audit_rows:
                st.info("No operator actions recorded yet. Select an exception to log an action.")
            else:
                st.dataframe(
                    [
                        {
                            "Audit ID": a["id"],
                            "Timestamp (UTC)": a["created_at"],
                            "Exception ID": a["exception_id"],
                            "Order ID": a["order_id"],
                            "Type": a["exception_type"],
                            "Action": a["action"],
                            "Note": a["note"],
                        }
                        for a in audit_rows
                    ],
                    hide_index=True,
                    width="stretch",
                )


if __name__ == "__main__":
    main()
