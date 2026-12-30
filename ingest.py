"""Idempotent ingestion pipeline for SwiftShip Logistics.

Reads raw datasets from data/ (orders.csv, tracking.json, invoices.csv,
rate_card.csv, fx_rates.csv), validates and normalises every record with
Pydantic, converts money to integer US cents with Decimal, stores UTC dates
and timestamps, quarantines unreadable or conflicting rows with exact reasons,
and loads clean records into SQLite.

Usage:
    python ingest.py
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Literal

from dateutil.parser import isoparse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"
DEFAULT_DB_PATH = Path(__file__).resolve().parent / "swiftship.db"

ORDERS_COLUMNS = (
    "order_id",
    "customer_name",
    "tier",
    "carrier_code",
    "order_value",
    "currency",
    "weight_kg",
    "promised_date",
    "status",
)

INVOICES_COLUMNS = (
    "invoice_id",
    "order_id",
    "carrier_code",
    "record_type",
    "amount",
    "currency",
    "invoice_date",
)

CURRENCY_SYMBOLS: dict[str, str] = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
}

# Strict date/datetime patterns (never guess ambiguous formats like MM/DD/YYYY)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$"
)
_DMY_SLASH_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_DMY_MON_RE = re.compile(r"^\d{2}-[A-Za-z]{3}-\d{4}$")

# Strict numeric money patterns (plain or properly grouped thousands)
_MONEY_PLAIN_RE = re.compile(r"^\d+(?:\.\d{1,4})?$")
_MONEY_GROUPED_RE = re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d{1,4})?$")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    tier TEXT NOT NULL,
    carrier_code TEXT NOT NULL,
    value_cents INTEGER NOT NULL,
    weight_kg INTEGER NOT NULL,
    promised_date TEXT NOT NULL,
    status TEXT NOT NULL,
    row_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    carrier_code TEXT NOT NULL,
    status TEXT NOT NULL,
    event_time TEXT NOT NULL,
    arrival_seq INTEGER NOT NULL,
    row_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoices (
    invoice_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    carrier_code TEXT NOT NULL,
    record_type TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    invoice_date TEXT NOT NULL,
    row_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_card (
    carrier_code TEXT PRIMARY KEY,
    base_cents INTEGER NOT NULL,
    per_kg_cents INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantine (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    reason TEXT NOT NULL,
    raw_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS exceptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    reason TEXT NOT NULL,
    order_id TEXT,
    invoice_id TEXT,
    event_id TEXT,
    carrier_code TEXT NOT NULL,
    tier TEXT,
    amount_cents INTEGER NOT NULL,
    note TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exception_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
"""


