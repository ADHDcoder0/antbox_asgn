-- SwiftShip Logistics reconciliation rules (SQLite views).
-- Every view can be queried directly in sqlite3 for live debugging.
-- Business rules read the fixed as-of timestamp from rule_params ('as_of'),
-- never the system clock.

CREATE TABLE IF NOT EXISTS rule_params (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

DROP VIEW IF EXISTS v_conflict_cancelled_movement;
DROP VIEW IF EXISTS v_conflict_after_delivered;
DROP VIEW IF EXISTS v_orphan_invoice;
DROP VIEW IF EXISTS v_orphan_event;
DROP VIEW IF EXISTS v_overcharge_rate;
DROP VIEW IF EXISTS v_overcharge_duplicate;
DROP VIEW IF EXISTS v_overcharge_cancelled;
DROP VIEW IF EXISTS v_stalled;
DROP VIEW IF EXISTS v_sla_breach;
DROP VIEW IF EXISTS v_order_facts;

-- Per-order tracking facts.
-- Effective delivery uses the earliest Delivered event (Decision #2: Delivered
-- stays effective even if a contradictory non-Delivered status arrives later).
-- Latest status is decided strictly by event_time, never arrival_seq.
CREATE VIEW v_order_facts AS
SELECT
    o.order_id,
    o.customer_name,
    o.tier,
    o.carrier_code,
    o.value_cents,
    o.weight_kg,
    o.promised_date,
    o.status,
    date(o.promised_date, '+1 day') || 'T00:00:00Z' AS deadline_utc,
    (
        SELECT MIN(e.event_time)
        FROM events e
        WHERE e.order_id = o.order_id AND e.status = 'Delivered'
    ) AS delivered_at,
    (
        SELECT MAX(e.event_time)
        FROM events e
        WHERE e.order_id = o.order_id
    ) AS last_event_at,
    (
        SELECT e.status
        FROM events e
        WHERE e.order_id = o.order_id
        ORDER BY e.event_time DESC, e.arrival_seq DESC, e.event_id DESC
        LIMIT 1
    ) AS latest_status,
    CASE o.tier
        WHEN 'Enterprise' THEN 10
        ELSE 5
    END AS penalty_pct
FROM orders o;

-- 1. SLA breach: delivered at/after end of promised_date, or undelivered past deadline.
-- Cancelled orders are excluded. Penalty: Enterprise 10%, Standard 5% (round half up).
CREATE VIEW v_sla_breach AS
SELECT
    f.order_id,
    f.tier,
    f.carrier_code,
    CASE
        WHEN f.delivered_at IS NOT NULL THEN 'delivered_late'
        ELSE 'past_due_undelivered'
    END AS reason,
    (f.value_cents * f.penalty_pct + 50) / 100 AS amount_cents,
    f.promised_date,
    f.delivered_at,
    f.last_event_at
FROM v_order_facts f
WHERE f.status <> 'Cancelled'
  AND (
      (f.delivered_at IS NOT NULL AND f.delivered_at >= f.deadline_utc)
      OR (
          f.delivered_at IS NULL
          AND f.deadline_utc <= (SELECT value FROM rule_params WHERE key = 'as_of')
      )
  );

-- 2. Stalled shipment: not cancelled, not delivered, has at least one event,
-- and more than 48 hours (172,800 seconds) have elapsed since last_event_at.
CREATE VIEW v_stalled AS
SELECT
    f.order_id,
    f.tier,
    f.carrier_code,
    'stalled_over_48h' AS reason,
    (f.value_cents * f.penalty_pct + 50) / 100 AS amount_cents,
    f.last_event_at
FROM v_order_facts f
WHERE f.status <> 'Cancelled'
  AND f.delivered_at IS NULL
  AND f.last_event_at IS NOT NULL
  AND (
      CAST(strftime('%s', (SELECT value FROM rule_params WHERE key = 'as_of')) AS INTEGER)
      - CAST(strftime('%s', f.last_event_at) AS INTEGER)
  ) > 172800;

-- 3a. Billing overcharge: any carrier charge for a cancelled order (full amount).
CREATE VIEW v_overcharge_cancelled AS
SELECT
    i.invoice_id,
    i.order_id,
    CASE
        WHEN o.carrier_code = 'UNKNOWN' THEN i.carrier_code
        ELSE o.carrier_code
    END AS carrier_code,
    o.tier,
    'cancelled_order' AS reason,
    i.amount_cents
FROM invoices i
JOIN orders o ON o.order_id = i.order_id
WHERE i.record_type = 'carrier_charge'
  AND o.status = 'Cancelled';

-- 3b. Billing overcharge: second (or later) carrier_charge invoice for the same order.
-- Ordered by invoice_date ASC, invoice_id ASC so the earliest bill is the original.
CREATE VIEW v_overcharge_duplicate AS
WITH ranked AS (
    SELECT
        i.invoice_id,
        i.order_id,
        CASE
            WHEN o.carrier_code = 'UNKNOWN' THEN i.carrier_code
            ELSE o.carrier_code
        END AS carrier_code,
        o.tier,
        i.amount_cents,
        ROW_NUMBER() OVER (
            PARTITION BY i.order_id
            ORDER BY i.invoice_date ASC, i.invoice_id ASC
        ) AS rn
    FROM invoices i
    JOIN orders o ON o.order_id = i.order_id
    WHERE i.record_type = 'carrier_charge'
)
SELECT
    invoice_id,
    order_id,
    carrier_code,
    tier,
    'duplicate_invoice' AS reason,
    amount_cents
FROM ranked
WHERE rn > 1;

-- 3c. Billing overcharge: carrier charge strictly above 102% of contracted rate.
-- Integer arithmetic avoids float drift; exact 102% is not flagged.
-- Falls back to the invoice carrier when the ERP order carrier is UNKNOWN.
CREATE VIEW v_overcharge_rate AS
SELECT
    i.invoice_id,
    i.order_id,
    CASE
        WHEN o.carrier_code = 'UNKNOWN' THEN i.carrier_code
        ELSE o.carrier_code
    END AS carrier_code,
    o.tier,
    'rate_overcharge' AS reason,
    i.amount_cents - (rc.base_cents + rc.per_kg_cents * o.weight_kg) AS amount_cents,
    i.amount_cents AS invoiced_cents,
    (rc.base_cents + rc.per_kg_cents * o.weight_kg) AS contracted_cents
FROM invoices i
JOIN orders o ON o.order_id = i.order_id
JOIN rate_card rc
  ON rc.carrier_code = (
      CASE
          WHEN o.carrier_code = 'UNKNOWN' THEN i.carrier_code
          ELSE o.carrier_code
      END
  )
WHERE i.record_type = 'carrier_charge'
  AND i.amount_cents * 100 > (rc.base_cents + rc.per_kg_cents * o.weight_kg) * 102;

-- 4a. Orphan tracking event (no matching ERP order): $0 at risk.
CREATE VIEW v_orphan_event AS
SELECT
    e.event_id,
    e.order_id,
    e.carrier_code,
    NULL AS tier,
    'orphan_event' AS reason,
    0 AS amount_cents
FROM events e
LEFT JOIN orders o ON o.order_id = e.order_id
WHERE o.order_id IS NULL;

-- 4b. Orphan carrier invoice (no matching ERP order): full bill amount at risk.
CREATE VIEW v_orphan_invoice AS
SELECT
    i.invoice_id,
    i.order_id,
    i.carrier_code,
    NULL AS tier,
    'orphan_invoice' AS reason,
    i.amount_cents
FROM invoices i
LEFT JOIN orders o ON o.order_id = i.order_id
WHERE o.order_id IS NULL
  AND i.record_type = 'carrier_charge';

-- 4c. Contradictory status: non-Delivered event timed strictly after Delivered ($0).
CREATE VIEW v_conflict_after_delivered AS
SELECT
    e.event_id,
    f.order_id,
    f.carrier_code,
    f.tier,
    'status_after_delivered' AS reason,
    0 AS amount_cents
FROM events e
JOIN v_order_facts f ON f.order_id = e.order_id
WHERE f.delivered_at IS NOT NULL
  AND e.status <> 'Delivered'
  AND e.event_time > f.delivered_at;

-- 4d. Contradictory status: tracking movement on a cancelled order ($0; any bill
-- is counted separately under billing_overcharge / cancelled_order).
CREATE VIEW v_conflict_cancelled_movement AS
SELECT
    e.event_id,
    o.order_id,
    o.carrier_code,
    o.tier,
    'movement_on_cancelled' AS reason,
    0 AS amount_cents,
    EXISTS (
        SELECT 1
        FROM invoices i
        WHERE i.order_id = o.order_id AND i.record_type = 'carrier_charge'
    ) AS has_bill
FROM events e
JOIN orders o ON o.order_id = e.order_id
WHERE o.status = 'Cancelled';
