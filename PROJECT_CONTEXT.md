# Project Context

_Last updated: 2026-12-30, end of Stretch 6A (`feature/quarantine-replay`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — merged into `main` (`91abd88`).
- Milestone 2: Ingestion (`feature/ingestion`) — merged into `main` (`250c095`).
- Milestone 3: Rules engine (`feature/rules-engine`) — merged into `main` (`84841a0`).
- Milestone 4: Dashboard & deployment (`feature/dashboard`) — merged into `main` (`5691ea4`), live at `https://swiftshiplogistics.streamlit.app/`.
- Milestone 5: Diagnosis & emails (`feature/diagnosis-emails`) — merged into `main` (`7fe5f69`).
- Stretch 6A: Quarantine edit & replay (`feature/quarantine-replay`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`feature/quarantine-replay` (branched from `main` @ `7fe5f69`).

## Implemented
- `ingest.py`: added `replay_quarantined_record()` using SQLite `SAVEPOINT` to run edited records through the exact same `ingest_order_row` / `ingest_event_obj` / `ingest_invoice_row` validators. Valid edits insert into SQLite and mark the quarantine row `replayed`; invalid edits return the exact rejection reason without cluttering `quarantine`.
- `app.py`: upgraded the `Quarantine` tab with record selector, raw-text editor, and `Replay Through Validation Pipeline` button that rebuilds exceptions and refreshes KPIs live on success.
- `tests/test_replay.py`: 3 tests covering order/event/invoice replay, KPI count drop, already-replayed protection, and failed-edit rollback.

## Database / schema
`swiftship.db` (gitignored, auto-bootstrapped on startup):
- Initial state: `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 open | `exceptions`: 18 (`$18,241.00`) | `audit_log`: 0.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 57 passed on Python 3.14.10.

## Architecture
`seed.py → data/ → ingest.py (with quarantine replay) → SQLite → rules.sql → exceptions.py → app.py / emails.py`.

## Outstanding
- Push `feature/quarantine-replay`, open PR into `main`, verify CI passes, and merge.
- Stretch 6B (`feature/audit-actions`): `Approve Dispute`, `Mark Resolved`, and `Escalate` buttons persisted to `audit_log`.
- Final `docs/final-readme`: complete `README.md` with live link + final DB numbers summary for `CUSTOMER_HANDOVER.md`.

## Known problems
- `gh` CLI is not logged in locally; PR creation/merging is done on GitHub web UI unless `gh auth login` is run.

## Next approved task
None. Waiting for approval to push/PR `feature/quarantine-replay`, then proceed to Stretch 6B (`feature/audit-actions`).
