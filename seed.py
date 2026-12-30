"""Deterministic seed data generator for SwiftShip Logistics (December 2026).

Generates messy ERP orders, carrier tracking webhooks, billing ledger records,
carrier rate card, fixed FX rates, and an answer key documenting every planted
fault and its expected dollar impact in exact US cents.

Usage:
    python seed.py
"""

from __future__ import annotations

import csv
import json
import random
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

RANDOM_SEED = 42
AS_OF = "2026-12-31T00:00:00Z"
DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"

CARRIERS = ("FAST", "APEX", "NOVA", "BOLT")

# Contracted shipping rate = base_usd + per_kg_usd * weight_kg
RATE_CARD: list[dict[str, str]] = [
    {"carrier_code": "FAST", "base_usd": "12.00", "per_kg_usd": "1.50"},
    {"carrier_code": "APEX", "base_usd": "15.00", "per_kg_usd": "1.80"},
    {"carrier_code": "NOVA", "base_usd": "10.00", "per_kg_usd": "1.25"},
    {"carrier_code": "BOLT", "base_usd": "18.00", "per_kg_usd": "2.00"},
]

FX_RATES: list[dict[str, str]] = [
    {"currency": "USD", "usd_rate": "1.00"},
    {"currency": "EUR", "usd_rate": "1.08"},
    {"currency": "GBP", "usd_rate": "1.27"},
    {"currency": "INR", "usd_rate": "0.012"},
]

CUSTOMERS = (
    "Northwind Retail",
    "Meridian Health",
    "Apex Industrial",
    "Cobalt Electronics",
    "Summit Apparel",
    "Redwood Supply",
    "Harbor Foods",
    "Vanguard Tools",
    "Keystone Pharma",
    "Atlas Hardware",
)

ORDERS_HEADER = [
    "order_id",
    "customer_name",
    "tier",
    "carrier_code",
    "order_value",
    "currency",
    "weight_kg",
    "promised_date",
    "status",
]

INVOICES_HEADER = [
    "invoice_id",
    "order_id",
    "carrier_code",
    "record_type",
    "amount",
    "currency",
    "invoice_date",
]


def contracted_usd(carrier_code: str, weight_kg: int) -> Decimal:
    """Return exact contracted carrier charge in USD."""
    rates = {r["carrier_code"]: r for r in RATE_CARD}
    entry = rates[carrier_code]
    total = Decimal(entry["base_usd"]) + Decimal(entry["per_kg_usd"]) * Decimal(weight_kg)
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _format_day(day: int) -> str:
    return f"2026-12-{day:02d}"


