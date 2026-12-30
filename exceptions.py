"""Reconciliation and exception-sizing engine for SwiftShip Logistics.

Applies the SQL views in rules.sql against SQLite using the fixed as-of time
2026-12-31T00:00:00Z, enforces strict no-double-counting rules, populates the
exceptions table, and computes reconciled dollar summaries and top 3 fixes.

Usage:
    python exceptions.py
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

AS_OF = "2026-12-31T00:00:00Z"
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


def rebuild_exceptions(conn: sqlite3.Connection, as_of: str = AS_OF) -> int:
    """Rebuild the exceptions table from scratch with strict no-double-counting.

    Returns the number of exception rows written.
    """
    apply_rules_views(conn, as_of=as_of)

    with conn:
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

        conn.executemany(
            "INSERT INTO exceptions "
            "(type, reason, order_id, invoice_id, event_id, carrier_code, tier, amount_cents, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows_to_insert,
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
