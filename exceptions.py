"""Reconciliation and exception-sizing engine for SwiftShip Logistics.

Applies the SQL views in rules.sql against SQLite using the fixed as-of time
2026-12-31T00:00:00Z, enforces strict no-double-counting rules, populates the
exceptions table, and computes reconciled dollar summaries and top 3 fixes.

Usage:
    python exceptions.py
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

import ingest
import seed

AS_OF = "2026-12-31T00:00:00Z"
VALID_AUDIT_ACTIONS = ("Approve Dispute", "Mark Resolved", "Escalate")

EXCEPTION_TYPE_LABELS: dict[str, str] = {
    "sla_breach": "SLA Breach",
    "billing_overcharge": "Billing Overcharge",
    "stalled_shipment": "Stalled Shipment",
    "orphan_conflict": "Orphan / Conflict",
}

_RECORD_ID_RE = re.compile(r"\b(?:ORD|INV|EVT)-[A-Za-z0-9]+\b")
DEFAULT_DB_PATH = Path(__file__).resolve().parent / "swiftship.db"
RULES_SQL_PATH = Path(__file__).resolve().parent / "rules.sql"

FIX_RECOMMENDATIONS: dict[tuple[str, str], str] = {
    ("sla_breach", "past_due_undelivered"): (
        "Escalate overdue undelivered shipments with carriers and notify affected customers"
    ),
    ("sla_breach", "delivered_late"): (
        "Enforce carrier SLA credits and tighten transit buffers for late lanes"
    ),
    ("stalled_shipment", "stalled_over_48h"): (
        "Trigger 48-hour carrier stall alerts before shipments miss their promised date"
    ),
    ("billing_overcharge", "rate_overcharge"): (
        "Dispute carrier rate-card overcharges above the 102% tolerance threshold"
    ),
    ("billing_overcharge", "cancelled_order"): (
        "Sync ERP order cancellations to carrier billing and dispute charges on cancelled orders"
    ),
    ("billing_overcharge", "duplicate_invoice"): (
        "Block duplicate shipment invoices before payment and recover double-billed charges"
    ),
    ("orphan_conflict", "orphan_invoice"): (
        "Hold and dispute carrier invoices referencing unknown ERP order IDs"
    ),
    ("orphan_conflict", "orphan_event"): (
        "Reconcile unlinked carrier tracking webhooks against ERP order IDs"
    ),
    ("orphan_conflict", "status_after_delivered"): (
        "Audit carrier webhook ordering for non-Delivered events arriving after delivery"
    ),
    ("orphan_conflict", "movement_on_cancelled"): (
        "Confirm warehouse cancellation cutoffs so cancelled orders are not tendered to carriers"
    ),
}


def fmt_usd(cents: int) -> str:
    """Format integer US cents as a dollar string (e.g. 1824100 -> '$18,241.00')."""
    sign = "-" if cents < 0 else ""
    abs_cents = abs(cents)
    return f"{sign}${abs_cents // 100:,}.{abs_cents % 100:02d}"


def apply_rules_views(conn: sqlite3.Connection, as_of: str = AS_OF) -> None:
    """Load rules.sql views and set the parameterized as_of timestamp."""
    sql_text = RULES_SQL_PATH.read_text(encoding="utf-8")
    conn.executescript(sql_text)
    conn.execute(
        "INSERT OR REPLACE INTO rule_params (key, value) VALUES ('as_of', ?)",
        (as_of,),
    )


def _exception_natural_key(
    exc_type: str,
    reason: str,
    order_id: str | None,
    invoice_id: str | None,
    event_id: str | None,
) -> tuple[str, str, str, str, str]:
    return (
        exc_type,
        reason,
        order_id or "",
        invoice_id or "",
        event_id or "",
    )


def rebuild_exceptions(conn: sqlite3.Connection, as_of: str = AS_OF) -> int:
    """Rebuild the exceptions table from scratch with strict no-double-counting.

    Preserves existing primary-key IDs for unchanged natural exception keys so
    operator audit_log entries remain linked across quarantine replays.
    Returns the number of exception rows written.
    """
    apply_rules_views(conn, as_of=as_of)

    with conn:
        existing_ids: dict[tuple[str, str, str, str, str], int] = {
            _exception_natural_key(r[1], r[2], r[3], r[4], r[5]): r[0]
            for r in conn.execute(
                "SELECT id, type, reason, order_id, invoice_id, event_id FROM exceptions"
            ).fetchall()
        }
        conn.execute("DELETE FROM exceptions")
        rows_to_insert: list[tuple[Any, ...]] = []

        # 1. SLA breaches (Enterprise 10%, Standard 5%, excluding Cancelled)
        breached_orders: set[str] = set()
        for order_id, tier, carrier, reason, amount_cents in conn.execute(
            "SELECT order_id, tier, carrier_code, reason, amount_cents "
            "FROM v_sla_breach ORDER BY order_id"
        ).fetchall():
            breached_orders.add(order_id)
            rows_to_insert.append(
                (
                    "sla_breach",
                    reason,
                    order_id,
                    None,
                    None,
                    carrier,
                    tier,
                    amount_cents,
                    f"{tier} SLA breach ({reason})",
                )
            )

        # 2. Stalled shipments (>48h without event, not delivered, not cancelled)
        # No double counting: if the order already has an SLA breach, keep the
        # stalled row for visibility at $0 with a note pointing to SLA breach.
        for order_id, tier, carrier, reason, amount_cents in conn.execute(
            "SELECT order_id, tier, carrier_code, reason, amount_cents "
            "FROM v_stalled ORDER BY order_id"
        ).fetchall():
            if order_id in breached_orders:
                effective_cents = 0
                note = "penalty counted under sla_breach"
            else:
                effective_cents = amount_cents
                note = f"{tier} shipment stalled over 48 hours"
            rows_to_insert.append(
                (
                    "stalled_shipment",
                    reason,
                    order_id,
                    None,
                    None,
                    carrier,
                    tier,
                    effective_cents,
                    note,
                )
            )

        # 3. Billing overcharges — each invoice counted at most once.
        # Priority: cancelled_order > duplicate_invoice > rate_overcharge.
        seen_invoices: set[str] = set()

        for invoice_id, order_id, carrier, tier, reason, amount_cents in conn.execute(
            "SELECT invoice_id, order_id, carrier_code, tier, reason, amount_cents "
            "FROM v_overcharge_cancelled ORDER BY invoice_id"
        ).fetchall():
            seen_invoices.add(invoice_id)
            rows_to_insert.append(
                (
                    "billing_overcharge",
                    reason,
                    order_id,
                    invoice_id,
                    None,
                    carrier,
                    tier,
                    amount_cents,
                    "carrier charge on cancelled order (full bill)",
                )
            )

        for invoice_id, order_id, carrier, tier, reason, amount_cents in conn.execute(
            "SELECT invoice_id, order_id, carrier_code, tier, reason, amount_cents "
            "FROM v_overcharge_duplicate ORDER BY invoice_id"
        ).fetchall():
            if invoice_id in seen_invoices:
                continue
            seen_invoices.add(invoice_id)
            rows_to_insert.append(
                (
                    "billing_overcharge",
                    reason,
                    order_id,
                    invoice_id,
                    None,
                    carrier,
                    tier,
                    amount_cents,
                    "duplicate carrier invoice for same shipment (full bill)",
                )
            )

        for (
            invoice_id,
            order_id,
            carrier,
            tier,
            reason,
            amount_cents,
            invoiced_cents,
            contracted_cents,
        ) in conn.execute(
            "SELECT invoice_id, order_id, carrier_code, tier, reason, "
            "amount_cents, invoiced_cents, contracted_cents "
            "FROM v_overcharge_rate ORDER BY invoice_id"
        ).fetchall():
            if invoice_id in seen_invoices:
                continue
            seen_invoices.add(invoice_id)
            rows_to_insert.append(
                (
                    "billing_overcharge",
                    reason,
                    order_id,
                    invoice_id,
                    None,
                    carrier,
                    tier,
                    amount_cents,
                    f"invoiced {fmt_usd(invoiced_cents)} vs contracted {fmt_usd(contracted_cents)}",
                )
            )

        # 4. Orphan and contradictory-status exceptions
        for event_id, order_id, carrier, tier, reason, amount_cents in conn.execute(
            "SELECT event_id, order_id, carrier_code, tier, reason, amount_cents "
            "FROM v_orphan_event ORDER BY event_id"
        ).fetchall():
            rows_to_insert.append(
                (
                    "orphan_conflict",
                    reason,
                    order_id,
                    None,
                    event_id,
                    carrier,
                    tier,
                    amount_cents,
                    "tracking event references unknown ERP order",
                )
            )

        for invoice_id, order_id, carrier, tier, reason, amount_cents in conn.execute(
            "SELECT invoice_id, order_id, carrier_code, tier, reason, amount_cents "
            "FROM v_orphan_invoice ORDER BY invoice_id"
        ).fetchall():
            rows_to_insert.append(
                (
                    "orphan_conflict",
                    reason,
                    order_id,
                    invoice_id,
                    None,
                    carrier,
                    tier,
                    amount_cents,
                    "carrier invoice references unknown ERP order",
                )
            )

        for event_id, order_id, carrier, tier, reason, amount_cents in conn.execute(
            "SELECT event_id, order_id, carrier_code, tier, reason, amount_cents "
            "FROM v_conflict_after_delivered ORDER BY event_id"
        ).fetchall():
            rows_to_insert.append(
                (
                    "orphan_conflict",
                    reason,
                    order_id,
                    None,
                    event_id,
                    carrier,
                    tier,
                    amount_cents,
                    "non-Delivered event timed after Delivered; Delivered remains effective",
                )
            )

        for event_id, order_id, carrier, tier, reason, amount_cents, has_bill in conn.execute(
            "SELECT event_id, order_id, carrier_code, tier, reason, amount_cents, has_bill "
            "FROM v_conflict_cancelled_movement ORDER BY event_id"
        ).fetchall():
            note = (
                "bill counted under billing_overcharge (cancelled_order)"
                if has_bill
                else "tracking movement on cancelled order (unbilled)"
            )
            rows_to_insert.append(
                (
                    "orphan_conflict",
                    reason,
                    order_id,
                    None,
                    event_id,
                    carrier,
                    tier,
                    amount_cents,
                    note,
                )
            )

        preserved_rows: list[tuple[Any, ...]] = []
        fresh_rows: list[tuple[Any, ...]] = []
        used_ids: set[int] = set()
        for row in rows_to_insert:
            key = _exception_natural_key(row[0], row[1], row[2], row[3], row[4])
            prior_id = existing_ids.get(key)
            if prior_id is not None and prior_id not in used_ids:
                used_ids.add(prior_id)
                preserved_rows.append((prior_id, *row))
            else:
                fresh_rows.append(row)

        if preserved_rows:
            conn.executemany(
                "INSERT INTO exceptions "
                "(id, type, reason, order_id, invoice_id, event_id, "
                "carrier_code, tier, amount_cents, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                preserved_rows,
            )
        if fresh_rows:
            conn.executemany(
                "INSERT INTO exceptions "
                "(type, reason, order_id, invoice_id, event_id, "
                "carrier_code, tier, amount_cents, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                fresh_rows,
            )

    return len(rows_to_insert)


def get_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return total dollars at risk (cents) and reconciled breakdowns by type and carrier."""
    total_cents = conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM exceptions"
    ).fetchone()[0]

    by_type = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT type, COALESCE(SUM(amount_cents), 0) "
            "FROM exceptions GROUP BY type ORDER BY SUM(amount_cents) DESC, type ASC"
        ).fetchall()
    }

    by_carrier = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT carrier_code, COALESCE(SUM(amount_cents), 0) "
            "FROM exceptions GROUP BY carrier_code "
            "ORDER BY SUM(amount_cents) DESC, carrier_code ASC"
        ).fetchall()
    }

    if sum(by_type.values()) != total_cents:
        raise ValueError(
            f"Type breakdown ({sum(by_type.values())}) does not reconcile with total ({total_cents})"
        )
    if sum(by_carrier.values()) != total_cents:
        raise ValueError(
            f"Carrier breakdown ({sum(by_carrier.values())}) does not reconcile with total ({total_cents})"
        )

    return {
        "total_cents": total_cents,
        "by_type": by_type,
        "by_carrier": by_carrier,
    }