def build_datasets() -> tuple[
    list[list[str]],
    list[dict[str, object]],
    list[list[str]],
    list[dict[str, str]],
    list[dict[str, str]],
]:
    """Build deterministic raw rows for orders, tracking, invoices, and fault logs.

    Returns:
        order_rows: Raw CSV rows (excluding header); may include a malformed row.
        tracking_events: Raw JSON objects for tracking.json.
        invoice_rows: Raw CSV rows (excluding header).
        ingest_faults: Documentation rows for ingestion/data-quality faults.
        rule_faults: Expected exception rows for answer_key.md verification.
    """
    rng = random.Random(RANDOM_SEED)
    order_rows: list[list[str]] = []
    tracking_events: list[dict[str, object]] = []
    invoice_rows: list[list[str]] = []

    event_counter = 1001

    def next_event_id() -> str:
        nonlocal event_counter
        eid = f"EVT-{event_counter}"
        event_counter += 1
        return eid

    # ------------------------------------------------------------------
    # 1. Clean background: 45 delivered-on-time orders (ORD-1001..ORD-1045)
    # ------------------------------------------------------------------
    for i in range(1, 46):
        order_id = f"ORD-{1000 + i}"
        customer = CUSTOMERS[(i - 1) % len(CUSTOMERS)]
        tier = "Enterprise" if i % 3 == 0 else "Standard"
        carrier = CARRIERS[(i - 1) % len(CARRIERS)]
        weight_kg = rng.randint(5, 45)
        value_num = rng.randint(400, 4500)
        order_value = f"{value_num}.00"
        currency = "USD"
        promised_day = rng.randint(8, 28)
        promised_date = _format_day(promised_day)

        # Apply controlled valid format variations (F05, F06) on clean orders
        if order_id == "ORD-1003":
            promised_day = 15
            promised_date = "15/12/2026"  # DD/MM/YYYY
        elif order_id == "ORD-1004":
            promised_day = 18
            promised_date = "18-Dec-2026"  # DD-Mon-YYYY
        elif order_id == "ORD-1005":
            promised_day = 20
            promised_date = "2026-12-20"  # ISO 8601
        elif order_id == "ORD-1006":
            order_value = "1,234.50"
            currency = "USD"
        elif order_id == "ORD-1007":
            order_value = "€2,000.00"
            currency = "EUR"
        elif order_id == "ORD-1008":
            order_value = "£1,000.00"
            currency = "GBP"
        elif order_id == "ORD-1009":
            order_value = "50,000.00"
            currency = "INR"

        order_rows.append(
            [
                order_id,
                customer,
                tier,
                carrier,
                order_value,
                currency,
                str(weight_kg),
                promised_date,
                "Open",
            ]
        )

        # Four tracking events ending cleanly before end of promised_day
        pickup_day = promised_day - 4
        transit_day = promised_day - 3
        ofd_day = promised_day - 1
        deliv_day = promised_day - 1

        ev_pickup = {
            "event_id": next_event_id(),
            "order_id": order_id,
            "carrier_code": carrier,
            "status": "PickedUp",
            "event_time": f"{_format_day(pickup_day)}T09:00:00Z",
        }
        ev_transit = {
            "event_id": next_event_id(),
            "order_id": order_id,
            "carrier_code": carrier,
            "status": "InTransit",
            "event_time": f"{_format_day(transit_day)}T14:30:00Z",
        }
        ev_ofd = {
            "event_id": next_event_id(),
            "order_id": order_id,
            "carrier_code": carrier,
            "status": "OutForDelivery",
            "event_time": f"{_format_day(ofd_day)}T08:00:00Z",
        }
        ev_deliv = {
            "event_id": next_event_id(),
            "order_id": order_id,
            "carrier_code": carrier,
            "status": "Delivered",
            "event_time": f"{_format_day(deliv_day)}T16:45:00Z",
        }

        if order_id == "ORD-1005":
            # Mix timezone offset (+05:30) and naive UTC timestamp (F05)
            ev_transit["event_time"] = f"{_format_day(transit_day)}T20:00:00+05:30"
            ev_deliv["event_time"] = f"{_format_day(deliv_day)}T16:45:00"

        if order_id == "ORD-1010":
            # F10: Out-of-order arrival (Delivered arrives before PickedUp/InTransit)
            tracking_events.extend([ev_deliv, ev_ofd, ev_transit, ev_pickup])
        else:
            tracking_events.extend([ev_pickup, ev_transit, ev_ofd, ev_deliv])

        # Exact contracted invoice
        charge = contracted_usd(carrier, weight_kg)
        inv_date = _format_day(min(promised_day + 1, 30))
        if order_id == "ORD-1003":
            inv_date = "16/12/2026"
        elif order_id == "ORD-1004":
            inv_date = "19-Dec-2026"

        invoice_rows.append(
            [
                f"INV-{1000 + i}",
                order_id,
                carrier,
                "carrier_charge",
                f"{charge:.2f}",
                "USD",
                inv_date,
            ]
        )

    # ------------------------------------------------------------------
    # 2. Clean background: 10 in-transit-on-time orders (ORD-1046..ORD-1055)
    #    Promised 2026-12-31 (not past due at 2026-12-31T00:00:00Z)
    #    Last event on 2026-12-30 (< 48h before AS_OF, so not stalled)
    # ------------------------------------------------------------------
    for i in range(46, 56):
        order_id = f"ORD-{1000 + i}"
        customer = CUSTOMERS[(i - 1) % len(CUSTOMERS)]
        tier = "Enterprise" if i % 2 == 0 else "Standard"
        carrier = CARRIERS[(i - 1) % len(CARRIERS)]
        weight_kg = rng.randint(5, 30)
        value_num = rng.randint(500, 3500)

        order_rows.append(
            [
                order_id,
                customer,
                tier,
                carrier,
                f"{value_num}.00",
                "USD",
                str(weight_kg),
                "2026-12-31",
                "Open",
            ]
        )

        tracking_events.extend(
            [
                {
                    "event_id": next_event_id(),
                    "order_id": order_id,
                    "carrier_code": carrier,
                    "status": "PickedUp",
                    "event_time": "2026-12-28T10:00:00Z",
                },
                {
                    "event_id": next_event_id(),
                    "order_id": order_id,
                    "carrier_code": carrier,
                    "status": "InTransit",
                    "event_time": f"2026-12-30T{10 + (i % 10):02d}:00:00Z",
                },
            ]
        )

        charge = contracted_usd(carrier, weight_kg)
        invoice_rows.append(
            [
                f"INV-{1000 + i}",
                order_id,
                carrier,
                "carrier_charge",
                f"{charge:.2f}",
                "USD",
                "2026-12-29",
            ]
        )

    # ------------------------------------------------------------------
    # 3. Clean orders exercising ingestion edge cases (ORD-1056, ORD-1057)
    # ------------------------------------------------------------------
    # F03: Invalid first occurrence (bad date 12/25/2026), followed by valid row
    order_rows.append(
        [
            "ORD-1056",
            "Northwind Retail",
            "Standard",
            "FAST",
            "1500.00",
            "USD",
            "10",
            "12/25/2026",
            "Open",
        ]
    )
    order_rows.append(
        [
            "ORD-1056",
            "Northwind Retail",
            "Standard",
            "FAST",
            "1500.00",
            "USD",
            "10",
            "2026-12-20",
            "Open",
        ]
    )
    tracking_events.extend(
        [
            {
                "event_id": next_event_id(),
                "order_id": "ORD-1056",
                "carrier_code": "FAST",
                "status": "PickedUp",
                "event_time": "2026-12-17T09:00:00Z",
            },
            {
                "event_id": next_event_id(),
                "order_id": "ORD-1056",
                "carrier_code": "FAST",
                "status": "Delivered",
                "event_time": "2026-12-19T14:00:00Z",
            },
        ]
    )
    invoice_rows.append(
        [
            "INV-1056",
            "ORD-1056",
            "FAST",
            "carrier_charge",
            f"{contracted_usd('FAST', 10):.2f}",
            "USD",
            "2026-12-20",
        ]
    )

    # F04: Missing carrier code -> loads as UNKNOWN (delivered on time, no invoice)
    order_rows.append(
        [
            "ORD-1057",
            "Meridian Health",
            "Standard",
            "",
            "900.00",
            "USD",
            "6",
            "2026-12-22",
            "Open",
        ]
    )
    tracking_events.extend(
        [
            {
                "event_id": next_event_id(),
                "order_id": "ORD-1057",
                "carrier_code": "",
                "status": "PickedUp",
                "event_time": "2026-12-19T10:00:00Z",
            },
            {
                "event_id": next_event_id(),
                "order_id": "ORD-1057",
                "carrier_code": "",
                "status": "Delivered",
                "event_time": "2026-12-21T15:00:00Z",
            },
        ]
    )

    # ------------------------------------------------------------------
    # 4. Planted business-rule orders (ORD-2001..ORD-2016)
    # ------------------------------------------------------------------

    # F11: SLA breach - Enterprise delivered late ($35,000 * 10% = $3,500.00)
    order_rows.append(
        ["ORD-2001", "Keystone Pharma", "Enterprise", "FAST", "35000.00", "USD", "20", "2026-12-10", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2001A", "order_id": "ORD-2001", "carrier_code": "FAST", "status": "PickedUp", "event_time": "2026-12-07T08:00:00Z"},
            {"event_id": "EVT-2001B", "order_id": "ORD-2001", "carrier_code": "FAST", "status": "Delayed", "event_time": "2026-12-10T18:00:00Z"},
            {"event_id": "EVT-2001C", "order_id": "ORD-2001", "carrier_code": "FAST", "status": "Delivered", "event_time": "2026-12-12T09:15:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2001", "ORD-2001", "FAST", "carrier_charge", f"{contracted_usd('FAST', 20):.2f}", "USD", "2026-12-13"]
    )

    # F12: SLA breach - Standard delivered 1s after deadline ($18,000 * 5% = $900.00)
    order_rows.append(
        ["ORD-2002", "Harbor Foods", "Standard", "APEX", "18000.00", "USD", "10", "2026-12-14", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2002A", "order_id": "ORD-2002", "carrier_code": "APEX", "status": "PickedUp", "event_time": "2026-12-11T09:00:00Z"},
            {"event_id": "EVT-2002B", "order_id": "ORD-2002", "carrier_code": "APEX", "status": "Delivered", "event_time": "2026-12-15T00:00:01Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2002", "ORD-2002", "APEX", "carrier_charge", f"{contracted_usd('APEX', 10):.2f}", "USD", "2026-12-16"]
    )

    # F13: SLA breach - Past due and still undelivered, recent event so not stalled ($28,000 * 10% = $2,800.00)
    order_rows.append(
        ["ORD-2003", "Cobalt Electronics", "Enterprise", "BOLT", "28000.00", "USD", "15", "2026-12-26", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2003A", "order_id": "ORD-2003", "carrier_code": "BOLT", "status": "PickedUp", "event_time": "2026-12-23T10:00:00Z"},
            {"event_id": "EVT-2003B", "order_id": "ORD-2003", "carrier_code": "BOLT", "status": "Delayed", "event_time": "2026-12-30T10:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2003", "ORD-2003", "BOLT", "carrier_charge", f"{contracted_usd('BOLT', 15):.2f}", "USD", "2026-12-27"]
    )

    # F14: Both SLA breach AND stalled -> counted once under SLA breach ($22,000 * 10% = $2,200.00)
    order_rows.append(
        ["ORD-2004", "Apex Industrial", "Enterprise", "APEX", "22000.00", "USD", "12", "2026-12-22", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2004A", "order_id": "ORD-2004", "carrier_code": "APEX", "status": "PickedUp", "event_time": "2026-12-19T08:00:00Z"},
            {"event_id": "EVT-2004B", "order_id": "ORD-2004", "carrier_code": "APEX", "status": "InTransit", "event_time": "2026-12-25T08:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2004", "ORD-2004", "APEX", "carrier_charge", f"{contracted_usd('APEX', 12):.2f}", "USD", "2026-12-23"]
    )

    # F15: Stalled only - Enterprise ($16,000 * 10% = $1,600.00)
    order_rows.append(
        ["ORD-2005", "Redwood Supply", "Enterprise", "NOVA", "16000.00", "USD", "8", "2026-12-31", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2005A", "order_id": "ORD-2005", "carrier_code": "NOVA", "status": "PickedUp", "event_time": "2026-12-26T09:00:00Z"},
            {"event_id": "EVT-2005B", "order_id": "ORD-2005", "carrier_code": "NOVA", "status": "InTransit", "event_time": "2026-12-27T12:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2005", "ORD-2005", "NOVA", "carrier_charge", f"{contracted_usd('NOVA', 8):.2f}", "USD", "2026-12-27"]
    )

    # F16: Stalled only - Standard ($12,000 * 5% = $600.00)
    order_rows.append(
        ["ORD-2006", "Summit Apparel", "Standard", "FAST", "12000.00", "USD", "10", "2026-12-31", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2006A", "order_id": "ORD-2006", "carrier_code": "FAST", "status": "PickedUp", "event_time": "2026-12-28T10:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2006", "ORD-2006", "FAST", "carrier_charge", f"{contracted_usd('FAST', 10):.2f}", "USD", "2026-12-28"]
    )

    # F17: Boundary (NOT stalled) - last event exactly 48h00m00s before AS_OF
    order_rows.append(
        ["ORD-2007", "Vanguard Tools", "Standard", "NOVA", "5000.00", "USD", "10", "2026-12-31", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2007A", "order_id": "ORD-2007", "carrier_code": "NOVA", "status": "PickedUp", "event_time": "2026-12-27T08:00:00Z"},
            {"event_id": "EVT-2007B", "order_id": "ORD-2007", "carrier_code": "NOVA", "status": "InTransit", "event_time": "2026-12-29T00:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2007", "ORD-2007", "NOVA", "carrier_charge", f"{contracted_usd('NOVA', 10):.2f}", "USD", "2026-12-28"]
    )

    # F18: Rate overcharge (>102%) in USD: contracted $218.00, billed $1,418.00 -> excess $1,200.00
    order_rows.append(
        ["ORD-2008", "Atlas Hardware", "Enterprise", "BOLT", "9000.00", "USD", "100", "2026-12-18", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2008A", "order_id": "ORD-2008", "carrier_code": "BOLT", "status": "PickedUp", "event_time": "2026-12-15T09:00:00Z"},
            {"event_id": "EVT-2008B", "order_id": "ORD-2008", "carrier_code": "BOLT", "status": "Delivered", "event_time": "2026-12-17T15:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2008", "ORD-2008", "BOLT", "carrier_charge", "1418.00", "USD", "2026-12-18"]
    )

    # F19: Rate overcharge (>102%) in EUR: contracted $87.00, billed €1,000.00 ($1,080.00) -> excess $993.00
    order_rows.append(
        ["ORD-2009", "Northwind Retail", "Standard", "FAST", "4500.00", "USD", "50", "2026-12-19", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2009A", "order_id": "ORD-2009", "carrier_code": "FAST", "status": "PickedUp", "event_time": "2026-12-16T09:00:00Z"},
            {"event_id": "EVT-2009B", "order_id": "ORD-2009", "carrier_code": "FAST", "status": "Delivered", "event_time": "2026-12-18T14:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2009", "ORD-2009", "FAST", "carrier_charge", "€1,000.00", "EUR", "2026-12-19"]
    )

    # F20: Boundary (NOT overcharged) - billed at exact 102% ($51.00 vs contracted $50.00)
    order_rows.append(
        ["ORD-2010", "Meridian Health", "Standard", "NOVA", "3000.00", "USD", "32", "2026-12-21", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2010A", "order_id": "ORD-2010", "carrier_code": "NOVA", "status": "PickedUp", "event_time": "2026-12-18T09:00:00Z"},
            {"event_id": "EVT-2010B", "order_id": "ORD-2010", "carrier_code": "NOVA", "status": "Delivered", "event_time": "2026-12-20T11:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2010", "ORD-2010", "NOVA", "carrier_charge", "51.00", "USD", "2026-12-21"]
    )

    # F21: Bill on cancelled order -> full amount $950.00
    order_rows.append(
        ["ORD-2011", "Keystone Pharma", "Enterprise", "APEX", "11000.00", "USD", "20", "2026-12-12", "Cancelled"]
    )
    invoice_rows.append(
        ["INV-2011", "ORD-2011", "APEX", "carrier_charge", "950.00", "USD", "2026-12-14"]
    )

    # F22: Duplicate invoice for same shipment -> full second invoice $98.00
    order_rows.append(
        ["ORD-2012", "Cobalt Electronics", "Enterprise", "BOLT", "8000.00", "USD", "40", "2026-12-16", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2012A", "order_id": "ORD-2012", "carrier_code": "BOLT", "status": "PickedUp", "event_time": "2026-12-13T08:00:00Z"},
            {"event_id": "EVT-2012B", "order_id": "ORD-2012", "carrier_code": "BOLT", "status": "Delivered", "event_time": "2026-12-15T17:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2012A", "ORD-2012", "BOLT", "carrier_charge", "98.00", "USD", "2026-12-16"]
    )
    invoice_rows.append(
        ["INV-2012B", "ORD-2012", "BOLT", "carrier_charge", "98.00", "USD", "2026-12-18"]
    )

    # F23: Invoice both duplicate AND over rate -> counted once for full $850.00
    order_rows.append(
        ["ORD-2013", "Apex Industrial", "Enterprise", "FAST", "7500.00", "USD", "30", "2026-12-17", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2013A", "order_id": "ORD-2013", "carrier_code": "FAST", "status": "PickedUp", "event_time": "2026-12-14T08:00:00Z"},
            {"event_id": "EVT-2013B", "order_id": "ORD-2013", "carrier_code": "FAST", "status": "Delivered", "event_time": "2026-12-16T12:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2013A", "ORD-2013", "FAST", "carrier_charge", "57.00", "USD", "2026-12-17"]
    )
    invoice_rows.append(
        ["INV-2013B", "ORD-2013", "FAST", "carrier_charge", "850.00", "USD", "2026-12-19"]
    )

    # F26: Contradictory status - non-Delivered after Delivered ($0 conflict, stays Delivered)
    order_rows.append(
        ["ORD-2014", "Redwood Supply", "Enterprise", "NOVA", "10000.00", "USD", "10", "2026-12-20", "Open"]
    )
    tracking_events.extend(
        [
            {"event_id": "EVT-2014A", "order_id": "ORD-2014", "carrier_code": "NOVA", "status": "PickedUp", "event_time": "2026-12-17T08:00:00Z"},
            {"event_id": "EVT-2014B", "order_id": "ORD-2014", "carrier_code": "NOVA", "status": "Delivered", "event_time": "2026-12-19T14:00:00Z"},
            {"event_id": "EVT-2014C", "order_id": "ORD-2014", "carrier_code": "NOVA", "status": "InTransit", "event_time": "2026-12-20T09:00:00Z"},
        ]
    )
    invoice_rows.append(
        ["INV-2014", "ORD-2014", "NOVA", "carrier_charge", f"{contracted_usd('NOVA', 10):.2f}", "USD", "2026-12-20"]
    )

    # F27: Movement on cancelled order (unbilled) -> $0 conflict
    order_rows.append(
        ["ORD-2015", "Harbor Foods", "Standard", "FAST", "4000.00", "USD", "12", "2026-12-16", "Cancelled"]
    )
    tracking_events.append(
        {"event_id": "EVT-2015", "order_id": "ORD-2015", "carrier_code": "FAST", "status": "PickedUp", "event_time": "2026-12-15T10:00:00Z"}
    )

    # F28: Movement on cancelled order (also billed) -> bill $1,100.00 counted once, conflict $0
    order_rows.append(
        ["ORD-2016", "Summit Apparel", "Enterprise", "BOLT", "14000.00", "USD", "25", "2026-12-18", "Cancelled"]
    )
    tracking_events.append(
        {"event_id": "EVT-2016", "order_id": "ORD-2016", "carrier_code": "BOLT", "status": "InTransit", "event_time": "2026-12-16T11:00:00Z"}
    )
    invoice_rows.append(
        ["INV-2016", "ORD-2016", "BOLT", "carrier_charge", "1100.00", "USD", "2026-12-17"]
    )

    # ------------------------------------------------------------------
    # 5. Orphans, customer refunds, duplicates, conflicts & unreadable rows
    # ------------------------------------------------------------------

    # F24: Orphan tracking record ($0)
    tracking_events.append(
        {"event_id": "EVT-8001", "order_id": "ORD-9991", "carrier_code": "APEX", "status": "InTransit", "event_time": "2026-12-20T12:00:00Z"}
    )

    # F25: Orphan billing record ($1,450.00)
    invoice_rows.append(
        ["INV-8001", "ORD-9992", "BOLT", "carrier_charge", "1450.00", "USD", "2026-12-21"]
    )

    # F29: Customer refund claims (shown separately, excluded from total at risk)
    invoice_rows.append(
        ["INV-7001", "ORD-2001", "FAST", "customer_refund", "500.00", "USD", "2026-12-15"]
    )
    invoice_rows.append(
        ["INV-7002", "ORD-2002", "APEX", "customer_refund", "250.00", "USD", "2026-12-18"]
    )

    # F01: Exact duplicate order row (copy of ORD-1001)
    order_rows.append(list(order_rows[0]))

    # F02: Conflicting order row (same order_id ORD-1002, different order_value)
    conflicting_order = list(order_rows[1])
    conflicting_order[4] = "99999.00"
    order_rows.append(conflicting_order)

    # F08: Exact duplicate event ID (copy of first event EVT-1001)
    tracking_events.append(dict(tracking_events[0]))

    # F09: Conflicting event ID (same event_id EVT-1002, different status)
    conflicting_event = dict(tracking_events[1])
    conflicting_event["status"] = "Delayed"
    tracking_events.append(conflicting_event)

    # F07: Unreadable / invalid rows -> quarantine
    order_rows.append(
        ["ORD-9001", "Bad Date Co", "Standard", "FAST", "500.00", "USD", "5", "yesterday", "Open"]
    )
    order_rows.append(
        ["ORD-9002", "Bad Money Co", "Standard", "APEX", "N/A", "USD", "5", "2026-12-15", "Open"]
    )
    order_rows.append(
        ["ORD-9003", "Currency Mismatch Co", "Standard", "NOVA", "€500.00", "USD", "5", "2026-12-15", "Open"]
    )
    # Malformed CSV row with missing columns
    order_rows.append(["ORD-9004", "Truncated Row", "Standard"])

    invoice_rows.append(
        ["INV-9001", "ORD-1001", "FAST", "carrier_charge", "TBD", "USD", "2026-12-15"]
    )
    invoice_rows.append(
        ["INV-9002", "ORD-1001", "FAST", "carrier_charge", "50.00", "USD", "12/25/2026"]
    )

    tracking_events.append(
        {"event_id": "EVT-9001", "order_id": "", "carrier_code": "FAST", "status": "InTransit", "event_time": "2026-12-20T10:00:00Z"}
    )
    tracking_events.append(
        {"event_id": "EVT-9002", "order_id": "ORD-1001", "carrier_code": "FAST", "status": "LostInSpace", "event_time": "2026-12-20T11:00:00Z"}
    )

    # ------------------------------------------------------------------
    # 6. Fault catalog for data/answer_key.md
    # ------------------------------------------------------------------
    ingest_faults = [
        {"fault_id": "F01", "category": "duplicate_order", "record_id": "ORD-1001", "detail": "Exact duplicate row in orders.csv; skipped and counted."},
        {"fault_id": "F02", "category": "conflicting_order", "record_id": "ORD-1002", "detail": "Second row with different order_value; first valid wins, second quarantined."},
        {"fault_id": "F03", "category": "invalid_then_valid_order", "record_id": "ORD-1056", "detail": "First row has invalid date 12/25/2026 (quarantined); second valid row loads cleanly."},
        {"fault_id": "F04", "category": "missing_carrier", "record_id": "ORD-1057", "detail": "Empty carrier_code in orders.csv and tracking.json; loads as UNKNOWN."},
        {"fault_id": "F05", "category": "mixed_date_formats", "record_id": "ORD-1003,ORD-1004,ORD-1005", "detail": "DD/MM/YYYY, DD-Mon-YYYY, ISO 8601, +05:30 offset, and naive UTC timestamps."},
        {"fault_id": "F06", "category": "mixed_currency_formats", "record_id": "ORD-1006,ORD-1007,ORD-1008,ORD-1009", "detail": "Grouped commas (1,234.50 USD), €2,000.00 EUR, £1,000.00 GBP, 50,000.00 INR."},
        {"fault_id": "F07", "category": "unreadable_rows", "record_id": "ORD-9001..9004,INV-9001..9002,EVT-9001..9002", "detail": "Bad dates, non-numeric amounts, currency mismatch, truncated CSV row, empty order_id, unknown status -> quarantine."},
        {"fault_id": "F08", "category": "duplicate_event", "record_id": "EVT-1001", "detail": "Exact duplicate webhook in tracking.json; skipped and counted."},
        {"fault_id": "F09", "category": "conflicting_event", "record_id": "EVT-1002", "detail": "Same event_id with different status; first valid wins, second quarantined."},
        {"fault_id": "F10", "category": "out_of_order_events", "record_id": "ORD-1010", "detail": "Delivered event appears before PickedUp in JSON array; latest status decided by event_time."},
        {"fault_id": "F17", "category": "boundary_not_stalled", "record_id": "ORD-2007", "detail": "Last event exactly 48h00m00s before AS_OF; must NOT be flagged as stalled."},
        {"fault_id": "F20", "category": "boundary_not_overcharged", "record_id": "ORD-2010", "detail": "Billed $51.00 vs $50.00 contracted (exact 102%); must NOT be flagged as overcharged."},
        {"fault_id": "F29", "category": "customer_refunds", "record_id": "INV-7001,INV-7002", "detail": "Customer refund claims ($500.00 and $250.00); displayed separately, excluded from total at risk."},
    ]

    rule_faults = [
        {"fault_id": "F11", "exception_type": "sla_breach", "reason": "delivered_late", "order_id": "ORD-2001", "invoice_id": "", "event_id": "", "amount_cents": "350000"},
        {"fault_id": "F12", "exception_type": "sla_breach", "reason": "delivered_late", "order_id": "ORD-2002", "invoice_id": "", "event_id": "", "amount_cents": "90000"},
        {"fault_id": "F13", "exception_type": "sla_breach", "reason": "past_due_undelivered", "order_id": "ORD-2003", "invoice_id": "", "event_id": "", "amount_cents": "280000"},
        {"fault_id": "F14", "exception_type": "sla_breach", "reason": "past_due_undelivered", "order_id": "ORD-2004", "invoice_id": "", "event_id": "", "amount_cents": "220000"},
        {"fault_id": "F14b", "exception_type": "stalled_shipment", "reason": "stalled_over_48h", "order_id": "ORD-2004", "invoice_id": "", "event_id": "", "amount_cents": "0"},
        {"fault_id": "F15", "exception_type": "stalled_shipment", "reason": "stalled_over_48h", "order_id": "ORD-2005", "invoice_id": "", "event_id": "", "amount_cents": "160000"},
        {"fault_id": "F16", "exception_type": "stalled_shipment", "reason": "stalled_over_48h", "order_id": "ORD-2006", "invoice_id": "", "event_id": "", "amount_cents": "60000"},
        {"fault_id": "F18", "exception_type": "billing_overcharge", "reason": "rate_overcharge", "order_id": "ORD-2008", "invoice_id": "INV-2008", "event_id": "", "amount_cents": "120000"},
        {"fault_id": "F19", "exception_type": "billing_overcharge", "reason": "rate_overcharge", "order_id": "ORD-2009", "invoice_id": "INV-2009", "event_id": "", "amount_cents": "99300"},
        {"fault_id": "F21", "exception_type": "billing_overcharge", "reason": "cancelled_order", "order_id": "ORD-2011", "invoice_id": "INV-2011", "event_id": "", "amount_cents": "95000"},
        {"fault_id": "F22", "exception_type": "billing_overcharge", "reason": "duplicate_invoice", "order_id": "ORD-2012", "invoice_id": "INV-2012B", "event_id": "", "amount_cents": "9800"},
        {"fault_id": "F23", "exception_type": "billing_overcharge", "reason": "duplicate_invoice", "order_id": "ORD-2013", "invoice_id": "INV-2013B", "event_id": "", "amount_cents": "85000"},
        {"fault_id": "F24", "exception_type": "orphan_conflict", "reason": "orphan_event", "order_id": "ORD-9991", "invoice_id": "", "event_id": "EVT-8001", "amount_cents": "0"},
        {"fault_id": "F25", "exception_type": "orphan_conflict", "reason": "orphan_invoice", "order_id": "ORD-9992", "invoice_id": "INV-8001", "event_id": "", "amount_cents": "145000"},
        {"fault_id": "F26", "exception_type": "orphan_conflict", "reason": "status_after_delivered", "order_id": "ORD-2014", "invoice_id": "", "event_id": "EVT-2014C", "amount_cents": "0"},
        {"fault_id": "F27", "exception_type": "orphan_conflict", "reason": "movement_on_cancelled", "order_id": "ORD-2015", "invoice_id": "", "event_id": "EVT-2015", "amount_cents": "0"},
        {"fault_id": "F28", "exception_type": "billing_overcharge", "reason": "cancelled_order", "order_id": "ORD-2016", "invoice_id": "INV-2016", "event_id": "", "amount_cents": "110000"},
        {"fault_id": "F28b", "exception_type": "orphan_conflict", "reason": "movement_on_cancelled", "order_id": "ORD-2016", "invoice_id": "", "event_id": "EVT-2016", "amount_cents": "0"},
    ]

    return order_rows, tracking_events, invoice_rows, ingest_faults, rule_faults


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def _write_dict_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _render_answer_key(
    ingest_faults: list[dict[str, str]],
    rule_faults: list[dict[str, str]],
) -> str:
    total_cents = sum(int(r["amount_cents"]) for r in rule_faults)
    lines = [
        "# SwiftShip Seed Data Answer Key",
        "",
        f"- **Random seed:** `{RANDOM_SEED}`",
        f"- **Fixed as-of time:** `{AS_OF}`",
        f"- **Expected total dollars at risk:** `${total_cents / 100:,.2f}` (`{total_cents}` cents)",
        "",
        "## Ingestion, Format & Boundary Faults",
        "",
        "| fault_id | category | record_id | detail |",
        "| --- | --- | --- | --- |",
    ]
    for item in ingest_faults:
        lines.append(
            f"| {item['fault_id']} | {item['category']} | {item['record_id']} | {item['detail']} |"
        )

    lines.extend(
        [
            "",
            "## Expected Business-Rule Exceptions",
            "",
            "| fault_id | exception_type | reason | order_id | invoice_id | event_id | amount_cents |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in rule_faults:
        lines.append(
            f"| {row['fault_id']} | {row['exception_type']} | {row['reason']} "
            f"| {row['order_id']} | {row['invoice_id']} | {row['event_id']} | {row['amount_cents']} |"
        )
    lines.append("")
    return "\n".join(lines)


def generate_all(output_dir: Path = DEFAULT_DATA_DIR) -> dict[str, int]:
    """Write all seed datasets and answer_key.md into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    order_rows, tracking_events, invoice_rows, ingest_faults, rule_faults = build_datasets()

    _write_csv(output_dir / "orders.csv", ORDERS_HEADER, order_rows)
    with (output_dir / "tracking.json").open("w", encoding="utf-8") as f:
        json.dump(tracking_events, f, indent=2)
        f.write("\n")
    _write_csv(output_dir / "invoices.csv", INVOICES_HEADER, invoice_rows)
    _write_dict_csv(
        output_dir / "rate_card.csv",
        ["carrier_code", "base_usd", "per_kg_usd"],
        RATE_CARD,
    )
    _write_dict_csv(
        output_dir / "fx_rates.csv",
        ["currency", "usd_rate"],
        FX_RATES,
    )
    (output_dir / "answer_key.md").write_text(
        _render_answer_key(ingest_faults, rule_faults),
        encoding="utf-8",
    )

    return {
        "orders": len(order_rows),
        "tracking_events": len(tracking_events),
        "invoices": len(invoice_rows),
        "rate_card": len(RATE_CARD),
        "fx_rates": len(FX_RATES),
        "expected_exceptions": len(rule_faults),
    }


def main() -> None:
    counts = generate_all()
    print("Seed data generated:")
    for key, value in counts.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
