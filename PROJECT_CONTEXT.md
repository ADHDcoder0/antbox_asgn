# Project Context

_Last updated: 2026-12-30, end of Milestone 4 (`feature/dashboard`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — merged into `main` (`91abd88`).
- Milestone 2: Ingestion (`feature/ingestion`) — merged into `main` (`250c095`).
- Milestone 3: Rules engine (`feature/rules-engine`) — merged into `main` (`84841a0`).
- Milestone 4: Dashboard & deployment prep (`feature/dashboard`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`feature/dashboard` (branched from `main` @ `84841a0`).

## Implemented
- `seed.py`, `data/`, `ingest.py`, `rules.sql`, `exceptions.py` (including dashboard helpers `ensure_database`, `get_dashboard_kpis`, `get_filtered_exceptions`, `get_exception_context`, `get_quarantine_records`).
- `app.py`: Streamlit dashboard with automatic first-run DB bootstrap, 4 KPIs (`$18,241.00` total at risk, `7.02%` SLA breach rate, `$5,191.00` / 6 overcharges, `11` quarantined), sidebar filters (carrier, tier, exception type), reconciled breakdowns, top 3 fixes, single-row selectable exceptions table with 3-column side-by-side detail view (ERP / Tracking / Billing), separate Customer Refund Claims table, and read-only Quarantine tab.
- `tests/test_app_data.py`: 5 tests including headless `AppTest` verification of `app.py`.
- `README.md`: added step-by-step Streamlit Community Cloud deployment guide.

## Database / schema
`swiftship.db` (gitignored, auto-bootstrapped on startup):
- `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 | `exceptions`: 18 (`$18,241.00`) | `audit_log`: 0.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 50 passed (5 smoke + 5 seed + 29 ingest + 6 rules + 5 dashboard) on Python 3.14.10.

## Architecture
`seed.py → data/ → ingest.py → SQLite → rules.sql → exceptions.py → app.py (UI only)`.
Remaining: `emails.py` (Milestone 5), optional Stretch (Milestone 6), final `README.md`.

## Outstanding
- Push `feature/dashboard`, open PR into `main`, verify CI passes, merge, and deploy on Streamlit Community Cloud (needs approval).
- Milestone 5 (`feature/diagnosis-emails`): top-3 plain-English root causes, carrier dispute email, customer update email, and strict DB-matching test.

## Known problems
- `gh` CLI is not logged in locally; PR creation/merging is done on GitHub web UI unless `gh auth login` is run.
- Live Streamlit Community Cloud URL not yet created until `feature/dashboard` is merged into `main`.

## Next approved task
None. Waiting for approval to push/PR `feature/dashboard`, deploy, and proceed to Milestone 5 (`feature/diagnosis-emails`).
