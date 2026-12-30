# SwiftShip Seed Data Answer Key

- **Random seed:** `42`
- **Fixed as-of time:** `2026-12-31T00:00:00Z`
- **Expected total dollars at risk:** `$18,241.00` (`1824100` cents)

## Ingestion, Format & Boundary Faults

| fault_id | category | record_id | detail |
| --- | --- | --- | --- |
| F01 | duplicate_order | ORD-1001 | Exact duplicate row in orders.csv; skipped and counted. |
| F02 | conflicting_order | ORD-1002 | Second row with different order_value; first valid wins, second quarantined. |
| F03 | invalid_then_valid_order | ORD-1056 | First row has invalid date 12/25/2026 (quarantined); second valid row loads cleanly. |
| F04 | missing_carrier | ORD-1057 | Empty carrier_code in orders.csv and tracking.json; loads as UNKNOWN. |
| F05 | mixed_date_formats | ORD-1003,ORD-1004,ORD-1005 | DD/MM/YYYY, DD-Mon-YYYY, ISO 8601, +05:30 offset, and naive UTC timestamps. |
| F06 | mixed_currency_formats | ORD-1006,ORD-1007,ORD-1008,ORD-1009 | Grouped commas (1,234.50 USD), €2,000.00 EUR, £1,000.00 GBP, 50,000.00 INR. |
| F07 | unreadable_rows | ORD-9001..9004,INV-9001..9002,EVT-9001..9002 | Bad dates, non-numeric amounts, currency mismatch, truncated CSV row, empty order_id, unknown status -> quarantine. |
| F08 | duplicate_event | EVT-1001 | Exact duplicate webhook in tracking.json; skipped and counted. |
| F09 | conflicting_event | EVT-1002 | Same event_id with different status; first valid wins, second quarantined. |
| F10 | out_of_order_events | ORD-1010 | Delivered event appears before PickedUp in JSON array; latest status decided by event_time. |
| F17 | boundary_not_stalled | ORD-2007 | Last event exactly 48h00m00s before AS_OF; must NOT be flagged as stalled. |
| F20 | boundary_not_overcharged | ORD-2010 | Billed $51.00 vs $50.00 contracted (exact 102%); must NOT be flagged as overcharged. |
| F29 | customer_refunds | INV-7001,INV-7002 | Customer refund claims ($500.00 and $250.00); displayed separately, excluded from total at risk. |

## Expected Business-Rule Exceptions

| fault_id | exception_type | reason | order_id | invoice_id | event_id | amount_cents |
| --- | --- | --- | --- | --- | --- | --- |
| F11 | sla_breach | delivered_late | ORD-2001 |  |  | 350000 |
| F12 | sla_breach | delivered_late | ORD-2002 |  |  | 90000 |
| F13 | sla_breach | past_due_undelivered | ORD-2003 |  |  | 280000 |
| F14 | sla_breach | past_due_undelivered | ORD-2004 |  |  | 220000 |
| F14b | stalled_shipment | stalled_over_48h | ORD-2004 |  |  | 0 |
| F15 | stalled_shipment | stalled_over_48h | ORD-2005 |  |  | 160000 |
| F16 | stalled_shipment | stalled_over_48h | ORD-2006 |  |  | 60000 |
| F18 | billing_overcharge | rate_overcharge | ORD-2008 | INV-2008 |  | 120000 |
| F19 | billing_overcharge | rate_overcharge | ORD-2009 | INV-2009 |  | 99300 |
| F21 | billing_overcharge | cancelled_order | ORD-2011 | INV-2011 |  | 95000 |
| F22 | billing_overcharge | duplicate_invoice | ORD-2012 | INV-2012B |  | 9800 |
| F23 | billing_overcharge | duplicate_invoice | ORD-2013 | INV-2013B |  | 85000 |
| F24 | orphan_conflict | orphan_event | ORD-9991 |  | EVT-8001 | 0 |
| F25 | orphan_conflict | orphan_invoice | ORD-9992 | INV-8001 |  | 145000 |
| F26 | orphan_conflict | status_after_delivered | ORD-2014 |  | EVT-2014C | 0 |
| F27 | orphan_conflict | movement_on_cancelled | ORD-2015 |  | EVT-2015 | 0 |
| F28 | billing_overcharge | cancelled_order | ORD-2016 | INV-2016 |  | 110000 |
| F28b | orphan_conflict | movement_on_cancelled | ORD-2016 |  | EVT-2016 | 0 |