def get_top_fixes(conn: sqlite3.Connection, limit: int = 3) -> list[dict[str, Any]]:
    """Return top remediation fixes grouped by (type, reason), ranked by dollars at risk."""
    rows = conn.execute(
        "SELECT type, reason, COUNT(*) AS exc_count, COALESCE(SUM(amount_cents), 0) AS total_cents "
        "FROM exceptions "
        "GROUP BY type, reason "
        "HAVING total_cents > 0 "
        "ORDER BY total_cents DESC, type ASC, reason ASC "
        "LIMIT ?",
        (limit,),
    ).fetchall()

    return [
        {
            "rank": idx,
            "type": exc_type,
            "reason": reason,
            "count": exc_count,
            "amount_cents": amount_cents,
            "action": FIX_RECOMMENDATIONS.get((exc_type, reason), f"Resolve {exc_type} ({reason})"),
        }
        for idx, (exc_type, reason, exc_count, amount_cents) in enumerate(rows, start=1)
    ]


def get_customer_refunds(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return customer refund claims (shown separately, excluded from total risk)."""
    rows = conn.execute(
        "SELECT invoice_id, order_id, carrier_code, amount_cents, invoice_date "
        "FROM invoices WHERE record_type = 'customer_refund' ORDER BY invoice_id"
    ).fetchall()
    return [
        {
            "invoice_id": r[0],
            "order_id": r[1],
            "carrier_code": r[2],
            "amount_cents": r[3],
            "invoice_date": r[4],
        }
        for r in rows
    ]


def ensure_database(
    db_path: Path = DEFAULT_DB_PATH,
    data_dir: Path = ingest.DEFAULT_DATA_DIR,
    as_of: str = AS_OF,
) -> None:
    """Seed (if needed), ingest, and reconcile automatically on first run."""
    needs_bootstrap = not db_path.exists()
    if not needs_bootstrap:
        with sqlite3.connect(db_path) as conn:
            has_orders = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='orders'"
            ).fetchone()
            needs_bootstrap = has_orders is None

    if needs_bootstrap:
        if not (data_dir / "orders.csv").exists():
            seed.generate_all(data_dir)
        ingest.ingest_all(data_dir=data_dir, db_path=db_path)
        run_reconciliation(db_path=db_path, as_of=as_of)


def get_dashboard_kpis(conn: sqlite3.Connection) -> dict[str, Any]:
    """Compute top-level KPIs from SQLite without any estimates."""
    total_at_risk_cents = conn.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM exceptions"
    ).fetchone()[0]

    sla_breached_count = conn.execute(
        "SELECT COUNT(*) FROM exceptions WHERE type = 'sla_breach'"
    ).fetchone()[0]

    sla_eligible_count = conn.execute(
        "SELECT COUNT(*) FROM v_order_facts "
        "WHERE status <> 'Cancelled' "
        "  AND (delivered_at IS NOT NULL "
        "       OR deadline_utc <= (SELECT value FROM rule_params WHERE key = 'as_of'))"
    ).fetchone()[0]

    sla_breach_rate = (
        sla_breached_count / sla_eligible_count if sla_eligible_count > 0 else 0.0
    )

    overcharge_count, overcharge_cents = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(amount_cents), 0) "
        "FROM exceptions WHERE type = 'billing_overcharge'"
    ).fetchone()

    quarantined_count = conn.execute(
        "SELECT COUNT(*) FROM quarantine WHERE status = 'open'"
    ).fetchone()[0]

    return {
        "total_at_risk_cents": total_at_risk_cents,
        "sla_breached_count": sla_breached_count,
        "sla_eligible_count": sla_eligible_count,
        "sla_breach_rate": sla_breach_rate,
        "overcharge_count": overcharge_count,
        "overcharge_cents": overcharge_cents,
        "quarantined_count": quarantined_count,
    }


def get_filtered_exceptions(
    conn: sqlite3.Connection,
    carriers: list[str] | None = None,
    tiers: list[str] | None = None,
    types: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return exceptions filtered by carrier, customer tier, and exception type."""
    clauses: list[str] = []
    params: list[Any] = []

    if carriers:
        placeholders = ",".join("?" for _ in carriers)
        clauses.append(f"carrier_code IN ({placeholders})")
        params.extend(carriers)

    if tiers:
        include_null = "N/A" in tiers
        named_tiers = [t for t in tiers if t != "N/A"]
        tier_parts: list[str] = []
        if named_tiers:
            placeholders = ",".join("?" for _ in named_tiers)
            tier_parts.append(f"tier IN ({placeholders})")
            params.extend(named_tiers)
        if include_null:
            tier_parts.append("tier IS NULL")
        if tier_parts:
            clauses.append("(" + " OR ".join(tier_parts) + ")")

    if types:
        placeholders = ",".join("?" for _ in types)
        clauses.append(f"type IN ({placeholders})")
        params.extend(types)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = (
        "SELECT id, type, reason, order_id, invoice_id, event_id, "
        "carrier_code, tier, amount_cents, note "
        f"FROM exceptions {where_sql} "
        "ORDER BY amount_cents DESC, id ASC"
    )
    rows = conn.execute(query, params).fetchall()
    return [
        {
            "id": r[0],
            "type": r[1],
            "reason": r[2],
            "order_id": r[3] or "",
            "invoice_id": r[4] or "",
            "event_id": r[5] or "",
            "carrier_code": r[6],
            "tier": r[7] or "N/A",
            "amount_cents": r[8],
            "note": r[9] or "",
        }
        for r in rows
    ]


def get_exception_context(conn: sqlite3.Connection, exception_id: int) -> dict[str, Any]:
    """Fetch side-by-side ERP order, tracking events, and invoices for an exception."""
    exc_row = conn.execute(
        "SELECT id, type, reason, order_id, invoice_id, event_id, "
        "carrier_code, tier, amount_cents, note "
        "FROM exceptions WHERE id = ?",
        (exception_id,),
    ).fetchone()
    if exc_row is None:
        raise ValueError(f"exception_id {exception_id} not found")

    exc = {
        "id": exc_row[0],
        "type": exc_row[1],
        "reason": exc_row[2],
        "order_id": exc_row[3],
        "invoice_id": exc_row[4],
        "event_id": exc_row[5],
        "carrier_code": exc_row[6],
        "tier": exc_row[7],
        "amount_cents": exc_row[8],
        "note": exc_row[9],
    }

    order_id = exc["order_id"]
    erp_order: dict[str, Any] | None = None
    if order_id:
        ord_row = conn.execute(
            "SELECT f.order_id, f.customer_name, f.tier, f.carrier_code, f.value_cents, "
            "f.weight_kg, f.promised_date, f.status, f.delivered_at, f.last_event_at, "
            "f.latest_status, (rc.base_cents + rc.per_kg_cents * f.weight_kg) AS contracted_cents "
            "FROM v_order_facts f "
            "LEFT JOIN rate_card rc ON rc.carrier_code = f.carrier_code "
            "WHERE f.order_id = ?",
            (order_id,),
        ).fetchone()
        if ord_row is not None:
            erp_order = {
                "order_id": ord_row[0],
                "customer_name": ord_row[1],
                "tier": ord_row[2],
                "carrier_code": ord_row[3],
                "value_cents": ord_row[4],
                "weight_kg": ord_row[5],
                "promised_date": ord_row[6],
                "status": ord_row[7],
                "delivered_at": ord_row[8],
                "last_event_at": ord_row[9],
                "latest_status": ord_row[10],
                "contracted_cents": ord_row[11],
            }

    tracking_rows = conn.execute(
        "SELECT event_id, order_id, carrier_code, status, event_time, arrival_seq "
        "FROM events WHERE order_id = ? OR event_id = ? "
        "ORDER BY event_time ASC, arrival_seq ASC",
        (order_id or "", exc["event_id"] or ""),
    ).fetchall()
    tracking_events = [
        {
            "event_id": r[0],
            "order_id": r[1],
            "carrier_code": r[2],
            "status": r[3],
            "event_time": r[4],
            "arrival_seq": r[5],
        }
        for r in tracking_rows
    ]

    invoice_rows = conn.execute(
        "SELECT invoice_id, order_id, carrier_code, record_type, amount_cents, invoice_date "
        "FROM invoices WHERE order_id = ? OR invoice_id = ? "
        "ORDER BY invoice_date ASC, invoice_id ASC",
        (order_id or "", exc["invoice_id"] or ""),
    ).fetchall()
    invoices = [
        {
            "invoice_id": r[0],
            "order_id": r[1],
            "carrier_code": r[2],
            "record_type": r[3],
            "amount_cents": r[4],
            "invoice_date": r[5],
        }
        for r in invoice_rows
    ]

    return {
        "exception": exc,
        "erp_order": erp_order,
        "tracking_events": tracking_events,
        "invoices": invoices,
    }


def get_quarantine_records(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return all quarantined records ordered by ID."""
    rows = conn.execute(
        "SELECT id, source, reason, raw_text, status FROM quarantine ORDER BY id ASC"
    ).fetchall()
    return [
        {
            "id": r[0],
            "source": r[1],
            "reason": r[2],
            "raw_text": r[3],
            "status": r[4],
        }
        for r in rows
    ]


def record_audit_action(
    conn: sqlite3.Connection,
    exception_id: int,
    action: str,
    note: str = "",
) -> int:
    """Persist an operator action (Approve Dispute / Mark Resolved / Escalate) to audit_log."""
    if action not in VALID_AUDIT_ACTIONS:
        raise ValueError(
            f"invalid audit action {action!r} (expected one of {VALID_AUDIT_ACTIONS})"
        )
    exists = conn.execute(
        "SELECT 1 FROM exceptions WHERE id = ?", (exception_id,)
    ).fetchone()
    if exists is None:
        raise ValueError(f"exception_id {exception_id} not found")

    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with conn:
        cur = conn.execute(
            "INSERT INTO audit_log (exception_id, action, note, created_at) "
            "VALUES (?, ?, ?, ?)",
            (exception_id, action, note.strip(), created_at),
        )
    return int(cur.lastrowid)


def get_latest_audit_actions(conn: sqlite3.Connection) -> dict[int, str]:
    """Return mapping of exception_id -> most recent action from audit_log."""
    rows = conn.execute(
        "SELECT exception_id, action FROM audit_log ORDER BY id ASC"
    ).fetchall()
    return {exc_id: action for exc_id, action in rows}


def get_audit_log(
    conn: sqlite3.Connection,
    exception_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return persisted audit_log entries, newest first."""
    if exception_id is not None:
        rows = conn.execute(
            "SELECT a.id, a.exception_id, e.order_id, e.type, a.action, a.note, a.created_at "
            "FROM audit_log a "
            "LEFT JOIN exceptions e ON e.id = a.exception_id "
            "WHERE a.exception_id = ? "
            "ORDER BY a.id DESC",
            (exception_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT a.id, a.exception_id, e.order_id, e.type, a.action, a.note, a.created_at "
            "FROM audit_log a "
            "LEFT JOIN exceptions e ON e.id = a.exception_id "
            "ORDER BY a.id DESC"
        ).fetchall()

    return [
        {
            "id": r[0],
            "exception_id": r[1],
            "order_id": r[2] or "",
            "exception_type": r[3] or "",
            "action": r[4],
            "note": r[5] or "",
            "created_at": r[6],
        }
        for r in rows
    ]


def format_exception_type(exc_type: str | None) -> str:
    """Return a human-readable display label without mutating internal exception types."""
    if exc_type is None or not str(exc_type).strip():
        return "Unknown"
    cleaned = str(exc_type).strip()
    if cleaned in EXCEPTION_TYPE_LABELS:
        return EXCEPTION_TYPE_LABELS[cleaned]
    return cleaned.replace("_", " ").title()


def build_exceptions_dataframe(
    rows: list[dict[str, Any]],
    latest_actions: dict[int, str] | None = None,
) -> pd.DataFrame:
    """Build the canonical filtered exceptions DataFrame shared by Graph and Table views."""
    columns = [
        "id",
        "order_id",
        "invoice_id",
        "event_id",
        "carrier_code",
        "type",
        "reason",
        "tier",
        "amount_cents",
        "note",
        "status",
    ]
    if not rows:
        empty = pd.DataFrame(columns=columns)
        empty["amount_cents"] = empty["amount_cents"].astype("int64")
        return empty

    actions = latest_actions or {}
    normalised: list[dict[str, Any]] = []
    for row in rows:
        carrier = str(row.get("carrier_code") or "").strip() or "UNKNOWN"
        exc_type = str(row.get("type") or "").strip() or "unknown"
        tier = str(row.get("tier") or "").strip() or "N/A"
        exc_id = row.get("id")
        normalised.append(
            {
                "id": exc_id,
                "order_id": str(row.get("order_id") or "").strip(),
                "invoice_id": str(row.get("invoice_id") or "").strip(),
                "event_id": str(row.get("event_id") or "").strip(),
                "carrier_code": carrier,
                "type": exc_type,
                "reason": str(row.get("reason") or "").strip(),
                "tier": tier,
                "amount_cents": int(row.get("amount_cents") or 0),
                "note": str(row.get("note") or "").strip(),
                "status": actions.get(exc_id, "Open"),
            }
        )
    return pd.DataFrame(normalised, columns=columns)


def format_exceptions_for_display(df: pd.DataFrame) -> pd.DataFrame:
    """Create a display-only copy of the filtered DataFrame for the Table view.

    Original internal identifiers and columns in `df` are never modified.
    """
    display_columns = [
        "Exception ID",
        "Order ID",
        "Carrier",
        "Exception Type",
        "Customer Tier",
        "Amount at Risk",
        "Status",
    ]
    if df.empty:
        return pd.DataFrame(columns=display_columns)

    display_df = df.copy()
    return pd.DataFrame(
        {
            "Exception ID": display_df["id"],
            "Order ID": display_df["order_id"].apply(lambda v: v if str(v).strip() else "—"),
            "Carrier": display_df["carrier_code"].apply(
                lambda v: str(v).strip() if pd.notna(v) and str(v).strip() else "UNKNOWN"
            ),
            "Exception Type": display_df["type"].apply(format_exception_type),
            "Customer Tier": display_df["tier"].apply(
                lambda v: str(v).strip() if pd.notna(v) and str(v).strip() else "N/A"
            ),
            "Amount at Risk": display_df["amount_cents"].apply(lambda c: fmt_usd(int(c))),
            "Status": display_df["status"],
        },
        columns=display_columns,
    )


def aggregate_exposure_by_type(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate financial exposure by exception type from a shared filtered DataFrame."""
    columns = ["type", "label", "count", "amount_cents", "amount_usd", "amount_label"]
    if df.empty:
        return pd.DataFrame(columns=columns)

    working = df.copy()
    working["type"] = working["type"].apply(
        lambda v: str(v).strip() if pd.notna(v) and str(v).strip() else "unknown"
    )
    grouped = (
        working.groupby("type", as_index=False)
        .agg(count=("amount_cents", "size"), amount_cents=("amount_cents", "sum"))
    )
    grouped["amount_cents"] = grouped["amount_cents"].astype("int64")
    grouped["label"] = grouped["type"].apply(format_exception_type)
    grouped["amount_usd"] = grouped["amount_cents"] / 100.0
    grouped["amount_label"] = grouped["amount_cents"].apply(lambda c: fmt_usd(int(c)))
    grouped = grouped.sort_values(
        by=["amount_cents", "label"], ascending=[False, True]
    ).reset_index(drop=True)
    return grouped[columns]


def aggregate_exposure_by_carrier(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate financial exposure by carrier from a shared filtered DataFrame."""
    columns = ["carrier_code", "count", "amount_cents", "amount_usd", "amount_label"]
    if df.empty:
        return pd.DataFrame(columns=columns)

    working = df.copy()
    working["carrier_code"] = working["carrier_code"].apply(
        lambda v: str(v).strip() if pd.notna(v) and str(v).strip() else "UNKNOWN"
    )
    grouped = (
        working.groupby("carrier_code", as_index=False)
        .agg(count=("amount_cents", "size"), amount_cents=("amount_cents", "sum"))
    )
    grouped["amount_cents"] = grouped["amount_cents"].astype("int64")
    grouped["amount_usd"] = grouped["amount_cents"] / 100.0
    grouped["amount_label"] = grouped["amount_cents"].apply(lambda c: fmt_usd(int(c)))
    grouped = grouped.sort_values(
        by=["amount_cents", "carrier_code"], ascending=[False, True]
    ).reset_index(drop=True)
    return grouped[columns]


def explain_quarantine_reason(source: str, raw_text: str, reason: str) -> tuple[str, str]:
    """Return (record_id, plain_english_explanation) for a quarantined record."""
    match = _RECORD_ID_RE.search(raw_text or "")
    record_id = match.group(0) if match else "Unknown"
    lowered = (reason or "").lower()

    if lowered.startswith("conflict:"):
        summary = "Conflicting duplicate ID; the first valid record was kept."
    elif "malformed csv row" in lowered:
        summary = "Incomplete CSV row with missing or extra columns."
    elif "currency symbol" in lowered:
        summary = "Currency symbol does not match the currency code."
    elif "date" in lowered or "timestamp" in lowered:
        summary = "Invalid or unsupported date format (expected ISO 8601, DD/MM/YYYY, or DD-Mon-YYYY)."
    elif "money" in lowered:
        summary = "Non-numeric or improperly formatted monetary amount."
    elif "order_id" in lowered:
        summary = "Missing required Order ID."
    elif "status" in lowered:
        summary = "Unrecognized carrier tracking status."
    else:
        summary = f"Failed {source} validation rules."

    return record_id, summary


def run_reconciliation(
    db_path: Path = DEFAULT_DB_PATH,
    as_of: str = AS_OF,
) -> dict[str, Any]:
    """Rebuild exceptions and return full summary, top fixes, and refund claims."""
    with sqlite3.connect(db_path) as conn:
        count = rebuild_exceptions(conn, as_of=as_of)
        summary = get_summary(conn)
        top_fixes = get_top_fixes(conn, limit=3)
        refunds = get_customer_refunds(conn)

    return {
        "exception_count": count,
        "summary": summary,
        "top_fixes": top_fixes,
        "customer_refunds": refunds,
    }


def main() -> None:
    result = run_reconciliation()
    summary = result["summary"]

    print(f"Reconciliation complete (as of {AS_OF}):")
    print(f"  Exceptions raised: {result['exception_count']}")
    print(f"  Total at risk:     {fmt_usd(summary['total_cents'])}")

    print("\nBy exception type:")
    for exc_type, cents in summary["by_type"].items():
        print(f"  {exc_type:20s} {fmt_usd(cents)}")

    print("\nBy carrier:")
    for carrier, cents in summary["by_carrier"].items():
        print(f"  {carrier:20s} {fmt_usd(cents)}")

    print("\nTop 3 fixes ranked by dollars:")
    for fix in result["top_fixes"]:
        print(
            f"  #{fix['rank']} {fmt_usd(fix['amount_cents'])} "
            f"[{fix['type']}/{fix['reason']}, {fix['count']} cases] - {fix['action']}"
        )

    refunds = result["customer_refunds"]
    refund_total = sum(r["amount_cents"] for r in refunds)
    print(f"\nCustomer refund claims (excluded from total): {len(refunds)} ({fmt_usd(refund_total)})")


if __name__ == "__main__":
    main()
