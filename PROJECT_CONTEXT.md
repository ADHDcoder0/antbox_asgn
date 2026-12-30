# Project Context

_Last updated: 2026-12-30, end of Final Milestone (`docs/final-readme`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — merged into `main` (`91abd88`).
- Milestone 2: Ingestion (`feature/ingestion`) — merged into `main` (`250c095`).
- Milestone 3: Rules engine (`feature/rules-engine`) — merged into `main` (`84841a0`).
- Milestone 4: Dashboard & deployment (`feature/dashboard`) — merged into `main` (`5691ea4`), live at `https://swiftshiplogistics.streamlit.app/`.
- Milestone 5: Diagnosis & emails (`feature/diagnosis-emails`) — merged into `main` (`7fe5f69`).
- Stretch 6A: Quarantine edit & replay (`feature/quarantine-replay`) — merged into `main` (`d76d88f`).
- Stretch 6B: Operator audit actions (`feature/audit-actions`) — merged into `main` (`df838c7`).
- Final README (`docs/final-readme`) — written, verified, committed locally, **not pushed**.

## Current branch
`docs/final-readme` (branched from `main` @ `df838c7`).

## Implemented
Complete SwiftShip reconciliation pipeline (`seed.py`, `ingest.py`, `rules.sql`, `exceptions.py`, `emails.py`, `app.py`, `tests/`, `data/`, `.github/workflows/ci.yml`, `README.md`, `AGENTS.md`, `ENGINEERING_DECISIONS.md`, `PROJECT_CONTEXT.md`).

## Database / schema
`swiftship.db` (gitignored, auto-bootstrapped on startup):
- `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 open | `exceptions`: 18 (`$18,241.00`) | `audit_log`: populated by operator UI actions.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 59 passed in 1.34s on Python 3.14.10.

## Architecture
`seed.py → data/ → ingest.py (with quarantine replay) → SQLite → rules.sql → exceptions.py (with audit_log) → app.py / emails.py`.

## Outstanding
- Push `docs/final-readme`, open PR into `main`, verify CI passes, and merge.
- User writes `CUSTOMER_HANDOVER.md` (using the DB-backed numbers summary) and commits/pushes it before submitting the public GitHub repo + live link (`https://swiftshiplogistics.streamlit.app/`).

## Known problems
- Free Streamlit Community Cloud hosting uses an ephemeral filesystem; `swiftship.db` resets to deterministic seed data on container restart (documented in `README.md`).

## Next approved task
All engineering milestones are complete. Ready for final PR merge and user-authored `CUSTOMER_HANDOVER.md`.
