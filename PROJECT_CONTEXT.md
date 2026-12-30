# Project Context

_Last updated: 2026-12-30, end of Stretch 6B (`feature/audit-actions`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — merged into `main` (`91abd88`).
- Milestone 2: Ingestion (`feature/ingestion`) — merged into `main` (`250c095`).
- Milestone 3: Rules engine (`feature/rules-engine`) — merged into `main` (`84841a0`).
- Milestone 4: Dashboard & deployment (`feature/dashboard`) — merged into `main` (`5691ea4`), live at `https://swiftshiplogistics.streamlit.app/`.
- Milestone 5: Diagnosis & emails (`feature/diagnosis-emails`) — merged into `main` (`7fe5f69`).
- Stretch 6A: Quarantine edit & replay (`feature/quarantine-replay`) — merged into `main` (`d76d88f`).
- Stretch 6B: Operator audit actions (`feature/audit-actions`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`feature/audit-actions` (branched from `main` @ `d76d88f`).

## Implemented
- `exceptions.py`: added `VALID_AUDIT_ACTIONS`, `record_audit_action()`, `get_latest_audit_actions()`, and `get_audit_log()`.
- `app.py`:
  - Added `Latest Action` column to the Exceptions table.
  - Added `Approve Dispute`, `Mark Resolved`, and `Escalate` buttons (plus optional note and per-exception action history) in the exception detail view, persisted to SQLite `audit_log`.
  - Added an `Audit Log` tab displaying the full operator action trail.
- `tests/test_audit.py`: 2 tests verifying persistence, latest-action lookup, newest-first ordering, and rejection of invalid actions or unknown exception IDs.

## Database / schema
`swiftship.db` (gitignored, auto-bootstrapped on startup):
- `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 open | `exceptions`: 18 (`$18,241.00`) | `audit_log`: populated by operator UI actions.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 59 passed on Python 3.14.10.

## Architecture
`seed.py → data/ → ingest.py (with quarantine replay) → SQLite → rules.sql → exceptions.py (with audit_log) → app.py / emails.py`.

## Outstanding
- Push `feature/audit-actions`, open PR into `main`, verify CI passes, and merge.
- Final `docs/final-readme`: complete `README.md` with architecture, setup, live URL, assumptions, and known limits + deliver database-backed numbers summary for `CUSTOMER_HANDOVER.md`.

## Known problems
- `gh` CLI is not logged in locally; PR creation/merging is done on GitHub web UI unless `gh auth login` is run.

## Next approved task
None. Waiting for approval to push/PR `feature/audit-actions`, then finalize `README.md` on `docs/final-readme`.