class OrderRecord(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    order_id: str = Field(min_length=1)
    customer_name: str = Field(min_length=1)
    tier: Literal["Enterprise", "Standard"]
    carrier_code: str = Field(min_length=1)
    value_cents: int = Field(ge=0)
    weight_kg: int = Field(gt=0)
    promised_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: Literal["Open", "Cancelled"]


class EventRecord(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    carrier_code: str = Field(min_length=1)
    status: Literal["PickedUp", "InTransit", "Delayed", "OutForDelivery", "Delivered"]
    event_time: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class InvoiceRecord(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    invoice_id: str = Field(min_length=1)
    order_id: str = Field(min_length=1)
    carrier_code: str = Field(min_length=1)
    record_type: Literal["carrier_charge", "customer_refund"]
    amount_cents: int = Field(gt=0)
    invoice_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


def create_schema(conn: sqlite3.Connection) -> None:
    """Create all pipeline tables if they do not already exist."""
    conn.executescript(SCHEMA_SQL)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalise_carrier(value: Any) -> str:
    if value is None:
        return "UNKNOWN"
    cleaned = str(value).strip()
    return cleaned if cleaned else "UNKNOWN"


def parse_date(raw: Any) -> str:
    """Parse a date strictly from ISO 8601, DD/MM/YYYY, or DD-Mon-YYYY to YYYY-MM-DD."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"empty or non-string date: {raw!r}")
    text = raw.strip()

    if _ISO_DATE_RE.match(text):
        dt = isoparse(text)
        return dt.strftime("%Y-%m-%d")

    if _ISO_DATETIME_RE.match(text):
        dt = isoparse(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%d")

    if _DMY_SLASH_RE.match(text):
        try:
            dt = datetime.strptime(text, "%d/%m/%Y")
        except ValueError as exc:
            raise ValueError(f"invalid DD/MM/YYYY date {text!r}: {exc}") from exc
        return dt.strftime("%Y-%m-%d")

    if _DMY_MON_RE.match(text):
        try:
            dt = datetime.strptime(text, "%d-%b-%Y")
        except ValueError as exc:
            raise ValueError(f"invalid DD-Mon-YYYY date {text!r}: {exc}") from exc
        return dt.strftime("%Y-%m-%d")

    raise ValueError(
        f"unsupported date format {text!r} (expected ISO 8601, DD/MM/YYYY, or DD-Mon-YYYY)"
    )


def parse_timestamp_utc(raw: Any) -> str:
    """Parse a timestamp strictly and return UTC 'YYYY-MM-DDTHH:MM:SSZ'.

    Naive timestamps are treated as UTC. Date-only strings default to 00:00:00Z.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"empty or non-string timestamp: {raw!r}")
    text = raw.strip()

    if _ISO_DATETIME_RE.match(text):
        dt = isoparse(text)
    elif _ISO_DATE_RE.match(text):
        dt = isoparse(text)
    elif _DMY_SLASH_RE.match(text):
        dt = datetime.strptime(text, "%d/%m/%Y")
    elif _DMY_MON_RE.match(text):
        dt = datetime.strptime(text, "%d-%b-%Y")
    else:
        raise ValueError(
            f"unsupported timestamp format {text!r} "
            "(expected ISO 8601, DD/MM/YYYY, or DD-Mon-YYYY)"
        )

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_money_cents(raw_amount: Any, currency: Any, fx_rates: dict[str, Decimal]) -> int:
    """Parse a money string and convert to integer US cents using Decimal (ROUND_HALF_UP)."""
    if not isinstance(raw_amount, str) or not raw_amount.strip():
        raise ValueError(f"empty or non-string money value: {raw_amount!r}")
    if not isinstance(currency, str) or not currency.strip():
        raise ValueError(f"empty or non-string currency: {currency!r}")

    curr = currency.strip().upper()
    if curr not in fx_rates:
        raise ValueError(f"unsupported currency: {curr!r}")

    text = raw_amount.strip()
    if text[0] in CURRENCY_SYMBOLS:
        symbol_curr = CURRENCY_SYMBOLS[text[0]]
        if symbol_curr != curr:
            raise ValueError(
                f"currency symbol {text[0]!r} ({symbol_curr}) disagrees with currency {curr!r}"
            )
        text = text[1:].strip()

    if not (_MONEY_PLAIN_RE.match(text) or _MONEY_GROUPED_RE.match(text)):
        raise ValueError(f"invalid money format: {raw_amount!r}")

    numeric_str = text.replace(",", "")
    try:
        amount = Decimal(numeric_str)
    except InvalidOperation as exc:
        raise ValueError(f"cannot parse Decimal from {raw_amount!r}") from exc

    usd_cents = (amount * fx_rates[curr] * Decimal("100")).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return int(usd_cents)


def load_fx_rates(path: Path) -> dict[str, Decimal]:
    """Load fixed currency-to-USD exchange rates from fx_rates.csv."""
    rates: dict[str, Decimal] = {}
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            code = row["currency"].strip().upper()
            rates[code] = Decimal(row["usd_rate"].strip())
    return rates


def load_rate_card(conn: sqlite3.Connection, path: Path) -> int:
    """Load carrier rate card into SQLite (idempotent). Returns rows newly inserted."""
    fx_usd = {"USD": Decimal("1")}
    inserted = 0
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            carrier = row["carrier_code"].strip()
            base_cents = parse_money_cents(row["base_usd"], "USD", fx_usd)
            per_kg_cents = parse_money_cents(row["per_kg_usd"], "USD", fx_usd)
            cur = conn.execute(
                "INSERT OR IGNORE INTO rate_card (carrier_code, base_cents, per_kg_cents) "
                "VALUES (?, ?, ?)",
                (carrier, base_cents, per_kg_cents),
            )
            inserted += cur.rowcount
    return inserted


def _quarantine(conn: sqlite3.Connection, source: str, raw_text: str, reason: str) -> None:
    raw_hash = _sha256(f"{source}\n{raw_text}")
    conn.execute(
        "INSERT OR IGNORE INTO quarantine (source, raw_text, reason, raw_hash) "
        "VALUES (?, ?, ?, ?)",
        (source, raw_text, reason, raw_hash),
    )


def _format_validation_error(exc: ValidationError) -> str:
    parts = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()]
    return "; ".join(parts)


def ingest_order_row(
    conn: sqlite3.Connection,
    raw_fields: list[str],
    raw_text: str,
    fx_rates: dict[str, Decimal],
) -> Literal["loaded", "skipped_duplicate", "quarantined"]:
    """Validate and ingest a single CSV row from orders.csv (reusable for replay)."""
    if len(raw_fields) != len(ORDERS_COLUMNS):
        _quarantine(
            conn,
            "orders",
            raw_text,
            f"malformed CSV row: expected {len(ORDERS_COLUMNS)} columns, got {len(raw_fields)}",
        )
        return "quarantined"

    row = dict(zip(ORDERS_COLUMNS, raw_fields))
    try:
        value_cents = parse_money_cents(row["order_value"], row["currency"], fx_rates)
        promised_date = parse_date(row["promised_date"])
        try:
            weight_kg = int(row["weight_kg"].strip())
        except ValueError as exc:
            raise ValueError(f"invalid weight_kg: {row['weight_kg']!r}") from exc

        record = OrderRecord(
            order_id=row["order_id"],
            customer_name=row["customer_name"],
            tier=row["tier"].strip(),
            carrier_code=_normalise_carrier(row["carrier_code"]),
            value_cents=value_cents,
            weight_kg=weight_kg,
            promised_date=promised_date,
            status=row["status"].strip(),
        )
    except ValueError as exc:
        reason = _format_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        _quarantine(conn, "orders", raw_text, reason)
        return "quarantined"

    row_hash = _sha256(record.model_dump_json())
    existing = conn.execute(
        "SELECT row_hash FROM orders WHERE order_id = ?", (record.order_id,)
    ).fetchone()

    if existing is not None:
        if existing[0] == row_hash:
            return "skipped_duplicate"
        _quarantine(
            conn,
            "orders",
            raw_text,
            f"conflict: order_id {record.order_id} already loaded with different values",
        )
        return "quarantined"

    conn.execute(
        "INSERT INTO orders "
        "(order_id, customer_name, tier, carrier_code, value_cents, weight_kg, "
        "promised_date, status, row_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            record.order_id,
            record.customer_name,
            record.tier,
            record.carrier_code,
            record.value_cents,
            record.weight_kg,
            record.promised_date,
            record.status,
            row_hash,
        ),
    )
    return "loaded"


