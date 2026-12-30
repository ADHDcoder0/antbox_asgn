# SwiftShip Logistics — Reconciliation & Revenue Leakage Pipeline

**Live Dashboard:** https://swiftshiplogistics.streamlit.app/

Connects SwiftShip Logistics' three disconnected systems — **ERP orders**, **carrier tracking webhooks**, and **billing/invoice ledger** — into a single SQLite database, sizes every dollar at risk in exact integer US cents, explains the top issues in plain English with ready-to-send emails, and exposes everything on a public Streamlit dashboard.

---

## Problem Being Solved

SwiftShip Logistics loses an estimated ~$18,000/month because its ERP, carrier tracking, and billing systems do not talk to each other. Messy feeds (mixed date/currency formats, duplicate webhooks, out-of-order events, orphan records, conflicting IDs) cause silent revenue leakage across:

1. **SLA breaches** (late or overdue undelivered orders carrying Enterprise 10% / Standard 5% penalties)
2. **Billing overcharges** (rates above 102% of contracted rate card, bills on cancelled orders, duplicate invoices)
3. **Stalled shipments** (undelivered orders with no tracking scan for over 48 hours)
4. **Orphan and contradictory records** (unlinked tracking/billing records, non-Delivered scans timed after Delivered, movement on cancelled orders)

Every dollar figure is calculated deterministically in SQL and Python — zero LLM calls and zero estimates.

---

## Architecture Overview

Flat, easy-to-debug Python + SQLite pipeline:

```text
seed.py ──▶ data/ (orders.csv, tracking.json, invoices.csv, rate_card.csv, fx_rates.csv, answer_key.md)
              │
              ▼
          ingest.py (Pydantic validation, Decimal cents, strict UTC dates, quarantine + replay)
              │
              ▼
         swiftship.db (SQLite: orders, events, invoices, rate_card, quarantine, exceptions, audit_log)
              │
              ▼
          rules.sql ──▶ exceptions.py (no-double-counting sizing, KPIs, top 3 fixes, audit_log)
                           │
                           ├──▶ app.py (Streamlit UI: KPIs, filters, side-by-side detail, replay, audit)
                           └──▶ emails.py (Top-3 root causes, carrier dispute, customer update, DB grounding check)
```

| File | Responsibility |
|---|---|
| `seed.py` | Deterministic (`RANDOM_SEED = 42`) December 2026 dataset generator + `data/answer_key.md` |
| `ingest.py` | Idempotent SQLite loader, strict date/money parsing, quarantine, and `replay_quarantined_record()` |
| `rules.sql` | 10 readable SQLite views (can be queried directly in `sqlite3` during debugging) |
| `exceptions.py` | Exception deduplication, reconciled breakdowns, top 3 fixes, dashboard KPIs, and `audit_log` helpers |
| `emails.py` | Top-3 plain-English root causes, carrier dispute & customer update templates, and `verify_grounded_text()` |
| `app.py` | Presentation-only Streamlit dashboard (auto-bootstraps `swiftship.db` on first run) |
| `tests/` | `pytest` suite covering seed determinism, ingestion idempotency, rules & answer key, dashboard, emails, replay, and audit actions |

---

## Installation & Setup

Requires Python 3.12+.

