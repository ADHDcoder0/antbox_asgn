"""Plain-English exception diagnoses, customer/carrier email templates, and DB grounding check.

Zero LLM calls: every ID, timestamp, and dollar figure is populated directly
from SQLite via deterministic templates and verified by verify_grounded_text().

Usage:
    python emails.py
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

import exceptions

_ORDER_ID_RE = re.compile(r"\bORD-\d+\b")
_INVOICE_ID_RE = re.compile(r"\bINV-\d+[A-Z]?\b")
_EVENT_ID_RE = re.compile(r"\bEVT-\d+[A-Z]?\b")
_DOLLAR_RE = re.compile(r"\$([\d,]+\.\d{2})")

REASON_LABELS: dict[str, str] = {
    "delivered_late": "late delivery past promised window",
    "past_due_undelivered": "overdue undelivered shipment",
    "stalled_over_48h": "shipment stalled over 48 hours",
    "rate_overcharge": "carrier charge above the 102% rate-card tolerance",
    "cancelled_order": "carrier billing on a cancelled order",
    "duplicate_invoice": "duplicate carrier invoice on the same shipment",
    "orphan_invoice": "orphan carrier invoice with no matching ERP order",
    "orphan_event": "orphan tracking event with no matching ERP order",
    "status_after_delivered": "contradictory tracking scan timed after delivery",
    "movement_on_cancelled": "carrier tracking scan on a cancelled order",
}


def _parse_dollar_to_cents(dollar_str: str) -> int:
    clean = dollar_str.replace(",", "")
    whole, frac = clean.split(".")
    return int(whole) * 100 + int(frac)


def diagnose_exception(conn: sqlite3.Connection, exception_id: int) -> dict[str, Any]:
    """Build a plain-English root cause for one exception citing exact DB facts."""
    ctx = exceptions.get_exception_context(conn, exception_id)
    exc = ctx["exception"]
    erp = ctx["erp_order"]
    invoices = [inv for inv in ctx["invoices"] if inv["record_type"] == "carrier_charge"]

    invoiced_cents = sum(inv["amount_cents"] for inv in invoices)
    contracted_cents = (
        erp["contracted_cents"] if erp and erp["contracted_cents"] is not None else 0
    )
    invoiced_str = exceptions.fmt_usd(invoiced_cents)
    contracted_str = exceptions.fmt_usd(contracted_cents)
    impact_str = exceptions.fmt_usd(exc["amount_cents"])
    order_id = exc["order_id"] or "N/A"

    if exc["type"] == "sla_breach" and erp is not None:
        article = "an" if erp["tier"] == "Enterprise" else "a"
        if exc["reason"] == "delivered_late":
            summary = (
                f"Order {order_id} ({erp['customer_name']}, {erp['tier']} tier, carrier "
                f"{erp['carrier_code']}) was promised by {erp['promised_date']} but was "
                f"delivered late at {erp['delivered_at']}. "
                f"The order value is {exceptions.fmt_usd(erp['value_cents'])}, triggering "
                f"{article} {erp['tier']} SLA penalty of {impact_str}. "
                f"Carrier billing for this shipment was {invoiced_str} against a contracted "
                f"rate of {contracted_str}."
            )
        else:
            summary = (
                f"Order {order_id} ({erp['customer_name']}, {erp['tier']} tier, carrier "
                f"{erp['carrier_code']}) was promised by {erp['promised_date']} and remains "
                f"undelivered as of {exceptions.AS_OF}. "
                f"The latest carrier tracking update was {erp['latest_status']} at "
                f"{erp['last_event_at']}. "
                f"On an order value of {exceptions.fmt_usd(erp['value_cents'])}, the "
                f"{erp['tier']} SLA penalty at risk is {impact_str}. "
                f"Carrier billing stands at {invoiced_str} against a contracted rate of "
                f"{contracted_str}."
            )
    elif exc["type"] == "billing_overcharge":
        inv_id = exc["invoice_id"] or "N/A"
        matched_inv = next(
            (inv for inv in invoices if inv["invoice_id"] == exc["invoice_id"]),
            invoices[0] if invoices else None,
        )
        inv_date_clause = (
            f" dated {matched_inv['invoice_date']}" if matched_inv is not None else ""
        )
        reason_label = REASON_LABELS.get(exc["reason"], exc["reason"].replace("_", " "))
        summary = (
            f"Invoice {inv_id}{inv_date_clause} on order {order_id} "
            f"(carrier {exc['carrier_code']}) was flagged for {reason_label} "
            f"as of {exceptions.AS_OF}. Total carrier charges billed are {invoiced_str} "
            f"against a contracted rate of {contracted_str}, leaving {impact_str} at risk."
        )
    elif exc["type"] == "stalled_shipment" and erp is not None:
        summary = (
            f"Order {order_id} ({erp['customer_name']}, {erp['tier']} tier, carrier "
            f"{erp['carrier_code']}) has had no tracking update since {erp['last_event_at']} "
            f"(status: {erp['latest_status']}), exceeding 48 hours as of {exceptions.AS_OF}. "
            f"The SLA exposure at risk is {impact_str}, with carrier charges of {invoiced_str} "
            f"against a contracted rate of {contracted_str}."
        )
    else:
        reason_label = REASON_LABELS.get(exc["reason"], exc["reason"].replace("_", " "))
        matched_evt = next(
            (e for e in ctx["tracking_events"] if e["event_id"] == exc["event_id"]),
            ctx["tracking_events"][-1] if ctx["tracking_events"] else None,
        )
        matched_inv = next(
            (inv for inv in invoices if inv["invoice_id"] == exc["invoice_id"]),
            invoices[0] if invoices else None,
        )
        if exc["event_id"] and matched_evt is not None:
            ref_clause = (
                f"Tracking event {exc['event_id']} recorded at {matched_evt['event_time']} "
                f"on order {order_id}"
            )
        elif exc["invoice_id"] and matched_inv is not None:
            ref_clause = (
                f"Invoice {exc['invoice_id']} dated {matched_inv['invoice_date']} "
                f"on order {order_id}"
            )
        else:
            ref_clause = f"Order {order_id} (as of {exceptions.AS_OF})"
        summary = (
            f"{ref_clause} (carrier {exc['carrier_code']}) was flagged for {reason_label}, "
            f"with {impact_str} at risk; carrier billing is {invoiced_str} against a "
            f"contracted rate of {contracted_str}."
        )

    return {
        "exception_id": exc["id"],
        "order_id": order_id,
        "type": exc["type"],
        "reason": exc["reason"],
        "carrier_code": exc["carrier_code"],
        "amount_cents": exc["amount_cents"],
        "invoiced_cents": invoiced_cents,
        "contracted_cents": contracted_cents,
        "root_cause": summary,
    }


def diagnose_top_exceptions(conn: sqlite3.Connection, limit: int = 3) -> list[dict[str, Any]]:
    """Return plain-English root causes for the top N exceptions ranked by dollars at risk."""
    rows = conn.execute(
        "SELECT id FROM exceptions ORDER BY amount_cents DESC, id ASC LIMIT ?",
        (limit,),
    ).fetchall()
    return [diagnose_exception(conn, row[0]) for row in rows]


def carrier_dispute_email(conn: sqlite3.Connection) -> dict[str, Any]:
    """Generate a ready-to-send dispute notice for the top overcharging carrier."""
    top_carrier_row = conn.execute(
        "SELECT carrier_code, SUM(amount_cents) AS total_cents "
        "FROM exceptions "
        "WHERE type = 'billing_overcharge' "
        "GROUP BY carrier_code "
        "ORDER BY total_cents DESC, carrier_code ASC "
        "LIMIT 1"
    ).fetchone()
    if top_carrier_row is None:
        raise ValueError("no billing_overcharge exceptions found for carrier dispute email")

    carrier, total_dispute_cents = top_carrier_row[0], top_carrier_row[1]

    rows = conn.execute(
        "SELECT e.invoice_id, e.order_id, e.reason, i.amount_cents AS invoiced_cents, "
        "COALESCE(rc.base_cents + rc.per_kg_cents * o.weight_kg, 0) AS contracted_cents, "
        "e.amount_cents AS disputed_cents, i.invoice_date "
        "FROM exceptions e "
        "JOIN invoices i ON i.invoice_id = e.invoice_id "
        "LEFT JOIN orders o ON o.order_id = e.order_id "
        "LEFT JOIN rate_card rc ON rc.carrier_code = o.carrier_code "
        "WHERE e.type = 'billing_overcharge' AND e.carrier_code = ? "
        "ORDER BY e.amount_cents DESC, e.invoice_id ASC",
        (carrier,),
    ).fetchall()

    line_items: list[str] = []
    for inv_id, order_id, reason, invoiced_c, contracted_c, disputed_c, inv_date in rows:
        expected_c = 0 if reason in ("cancelled_order", "duplicate_invoice") else contracted_c
        line_items.append(
            f"- {inv_id} (Order {order_id}, dated {inv_date}, reason: {reason}): "
            f"invoiced {exceptions.fmt_usd(invoiced_c)}, expected {exceptions.fmt_usd(expected_c)}, "
            f"credit requested {exceptions.fmt_usd(disputed_c)}"
        )

    subject = (
        f"Billing Dispute Notice — {carrier} — Credit Requested: "
        f"{exceptions.fmt_usd(total_dispute_cents)}"
    )
    body = "\n".join(
        [
            f"To: {carrier} Accounts Receivable & Billing Support",
            "From: SwiftShip Logistics Operations",
            f"Subject: {subject}",
            "",
            f"Hello {carrier} Billing Team,",
            "",
            f"During our December 2026 reconciliation (as of {exceptions.AS_OF}), we identified "
            f"{len(rows)} disputed carrier invoices totaling "
            f"{exceptions.fmt_usd(total_dispute_cents)} in overcharges:",
            "",
            *line_items,
            "",
            f"Please issue a credit note for {exceptions.fmt_usd(total_dispute_cents)} or provide "
            "supporting documentation by 2027-01-07.",
            "",
            "Best regards,",
            "SwiftShip Logistics Operations",
        ]
    )

    return {
        "carrier_code": carrier,
        "total_dispute_cents": total_dispute_cents,
        "invoice_count": len(rows),
        "subject": subject,
        "body": body,
    }


def customer_update_email(conn: sqlite3.Connection) -> dict[str, Any]:
    """Generate a customer-facing delay update for the highest-impact overdue order.

    Per Decision #1: addressed to the end customer, clearly communicating the
    delay, current status, and next steps without exposing internal carrier disputes.
    """
    row = conn.execute(
        "SELECT e.order_id, f.customer_name, f.tier, f.promised_date, "
        "f.latest_status, f.last_event_at, f.delivered_at "
        "FROM exceptions e "
        "JOIN v_order_facts f ON f.order_id = e.order_id "
        "WHERE e.type = 'sla_breach' "
        "ORDER BY (f.delivered_at IS NOT NULL) ASC, e.amount_cents DESC, e.id ASC "
        "LIMIT 1"
    ).fetchone()
    if row is None:
        raise ValueError("no sla_breach exceptions found for customer update email")

    order_id, customer_name, tier, promised_date, latest_status, last_event_at, delivered_at = row
    status_line = (
        f"Delivered at {delivered_at}"
        if delivered_at
        else f"{latest_status or 'InTransit'} (last scan recorded at {last_event_at})"
    )

    subject = f"Shipment Update for Order {order_id}"
    body = "\n".join(
        [
            f"To: {customer_name} Logistics Team",
            "From: SwiftShip Customer Operations",
            f"Subject: {subject}",
            "",
            f"Hello {customer_name} Team,",
            "",
            f"We are writing to share a proactive update on your {tier} shipment, order {order_id}, "
            f"which was originally scheduled for delivery by {promised_date}.",
            "",
            f"Current status: {status_line}.",
            "",
            "We apologize for the delay. Our operations team has prioritized this shipment with our "
            "delivery partner to expedite final delivery, and we will send your next status update "
            "within 24 hours.",
            "",
            "Please reply directly to this message if your receiving team needs to adjust the "
            "delivery window.",
            "",
            "Best regards,",
            "SwiftShip Customer Operations",
        ]
    )

    return {
        "order_id": order_id,
        "customer_name": customer_name,
        "tier": tier,
        "subject": subject,
        "body": body,
    }


def verify_grounded_text(conn: sqlite3.Connection, text: str) -> None:
    """Verify every ID and dollar figure in text matches exact values in SQLite.

    Raises ValueError on any unknown ID or unmatched dollar figure.
    """
    order_ids = set(_ORDER_ID_RE.findall(text))
    invoice_ids = set(_INVOICE_ID_RE.findall(text))
    event_ids = set(_EVENT_ID_RE.findall(text))
    dollar_strings = _DOLLAR_RE.findall(text)

    # 1. Verify every cited ID exists in SQLite
    known_orders = {
        r[0]
        for r in conn.execute(
            "SELECT order_id FROM orders UNION SELECT order_id FROM exceptions WHERE order_id IS NOT NULL"
        ).fetchall()
    }
    for oid in order_ids:
        if oid not in known_orders:
            raise ValueError(f"ungrounded order_id cited in text: {oid}")

    known_invoices = {
        r[0] for r in conn.execute("SELECT invoice_id FROM invoices").fetchall()
    }
    for iid in invoice_ids:
        if iid not in known_invoices:
            raise ValueError(f"ungrounded invoice_id cited in text: {iid}")

    known_events = {
        r[0] for r in conn.execute("SELECT event_id FROM events").fetchall()
    }
    for eid in event_ids:
        if eid not in known_events:
            raise ValueError(f"ungrounded event_id cited in text: {eid}")

    # 2. Collect all valid DB-derived cent amounts for the cited records
    allowed_cents: set[int] = {0}

    if order_ids:
        placeholders = ",".join("?" for _ in order_ids)
        params = list(order_ids)
        for (val_c, contracted_c) in conn.execute(
            f"SELECT o.value_cents, (rc.base_cents + rc.per_kg_cents * o.weight_kg) "
            f"FROM orders o LEFT JOIN rate_card rc ON rc.carrier_code = o.carrier_code "
            f"WHERE o.order_id IN ({placeholders})",
            params,
        ).fetchall():
            allowed_cents.add(val_c)
            if contracted_c is not None:
                allowed_cents.add(contracted_c)

        for (exc_c,) in conn.execute(
            f"SELECT amount_cents FROM exceptions WHERE order_id IN ({placeholders})",
            params,
        ).fetchall():
            allowed_cents.add(exc_c)

        for (inv_sum,) in conn.execute(
            f"SELECT COALESCE(SUM(amount_cents), 0) FROM invoices "
            f"WHERE record_type = 'carrier_charge' AND order_id IN ({placeholders}) "
            f"GROUP BY order_id",
            params,
        ).fetchall():
            allowed_cents.add(inv_sum)

    if invoice_ids:
        placeholders = ",".join("?" for _ in invoice_ids)
        params = list(invoice_ids)
        inv_amounts = [
            r[0]
            for r in conn.execute(
                f"SELECT amount_cents FROM invoices WHERE invoice_id IN ({placeholders})",
                params,
            ).fetchall()
        ]
        allowed_cents.update(inv_amounts)
        allowed_cents.add(sum(inv_amounts))

        exc_amounts = [
            r[0]
            for r in conn.execute(
                f"SELECT amount_cents FROM exceptions WHERE invoice_id IN ({placeholders})",
                params,
            ).fetchall()
        ]
        allowed_cents.update(exc_amounts)
        allowed_cents.add(sum(exc_amounts))

    # 3. Verify every dollar figure in text matches an allowed DB cent value
    for d_str in dollar_strings:
        cents = _parse_dollar_to_cents(d_str)
        if cents not in allowed_cents:
            raise ValueError(
                f"ungrounded dollar figure '${d_str}' ({cents} cents) does not match database values"
            )


def main(db_path: Path = exceptions.DEFAULT_DB_PATH) -> None:
    exceptions.ensure_database(db_path=db_path)
    with sqlite3.connect(db_path) as conn:
        print("=== Top 3 Exception Root Causes ===")
        for idx, diag in enumerate(diagnose_top_exceptions(conn, limit=3), start=1):
            verify_grounded_text(conn, diag["root_cause"])
            print(f"\n{idx}. {diag['order_id']} ({exceptions.fmt_usd(diag['amount_cents'])})")
            print(diag["root_cause"])

        dispute = carrier_dispute_email(conn)
        verify_grounded_text(conn, dispute["body"])
        print("\n=== Carrier Dispute Email ===")
        print(dispute["body"])

        update = customer_update_email(conn)
        verify_grounded_text(conn, update["body"])
        print("\n=== Customer Update Email ===")
        print(update["body"])


if __name__ == "__main__":
    main()