def ingest_event_obj(
    conn: sqlite3.Connection,
    raw_obj: Any,
    arrival_seq: int,
) -> Literal["loaded", "skipped_duplicate", "quarantined"]:
    """Validate and ingest a single JSON object from tracking.json (reusable for replay)."""
    raw_text = json.dumps(raw_obj, sort_keys=True)
    if not isinstance(raw_obj, dict):
        _quarantine(conn, "tracking", raw_text, "expected JSON object for tracking event")
        return "quarantined"

    try:
        event_time = parse_timestamp_utc(raw_obj.get("event_time"))
        record = EventRecord(
            event_id=str(raw_obj.get("event_id", "")),
            order_id=str(raw_obj.get("order_id", "")),
            carrier_code=_normalise_carrier(raw_obj.get("carrier_code")),
            status=str(raw_obj.get("status", "")).strip(),
            event_time=event_time,
        )
    except ValueError as exc:
        reason = _format_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        _quarantine(conn, "tracking", raw_text, reason)
        return "quarantined"

    row_hash = _sha256(record.model_dump_json())
    existing = conn.execute(
        "SELECT row_hash FROM events WHERE event_id = ?", (record.event_id,)
    ).fetchone()

    if existing is not None:
        if existing[0] == row_hash:
            return "skipped_duplicate"
        _quarantine(
            conn,
            "tracking",
            raw_text,
            f"conflict: event_id {record.event_id} already loaded with different values",
        )
        return "quarantined"

    conn.execute(
        "INSERT INTO events "
        "(event_id, order_id, carrier_code, status, event_time, arrival_seq, row_hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            record.event_id,
            record.order_id,
            record.carrier_code,
            record.status,
            record.event_time,
            arrival_seq,
            row_hash,
        ),
    )
    return "loaded"


