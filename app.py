"""SwiftShip Logistics Reconciliation Dashboard (Streamlit).

Presentation layer only: reads precomputed figures from SQLite via helpers in
exceptions.py and emails.py, and automatically bootstraps the database on first run.

Usage:
    streamlit run app.py
"""

from __future__ import annotations

import html
import sqlite3
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

import emails
import exceptions
import ingest

# Visual identity tokens (aligned with .streamlit/config.toml)
BG_COLOR = "#101722"
SURFACE_COLOR = "#192433"
ELEVATED_COLOR = "#223144"
PRIMARY_BLUE = "#4C8DFF"
MAIN_TEXT = "#EDF2F8"
SECONDARY_TEXT = "#A6B3C4"

st.set_page_config(
    page_title="SwiftShip Logistics — Logistics Reconciliation",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _inject_minimal_styles() -> None:
    """Apply restrained typography, tabular numerals, and subtle surface hierarchy."""
    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
        html, body, [class*="css"] {{
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
        }}
        [data-testid="stMetricValue"],
        [data-testid="stDataFrame"],
        table {{
            font-variant-numeric: tabular-nums;
        }}
        [data-testid="stMetric"] {{
            background-color: {SURFACE_COLOR};
            border: 1px solid {ELEVATED_COLOR};
            border-radius: 8px;
            padding: 0.85rem 1rem;
        }}
        [data-testid="stMetricLabel"] p {{
            color: {SECONDARY_TEXT};
            font-size: 0.85rem;
            font-weight: 500;
        }}
        [data-testid="stMetricValue"] {{
            color: {MAIN_TEXT};
            font-size: 1.65rem;
            font-weight: 600;
        }}
        .swiftship-eyebrow {{
            color: {PRIMARY_BLUE};
            font-size: 0.78rem;
            font-weight: 600;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            margin-bottom: 0.15rem;
        }}
        .swiftship-title {{
            color: {MAIN_TEXT};
            font-size: 1.85rem;
            font-weight: 700;
            margin: 0 0 0.25rem 0;
            line-height: 1.2;
        }}
        .swiftship-subtitle {{
            color: {SECONDARY_TEXT};
            font-size: 0.95rem;
            margin: 0;
        }}
        .swiftship-badge {{
            display: inline-block;
            background-color: {ELEVATED_COLOR};
            color: {MAIN_TEXT};
            border: 1px solid #30445E;
            border-radius: 6px;
            padding: 0.28rem 0.65rem;
            font-size: 0.8rem;
            font-variant-numeric: tabular-nums;
            margin-top: 0.35rem;
        }}
        .swiftship-email-meta {{
            color: {SECONDARY_TEXT};
            font-size: 0.86rem;
            margin: 0 0 0.2rem 0;
        }}
        .swiftship-email-body {{
            color: {MAIN_TEXT};
            font-size: 0.92rem;
            line-height: 1.55;
            white-space: pre-wrap;
            word-wrap: break-word;
            margin-top: 0.6rem;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


@st.cache_resource
def bootstrap_database() -> str:
    """Seed, ingest, and reconcile once per server startup if DB is missing."""
    exceptions.ensure_database()
    return str(exceptions.DEFAULT_DB_PATH)


def _open_db(db_path: str) -> sqlite3.Connection:
    return sqlite3.connect(db_path)


def _build_horizontal_bar_chart(
    data: pd.DataFrame,
    category_col: str,
    category_title: str,
    bar_color: str = PRIMARY_BLUE,
) -> alt.LayerChart:
    """Build a dark-themed horizontal Altair bar chart with exact USD labels."""
    max_usd = float(data["amount_usd"].max()) if not data.empty else 0.0
    x_max = max(max_usd * 1.28, 100.0)
    chart_height = max(145, len(data) * 44 + 30)

    base = alt.Chart(data).encode(
        y=alt.Y(
            f"{category_col}:N",
            sort=alt.EncodingSortField(field="amount_cents", order="descending"),
            title=None,
            axis=alt.Axis(
                labelColor=MAIN_TEXT,
                labelFontSize=12,
                labelLimit=180,
                ticks=False,
                domainColor=ELEVATED_COLOR,
            ),
        ),
        x=alt.X(
            "amount_usd:Q",
            title="Exposure (USD)",
            scale=alt.Scale(domain=[0, x_max]),
            axis=alt.Axis(
                format="$,.0f",
                labelColor=SECONDARY_TEXT,
                titleColor=SECONDARY_TEXT,
                gridColor=ELEVATED_COLOR,
                domainColor=ELEVATED_COLOR,
                tickCount=4,
            ),
        ),
        tooltip=[
            alt.Tooltip(f"{category_col}:N", title=category_title),
            alt.Tooltip("amount_label:N", title="Exposure"),
            alt.Tooltip("count:Q", title="Exceptions"),
        ],
    )

    bars = base.mark_bar(color=bar_color, cornerRadiusTopRight=4, cornerRadiusBottomRight=4, height=24)
    labels = base.mark_text(
        align="left",
        baseline="middle",
        dx=6,
        color=MAIN_TEXT,
        fontSize=12,
        fontWeight=500,
    ).encode(text="amount_label:N")

    return (
        (bars + labels)
        .properties(height=chart_height)
        .configure_view(stroke=None, fill=SURFACE_COLOR)
        .configure(background=SURFACE_COLOR)
    )


def _render_exposure_charts(df: pd.DataFrame, heading_prefix: str = "") -> None:
    """Render side-by-side horizontal exposure charts from a single DataFrame."""
    if df.empty:
        st.info("No exceptions match the current selection.")
        return

    by_type = exceptions.aggregate_exposure_by_type(df)
    by_carrier = exceptions.aggregate_exposure_by_carrier(df)

    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"**{heading_prefix}Exposure by Exception Type**")
        st.altair_chart(
            _build_horizontal_bar_chart(by_type, "label", "Exception Type", PRIMARY_BLUE),
            width="stretch",
        )
    with c2:
        st.markdown(f"**{heading_prefix}Exposure by Carrier**")
        st.altair_chart(
            _build_horizontal_bar_chart(by_carrier, "carrier_code", "Carrier", PRIMARY_BLUE),
            width="stretch",
        )


def _parse_email_sections(body: str) -> tuple[dict[str, str], str]:
    """Split To/From/Subject header lines from the body without altering email content."""
    headers: dict[str, str] = {}
    lines = body.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if not line.strip():
            idx += 1
            break
        if ":" in line:
            key, val = line.split(":", 1)
            if key.strip() in ("To", "From", "Subject"):
                headers[key.strip()] = val.strip()
                idx += 1
                continue
        break
    return headers, "\n".join(lines[idx:]).strip()


def _render_email_card(title: str, email_data: dict[str, Any]) -> None:
    """Render a wrapped, readable email preview preserving exact generated text."""
    headers, content = _parse_email_sections(email_data["body"])
    with st.container(border=True):
        st.markdown(f"**{title}**")
        if "To" in headers:
            st.markdown(
                f"<p class='swiftship-email-meta'><strong>To:</strong> "
                f"{html.escape(headers['To'])}</p>",
                unsafe_allow_html=True,
            )
        if "From" in headers:
            st.markdown(
                f"<p class='swiftship-email-meta'><strong>From:</strong> "
                f"{html.escape(headers['From'])}</p>",
                unsafe_allow_html=True,
            )
        subject_text = headers.get("Subject") or email_data.get("subject", "")
        if subject_text:
            st.markdown(
                f"<p class='swiftship-email-meta'><strong>Subject:</strong> "
                f"{html.escape(subject_text)}</p>",
                unsafe_allow_html=True,
            )
        st.divider()
        st.markdown(
            f"<div class='swiftship-email-body'>{html.escape(content)}</div>",
            unsafe_allow_html=True,
        )


def _render_side_by_side_detail(conn: sqlite3.Connection, exception_id: int) -> None:
    ctx = exceptions.get_exception_context(conn, exception_id)
    exc = ctx["exception"]
    erp = ctx["erp_order"]

    type_label = exceptions.format_exception_type(exc["type"])
    st.subheader(
        f"Exception Investigation — #{exc['id']} · {type_label} "
        f"({exceptions.fmt_usd(exc['amount_cents'])})"
    )
    meta_parts = [f"Internal type: `{exc['type']}`", f"Reason: `{exc['reason']}`"]
    if exc["note"]:
        meta_parts.append(exc["note"])
    st.caption(" · ".join(meta_parts))

    col_erp, col_track, col_inv = st.columns(3)

    with col_erp:
        st.markdown("**ERP Order**")
        if erp is None:
            st.warning(f"No matching ERP order found for `{exc['order_id'] or 'N/A'}`.")
        else:
            contracted_str = (
                exceptions.fmt_usd(erp["contracted_cents"])
                if erp["contracted_cents"] is not None
                else "N/A"
            )
            st.dataframe(
                [
                    {"Field": "Order ID", "Value": erp["order_id"]},
                    {"Field": "Customer", "Value": erp["customer_name"]},
                    {"Field": "Customer Tier", "Value": erp["tier"]},
                    {"Field": "Carrier", "Value": erp["carrier_code"]},
                    {"Field": "Promised Delivery Date", "Value": erp["promised_date"]},
                    {"Field": "Order Status", "Value": erp["status"]},
                    {"Field": "Order Value", "Value": exceptions.fmt_usd(erp["value_cents"])},
                    {"Field": "Weight (kg)", "Value": str(erp["weight_kg"])},
                    {"Field": "Contracted Rate", "Value": contracted_str},
                    {"Field": "Delivered At", "Value": erp["delivered_at"] or "Not delivered"},
                    {"Field": "Latest Event Status", "Value": erp["latest_status"] or "None"},
                ],
                hide_index=True,
                width="stretch",
            )

    with col_track:
        st.markdown("**Tracking (chronological by event_time)**")
        events = ctx["tracking_events"]
        if not events:
            st.info("No tracking events recorded.")
        else:
            st.dataframe(
                [
                    {
                        "Event ID": e["event_id"],
                        "Event Timestamp (UTC)": e["event_time"],
                        "Event Status": e["status"],
                        "Arrival #": e["arrival_seq"],
                    }
                    for e in events
                ],
                hide_index=True,
                width="stretch",
            )

    with col_inv:
        st.markdown("**Billing and Invoices**")
        invoices = ctx["invoices"]
        contracted_display = (
            exceptions.fmt_usd(erp["contracted_cents"])
            if erp and erp["contracted_cents"] is not None
            else "N/A"
        )
        if not invoices:
            st.info("No invoice records found.")
        else:
            inv_rows: list[dict[str, Any]] = []
            for inv in invoices:
                is_flagged_inv = exc["invoice_id"] == inv["invoice_id"]
                risk_str = (
                    exceptions.fmt_usd(exc["amount_cents"])
                    if is_flagged_inv
                    else ("Excluded (refund)" if inv["record_type"] == "customer_refund" else "$0.00")
                )
                inv_rows.append(
                    {
                        "Invoice ID": inv["invoice_id"],
                        "Invoice Type": inv["record_type"],
                        "Original Amount": exceptions.fmt_usd(inv["amount_cents"]),
                        "Contracted Amount": (
                            contracted_display
                            if inv["record_type"] == "carrier_charge"
                            else "N/A"
                        ),
                        "Amount at Risk": risk_str,
                    }
                )
            st.dataframe(inv_rows, hide_index=True, width="stretch")

    # Preserve existing operator workflow actions persisted to audit_log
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
    _inject_minimal_styles()
    db_path = bootstrap_database()

    # A. Compact Header
    h_left, h_right = st.columns([4, 1.4])
    with h_left:
        st.markdown("<div class='swiftship-eyebrow'>SwiftShip Logistics</div>", unsafe_allow_html=True)
        st.markdown("<h1 class='swiftship-title'>Logistics Reconciliation</h1>", unsafe_allow_html=True)
        st.markdown(
            "<p class='swiftship-subtitle'>"
            "Identifies operational and financial discrepancies across ERP orders, "
            "carrier tracking, and billing ledgers."
            "</p>",
            unsafe_allow_html=True,
        )
    with h_right:
        st.markdown(
            f"<div style='text-align:right;'>"
            f"<span class='swiftship-badge'>As of {exceptions.AS_OF}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

    st.divider()

    with _open_db(db_path) as conn:
        kpis = exceptions.get_dashboard_kpis(conn)
        top_fixes = exceptions.get_top_fixes(conn, limit=3)
        refunds = exceptions.get_customer_refunds(conn)
        all_exceptions = exceptions.get_filtered_exceptions(conn)
        quarantine_rows = exceptions.get_quarantine_records(conn)
        latest_actions = exceptions.get_latest_audit_actions(conn)
        audit_rows = exceptions.get_audit_log(conn)

        all_df = exceptions.build_exceptions_dataframe(all_exceptions, latest_actions)

        # B. Financial Overview (4 existing KPIs, database-derived)
        st.subheader("Financial Overview")
        k1, k2, k3, k4 = st.columns(4)
        with k1:
            st.metric(
                "Total Amount at Risk",
                exceptions.fmt_usd(kpis["total_at_risk_cents"]),
                help="Exact reconciled financial exposure across all active exceptions (no double-counting).",
            )
            st.caption(f"{len(all_exceptions)} active exceptions reconciled")
        with k2:
            st.metric(
                "SLA Breach Rate",
                f"{kpis['sla_breach_rate'] * 100:.2f}%",
                help=(
                    f"{kpis['sla_breached_count']} breached out of "
                    f"{kpis['sla_eligible_count']} non-cancelled orders delivered or due"
                ),
            )
            st.caption(
                f"{kpis['sla_breached_count']} / {kpis['sla_eligible_count']} delivered or due orders"
            )
        with k3:
            st.metric(
                "Overcharges",
                exceptions.fmt_usd(kpis["overcharge_cents"]),
                help="Carrier billing overcharges above 102% rate tolerance, cancelled bills, or duplicates.",
            )
            st.caption(f"{kpis['overcharge_count']} disputed carrier invoices")
        with k4:
            st.metric(
                "Quarantined Records",
                str(kpis["quarantined_count"]),
                help="Unreadable or conflicting source records held safely for review.",
            )
            st.caption("Held with raw text & exact reason")

        # Sidebar Filters (internal keys preserved; human-readable labels for display)
        st.sidebar.header("Filter Exceptions")
        carrier_options = sorted({e["carrier_code"] for e in all_exceptions})
        tier_options = sorted({e["tier"] for e in all_exceptions})
        type_options = sorted({e["type"] for e in all_exceptions})

        selected_carriers = st.sidebar.multiselect(
            "Carrier",
            options=carrier_options,
            default=carrier_options,
            key="filter_carriers",
        )
        selected_tiers = st.sidebar.multiselect(
            "Customer Tier",
            options=tier_options,
            default=tier_options,
            key="filter_tiers",
        )
        selected_types = st.sidebar.multiselect(
            "Exception Type",
            options=type_options,
            default=type_options,
            format_func=exceptions.format_exception_type,
            key="filter_types",
        )

        # Shared filtered dataset: if a filter has 0 selected options, return empty result
        if not selected_carriers or not selected_tiers or not selected_types:
            filtered: list[dict[str, Any]] = []
        else:
            filtered = exceptions.get_filtered_exceptions(
                conn,
                carriers=selected_carriers,
                tiers=selected_tiers,
                types=selected_types,
            )

        filtered_df = exceptions.build_exceptions_dataframe(filtered, latest_actions)
        filtered_total_cents = int(filtered_df["amount_cents"].sum()) if not filtered_df.empty else 0

        st.sidebar.divider()
        st.sidebar.caption(
            f"Filtered scope: **{len(filtered_df)}** of {len(all_df)} exceptions · "
            f"**{exceptions.fmt_usd(filtered_total_cents)}** at risk"
        )

        tab_overview, tab_diagnosis, tab_quarantine, tab_audit = st.tabs(
            [
                f"Exceptions & Exposure ({len(filtered_df)})",
                "Diagnosis & Emails",
                f"Quarantine ({len(quarantine_rows)})",
                f"Audit Log ({len(audit_rows)})",
            ]
        )

        with tab_overview:
            # C. Operational Exposure (overall baseline)
            st.subheader("Operational Exposure")
            st.caption("Total financial exposure across the reconciled dataset, sorted by impact.")
            _render_exposure_charts(all_df)

            with st.expander("Top 3 Fixes Ranked by Dollars", expanded=False):
                st.dataframe(
                    [
                        {
                            "Rank": f"#{f['rank']}",
                            "Dollars at Risk": exceptions.fmt_usd(f["amount_cents"]),
                            "Cases": f["count"],
                            "Category": (
                                f"{exceptions.format_exception_type(f['type'])} · {f['reason']}"
                            ),
                            "Recommended Fix": f["action"],
                        }
                        for f in top_fixes
                    ],
                    hide_index=True,
                    width="stretch",
                )

            st.divider()

            # D. Exception Investigation Area with shared Graph / Table selector
            ctrl_left, ctrl_right = st.columns([3, 1.2])
            with ctrl_left:
                st.subheader("Exception Investigation")
                st.caption(
                    f"Showing {len(filtered_df)} of {len(all_df)} exceptions · "
                    f"Filtered exposure: **{exceptions.fmt_usd(filtered_total_cents)}**"
                )
            with ctrl_right:
                view_mode = st.segmented_control(
                    "View mode",
                    options=["Table", "Graph"],
                    default="Table",
                    key="exception_view_mode",
                    label_visibility="collapsed",
                )
                if view_mode is None:
                    view_mode = "Table"

            if "audit_feedback" in st.session_state:
                st.success(st.session_state.pop("audit_feedback"))

            if filtered_df.empty:
                st.info("No exceptions match the selected filters.")
            else:
                chosen_exc_id = int(filtered_df.iloc[0]["id"])

                if view_mode == "Table":
                    display_df = exceptions.format_exceptions_for_display(filtered_df)
                    selection = st.dataframe(
                        display_df,
                        hide_index=True,
                        width="stretch",
                        on_select="rerun",
                        selection_mode="single-row",
                    )
                    selected_indices = (
                        selection.selection.rows if selection and selection.selection else []
                    )
                    if selected_indices:
                        chosen_exc_id = int(filtered_df.iloc[selected_indices[0]]["id"])
                else:
                    _render_exposure_charts(filtered_df, heading_prefix="Filtered ")
                    exc_options = filtered_df["id"].tolist()
                    exc_labels = {
                        int(row["id"]): (
                            f"#{int(row['id'])} · {row['order_id'] or 'Orphan'} · "
                            f"{exceptions.format_exception_type(row['type'])} · "
                            f"{exceptions.fmt_usd(int(row['amount_cents']))}"
                        )
                        for _, row in filtered_df.iterrows()
                    }
                    chosen_exc_id = st.selectbox(
                        "Inspect exception details",
                        options=exc_options,
                        format_func=lambda eid: exc_labels[int(eid)],
                        key="graph_view_exception_select",
                    )

                st.divider()
                _render_side_by_side_detail(conn, chosen_exc_id)

            st.divider()
            refund_total = sum(r["amount_cents"] for r in refunds)
            st.subheader(
                f"Customer Refund Claims — {len(refunds)} claims ({exceptions.fmt_usd(refund_total)})"
            )
            st.caption("Displayed separately for visibility; excluded from Total Amount at Risk.")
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
                with st.container(border=True):
                    st.markdown(
                        f"**#{idx} · {diag['order_id']} · "
                        f"{exceptions.format_exception_type(diag['type'])} · "
                        f"{exceptions.fmt_usd(diag['amount_cents'])}**"
                    )
                    st.write(diag["root_cause"])

            st.divider()
            col_dispute, col_customer = st.columns(2)
            with col_dispute:
                dispute = emails.carrier_dispute_email(conn)
                _render_email_card(f"Carrier Dispute Notice ({dispute['carrier_code']})", dispute)
            with col_customer:
                update = emails.customer_update_email(conn)
                _render_email_card(f"Customer Update ({update['order_id']})", update)

        with tab_quarantine:
            st.subheader("Quarantine & Data Quality")
            st.caption(
                "Records that failed strict validation or conflicted with an existing ID. "
                "Nothing is silently dropped."
            )

            if "replay_feedback" in st.session_state:
                fb_ok, fb_msg = st.session_state.pop("replay_feedback")
                if fb_ok:
                    st.success(fb_msg)
                else:
                    st.error(fb_msg)

            q_display_rows: list[dict[str, Any]] = []
            for q in quarantine_rows:
                rec_id, plain_reason = exceptions.explain_quarantine_reason(
                    q["source"], q["raw_text"], q["reason"]
                )
                q_display_rows.append(
                    {
                        "ID": q["id"],
                        "Record ID": rec_id,
                        "Source": q["source"],
                        "Status": q["status"],
                        "Explanation": plain_reason,
                        "Technical Reason": q["reason"],
                    }
                )

            st.dataframe(q_display_rows, hide_index=True, width="stretch")

            with st.expander("Inspect raw quarantined payloads", expanded=False):
                st.dataframe(
                    [
                        {
                            "ID": q["id"],
                            "Source": q["source"],
                            "Technical Reason": q["reason"],
                            "Raw Text": q["raw_text"],
                        }
                        for q in quarantine_rows
                    ],
                    hide_index=True,
                    width="stretch",
                )

            # Preserve existing Stretch 6A Edit & Replay UI untouched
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
                            "Type": exceptions.format_exception_type(a["exception_type"]),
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
