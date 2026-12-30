# Project Context

_Last updated: 2026-12-30, end of Milestone 5 (`feature/diagnosis-emails`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — merged into `main` (`91abd88`).
- Milestone 2: Ingestion (`feature/ingestion`) — merged into `main` (`250c095`).
- Milestone 3: Rules engine (`feature/rules-engine`) — merged into `main` (`84841a0`).
- Milestone 4: Dashboard & deployment (`feature/dashboard`) — merged into `main` (`5691ea4`), live at `https://swiftshiplogistics.streamlit.app/`.
- Milestone 5: Diagnosis & emails (`feature/diagnosis-emails`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`feature/diagnosis-emails` (branched from `main` @ `5691ea4`).

## Implemented
- `seed.py`, `data/`, `ingest.py`, `rules.sql`, `exceptions.py`.
- `emails.py`:
  - `diagnose_top_exceptions()`: plain-English root causes for top 3 exceptions (`ORD-2001`, `ORD-2003`, `ORD-2004`) citing order IDs, timestamps, invoiced vs contracted amounts, and dollar impact.
  - `carrier_dispute_email()`: ready-to-send dispute notice to `BOLT` for 3 overcharged invoices totaling `$2,398.00`.
  - `customer_update_email()`: customer-facing delay update to Cobalt Electronics (`ORD-2003`) without exposing internal carrier disputes (Decision #1).
  - `verify_grounded_text()`: regex + SQLite verification that fails on any unknown ID or unmatched dollar figure.
- `app.py`: added `Diagnosis & Emails` tab displaying top-3 root causes and both ready-to-send emails alongside the live dashboard.
- `tests/test_emails.py`: 4 tests verifying diagnoses, emails, customer-safety, and tamper-detection failures.

## Database / schema
`swiftship.db` (gitignored, auto-bootstrapped on startup):
- `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 | `exceptions`: 18 (`$18,241.00`) | `audit_log`: 0.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 54 passed (5 smoke + 5 seed + 29 ingest + 6 rules + 5 dashboard + 4 emails) on Python 3.14.10.

## Architecture
`seed.py → data/ → ingest.py → SQLite → rules.sql → exceptions.py → app.py / emails.py`.
All Must-Haves (Milestones 1–5) are implemented.

## Outstanding
- Push `feature/diagnosis-emails`, open PR into `main`, verify CI passes, and merge (auto-redeploys `https://swiftshiplogistics.streamlit.app/`).
- Optional Stretch (Milestone 6): `feature/quarantine-replay` (edit & replay quarantined rows) and `feature/audit-actions` (Approve Dispute / Mark Resolved / Escalate saved to `audit_log`) — only if approved.
- Final `docs/final-readme` branch (complete `README.md` with live link + final DB numbers summary for `CUSTOMER_HANDOVER.md`).

## Known problems
- `gh` CLI is not logged in locally; PR creation/merging is done on GitHub web UI unless `gh auth login` is run.

## Next approved task
None. Waiting for approval to push/PR `feature/diagnosis-emails`, then choose between Stretch (Milestone 6) or final `README.md` + DB numbers summary.