def ingest_invoice_row(
    conn: sqlite3.Connection,
    raw_fields: list[str],
    raw_text: str,
    fx_rates: dict[str, Decimal],
) -> Literal["loaded", "skipped_duplicate", "quarantined"]:
    """Validate and ingest a single CSV row from invoices.csv (reusable for replay)."""
    if len(raw_fields) != len(INVOICES_COLUMNS):
        _quarantine(
            conn,
            "invoices",
            raw_text,
            f"malformed CSV row: expected {len(INVOICES_COLUMNS)} columns, got {len(raw_fields)}",
        )
        return "quarantined"

    row = dict(zip(INVOICES_COLUMNS, raw_fields))
    try:
        amount_cents = parse_money_cents(row["amount"], row["currency"], fx_rates)
        invoice_date = parse_date(row["invoice_date"])
        record = InvoiceRecord(
            invoice_id=row["invoice_id"],
            order_id=row["order_id"],
            carrier_code=_normalise_carrier(row["carrier_code"]),
            record_type=row["record_type"].strip(),
            amount_cents=amount_cents,
            invoice_date=invoice_date,
        )
    except ValueError as exc:
        reason = _format_validation_error(exc) if isinstance(exc, ValidationError) else str(exc)
        _quarantine(conn, "invoices", raw_text, reason)
        return "quarantined"

    row_hash = _sha256(record.model_dump_json())
    existing = conn.execute(
        "SELECT row_hash FROM invoices WHERE invoice_id = ?", (record.invoice_id,)
    ).fetchone()

    if existing is not None:
        if existing[0] == row_hash:
            return "skipped_duplicate"
        _quarantine(
            conn,
            "invoices",
            raw_text,
            f"conflict: invoice_id {record.invoice_id} already loaded with different values",
        )
        return "quarantined"

    conn.execute(
        "INSERT INTO invoices "
        "(invoice_id, order_id, carrier_code, record_type, amount_cents, invoice_date, row_hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            record.invoice_id,
            record.order_id,
            record.carrier_code,
            record.record_type,
            record.amount_cents,
            record.invoice_date,
            row_hash,
        ),
    )
    return "loaded"


def _row_to_csv_line(fields: list[str]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow(fields)
    return buf.getvalue()


def load_orders(
    conn: sqlite3.Connection, path: Path, fx_rates: dict[str, Decimal]
) -> dict[str, int]:
    counts = {"total": 0, "loaded": 0, "skipped_duplicate": 0, "quarantined": 0}
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)  # skip header
        for raw_fields in reader:
            if not raw_fields:
                continue
            counts["total"] += 1
            raw_text = _row_to_csv_line(raw_fields)
            outcome = ingest_order_row(conn, raw_fields, raw_text, fx_rates)
            counts[outcome] += 1
    return counts


def load_events(conn: sqlite3.Connection, path: Path) -> dict[str, int]:
    counts = {"total": 0, "loaded": 0, "skipped_duplicate": 0, "quarantined": 0}
    raw_items = json.loads(path.read_text(encoding="utf-8"))
    for seq, item in enumerate(raw_items, start=1):
        counts["total"] += 1
        outcome = ingest_event_obj(conn, item, arrival_seq=seq)
        counts[outcome] += 1
    return counts


def load_invoices(
    conn: sqlite3.Connection, path: Path, fx_rates: dict[str, Decimal]
) -> dict[str, int]:
    counts = {"total": 0, "loaded": 0, "skipped_duplicate": 0, "quarantined": 0}
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)  # skip header
        for raw_fields in reader:
            if not raw_fields:
                continue
            counts["total"] += 1
            raw_text = _row_to_csv_line(raw_fields)
            outcome = ingest_invoice_row(conn, raw_fields, raw_text, fx_rates)
            counts[outcome] += 1
    return counts


def ingest_all(
    data_dir: Path = DEFAULT_DATA_DIR,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, dict[str, int]]:
    """Run full idempotent ingestion from data_dir into SQLite db_path."""
    fx_rates = load_fx_rates(data_dir / "fx_rates.csv")
    with sqlite3.connect(db_path) as conn:
        create_schema(conn)
        rate_card_loaded = load_rate_card(conn, data_dir / "rate_card.csv")
        orders_report = load_orders(conn, data_dir / "orders.csv", fx_rates)
        events_report = load_events(conn, data_dir / "tracking.json")
        invoices_report = load_invoices(conn, data_dir / "invoices.csv", fx_rates)

    return {
        "rate_card": {"loaded": rate_card_loaded},
        "orders": orders_report,
        "events": events_report,
        "invoices": invoices_report,
    }


