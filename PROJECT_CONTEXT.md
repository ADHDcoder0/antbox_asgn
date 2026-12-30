# Project Context

_Last updated: 2026-12-30, end of Dashboard Visualisation & UI Refinement (`feature/dashboard-visualisation`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — merged into `main` (`91abd88`).
- Milestone 2: Ingestion (`feature/ingestion`) — merged into `main` (`250c095`).
- Milestone 3: Rules engine (`feature/rules-engine`) — merged into `main` (`84841a0`).
- Milestone 4: Dashboard & deployment (`feature/dashboard`) — merged into `main` (`5691ea4`), live at `https://swiftshiplogistics.streamlit.app/`.
- Milestone 5: Diagnosis & emails (`feature/diagnosis-emails`) — merged into `main` (`7fe5f69`).
- Stretch 6A: Quarantine edit & replay (`feature/quarantine-replay`) — merged into `main` (`d76d88f`).
- Stretch 6B: Operator audit actions (`feature/audit-actions`) — merged into `main` (`df838c7`).
- Final README (`docs/final-readme`) — merged into `main` (`974d636`).
- Dashboard Visualisation & UI Refinement (`feature/dashboard-visualisation`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`feature/dashboard-visualisation` (branched from `main` @ `974d636`).

## Implemented
- `.streamlit/config.toml`: restrained dark theme tokens (`#101722` background, `#192433` surface, `#4C8DFF` primary blue, `#EDF2F8` text).
- `exceptions.py`: added pure presentation/aggregation helpers (`format_exception_type`, `build_exceptions_dataframe`, `format_exceptions_for_display`, `aggregate_exposure_by_type`, `aggregate_exposure_by_carrier`, `explain_quarantine_reason`) preserving all internal IDs and backend logic.
- `app.py`: compact SwiftShip Logistics header, Financial Overview KPIs, Operational Exposure horizontal Altair bar charts, shared filtered DataFrame powering both **Table** and **Graph** views without resetting filters, refined Billing & Invoices detail panel, wrapped Email cards, and readable Quarantine explanations alongside original technical reasons.
- `tests/test_app_data.py`: 9 tests covering Graph aggregations, shared filtered DataFrame consistency, empty/missing categories, non-mutation of internal IDs, quarantine explanations, and headless `AppTest` Table/Graph toggle + filter persistence.

## Database / schema
`swiftship.db` (gitignored, auto-bootstrapped on startup):
- `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 open | `exceptions`: 18 (`$18,241.00`) | `audit_log`: populated by operator UI actions.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 63 passed in 2.22s on Python 3.14.10.

## Architecture
`seed.py → data/ → ingest.py → SQLite → rules.sql → exceptions.py (shared filtered DataFrame + aggregations) → app.py (Table/Graph UI) / emails.py`.

## Outstanding
- Push `feature/dashboard-visualisation`, open PR into `main`, verify CI passes, and merge (auto-redeploys `https://swiftshiplogistics.streamlit.app/`).
- User writes `CUSTOMER_HANDOVER.md`.

## Known problems
- Free Streamlit Community Cloud hosting uses an ephemeral filesystem; `swiftship.db` resets to deterministic seed data on container restart.

## Next approved task
Waiting for approval to push/PR `feature/dashboard-visualisation`.