```bash
git clone https://github.com/ADHDcoder0/antbox_asgn.git
cd antbox_asgn
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

---

## Running the Application

### 1. Run the CLI pipeline end-to-end
```bash
python seed.py          # generates deterministic data/ files and answer_key.md
python ingest.py        # loads data/ into swiftship.db (safe to run twice)
python exceptions.py    # runs rules.sql, sizes losses, prints reconciled summary + top 3 fixes
python emails.py        # prints top-3 diagnoses + carrier dispute & customer update emails
```

### 2. Launch the Streamlit dashboard locally
```bash
streamlit run app.py
```
`app.py` automatically seeds (if needed), ingests, and reconciles `swiftship.db` on first startup.

---

## Running Tests

```bash
python -m compileall -q -x '(\.venv|\.git)' .
python -m pytest -v
```

---

## CI/CD & Deployment

### Continuous Integration (GitHub Actions)
Workflow: [.github/workflows/ci.yml](.github/workflows/ci.yml)

| Trigger | When |
|---|---|
| `push` | to any `feature/**`, `fix/**`, `refactor/**`, `test/**`, `docs/**`, `chore/**` branch |
| `pull_request` | targeting `main` |

The `test (Python 3.12)` job runs on `ubuntu-24.04`:
1. `python -m pip install -r requirements.txt`
2. `python -m compileall -q -x '(\.venv|\.git)' .`
3. `python -m pytest -v`

### Branch Protection & Merge Strategy
- Feature branches merge into `main` through pull requests using **normal merge commits** (preserving milestone history; see [ENGINEERING_DECISIONS.md](ENGINEERING_DECISIONS.md), D8).
- Recommended `main` ruleset on GitHub (**Settings → Branches**): require pull requests, require `test (Python 3.12)` status check to pass, require branches up to date, block force pushes, restrict deletions, and leave "Require linear history" unchecked.

### Continuous Deployment (Streamlit Community Cloud)
1. Ensure the GitHub repository (`ADHDcoder0/antbox_asgn`) is **public**.
2. Open [share.streamlit.io](https://share.streamlit.io) → **Create app** → **Deploy a public app from GitHub**.
3. Configure: Repository `ADHDcoder0/antbox_asgn`, Branch `main`, Main file path `app.py`, Python version `3.12`.
4. Click **Deploy** — live at https://swiftshiplogistics.streamlit.app/. Every merge to `main` redeploys automatically.

---

## Assumptions

- **Fixed as-of timestamp:** All business rules evaluate against `2026-12-31T00:00:00Z` (stored in `rule_params`), never the system clock.
- **Exact money math:** All monetary amounts are converted with `Decimal` (`ROUND_HALF_UP`) using the fixed FX table (`data/fx_rates.csv`: USD `1.00`, EUR `1.08`, GBP `1.27`, INR `0.012`) and stored as integer US cents.
- **Strict date formats:** Only ISO 8601, `DD/MM/YYYY`, and `DD-Mon-YYYY` are accepted. Ambiguous or invalid dates (e.g., `12/25/2026`, `yesterday`) are quarantined. Naive timestamps default to UTC.
- **Conflicting duplicate IDs:** First *valid* row wins; exact duplicates are skipped and counted; different payloads sharing an ID are quarantined. An invalid first row never blocks a later valid row.
- **Contradictory status after `Delivered`:** `Delivered` remains the effective status (earliest `Delivered` timestamp) for SLA and stalled checks; a `$0.00` conflict exception is raised and full tracking history is preserved.
- **No double-counting:**
  - An order both SLA-breached and stalled counts its penalty once under `sla_breach` (stalled row remains visible at `$0.00`).
  - An invoice flagged multiple ways counts once under priority `cancelled_order > duplicate_invoice > rate_overcharge`.
  - A cancelled order with both tracking movement and a carrier bill counts the bill once under `billing_overcharge` (`cancelled_order`), with `$0.00` on the movement conflict.
  - `customer_refund` claims are displayed separately and excluded from total dollars at risk.
- **Customer update email:** Addressed to the end customer of an overdue order and never exposes internal carrier billing disputes.

---

## Known Limitations

- **Ephemeral free hosting:** Streamlit Community Cloud does not provide persistent disk storage. When the container restarts or sleeps, `swiftship.db` resets and automatically rebuilds from `data/`, so live edits (quarantine replays and `audit_log` actions) do not survive container restarts.
- **Static FX rates & as-of clock:** Exchange rates and the evaluation timestamp are fixed for deterministic reconciliation rather than pulled from live APIs.
- **Batch files vs live webhooks:** Currently ingests local CSV/JSON exports in `data/`; production deployment at SwiftShip would connect directly to ERP exports, carrier webhook endpoints, and billing feeds.
- **Single-tenant:** Designed for a single logistics operator with no user authentication layer.