def replay_quarantined_record(
    conn: sqlite3.Connection,
    quarantine_id: int,
    edited_raw_text: str,
    fx_rates: dict[str, Decimal],
) -> dict[str, Any]:
    """Replay an edited quarantined record through the exact same validation pipeline.

    Uses a SQLite SAVEPOINT so failed edit attempts report the exact validation
    reason without cluttering the quarantine table. On success, marks the
    quarantine row as 'replayed'.
    """
    q_row = conn.execute(
        "SELECT source, status FROM quarantine WHERE id = ?", (quarantine_id,)
    ).fetchone()
    if q_row is None:
        raise ValueError(f"quarantine id {quarantine_id} not found")

    source, status = q_row
    if status == "replayed":
        return {
            "ok": False,
            "outcome": "already_replayed",
            "message": f"Quarantine record #{quarantine_id} has already been replayed.",
        }

    cleaned = edited_raw_text.strip()
    if not cleaned:
        return {"ok": False, "outcome": "quarantined", "message": "Edited record text is empty."}

    conn.execute("SAVEPOINT replay_attempt")
    try:
        if source == "orders":
            parsed_rows = list(csv.reader(io.StringIO(cleaned)))
            if not parsed_rows or not parsed_rows[0]:
                conn.execute("ROLLBACK TO SAVEPOINT replay_attempt")
                conn.execute("RELEASE SAVEPOINT replay_attempt")
                return {"ok": False, "outcome": "quarantined", "message": "Empty CSV row."}
            raw_fields = parsed_rows[0]
            canonical_raw = _row_to_csv_line(raw_fields)
            outcome = ingest_order_row(conn, raw_fields, canonical_raw, fx_rates)
            lookup_hash = _sha256(f"orders\n{canonical_raw}")
        elif source == "invoices":
            parsed_rows = list(csv.reader(io.StringIO(cleaned)))
            if not parsed_rows or not parsed_rows[0]:
                conn.execute("ROLLBACK TO SAVEPOINT replay_attempt")
                conn.execute("RELEASE SAVEPOINT replay_attempt")
                return {"ok": False, "outcome": "quarantined", "message": "Empty CSV row."}
            raw_fields = parsed_rows[0]
            canonical_raw = _row_to_csv_line(raw_fields)
            outcome = ingest_invoice_row(conn, raw_fields, canonical_raw, fx_rates)
            lookup_hash = _sha256(f"invoices\n{canonical_raw}")
        elif source == "tracking":
            try:
                raw_obj = json.loads(cleaned)
            except json.JSONDecodeError as exc:
                conn.execute("ROLLBACK TO SAVEPOINT replay_attempt")
                conn.execute("RELEASE SAVEPOINT replay_attempt")
                return {"ok": False, "outcome": "quarantined", "message": f"Invalid JSON: {exc}"}
            next_seq = conn.execute(
                "SELECT COALESCE(MAX(arrival_seq), 0) + 1 FROM events"
            ).fetchone()[0]
            outcome = ingest_event_obj(conn, raw_obj, arrival_seq=next_seq)
            lookup_hash = _sha256(f"tracking\n{json.dumps(raw_obj, sort_keys=True)}")
        else:
            conn.execute("ROLLBACK TO SAVEPOINT replay_attempt")
            conn.execute("RELEASE SAVEPOINT replay_attempt")
            raise ValueError(f"unsupported quarantine source: {source!r}")

        if outcome in ("loaded", "skipped_duplicate"):
            conn.execute(
                "UPDATE quarantine SET status = 'replayed' WHERE id = ?",
                (quarantine_id,),
            )
            conn.execute("RELEASE SAVEPOINT replay_attempt")
            msg = (
                "Record validated, loaded into SQLite, and marked as replayed."
                if outcome == "loaded"
                else "Edited record matches an existing loaded row (exact duplicate); marked replayed."
            )
            return {"ok": True, "outcome": outcome, "message": msg}

        # Validation failed or conflicted: capture exact reason then roll back savepoint
        reason_row = conn.execute(
            "SELECT reason FROM quarantine WHERE raw_hash = ?", (lookup_hash,)
        ).fetchone()
        reason = reason_row[0] if reason_row else "Validation failed."
        conn.execute("ROLLBACK TO SAVEPOINT replay_attempt")
        conn.execute("RELEASE SAVEPOINT replay_attempt")
        return {"ok": False, "outcome": "quarantined", "message": reason}
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT replay_attempt")
        conn.execute("RELEASE SAVEPOINT replay_attempt")
        raise


def main() -> None:
    report = ingest_all()
    print("Ingestion complete:")
    for source, stats in report.items():
        summary = ", ".join(f"{k}={v}" for k, v in stats.items())
        print(f"  {source}: {summary}")


if __name__ == "__main__":
    main()
