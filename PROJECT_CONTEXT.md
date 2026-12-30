# Project Context

_Last updated: 2026-12-30, end of Audit Remediation (`fix/audit-remediation`)._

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
- Dashboard Visualisation & UI Refinement (`feature/dashboard-visualisation`) — merged into `main` (`2524e70`).
- Audit Remediation (`fix/audit-remediation`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`fix/audit-remediation` (branched from `main` @ `2524e70`).

## Implemented in `fix/audit-remediation`
- `exceptions.py`: `rebuild_exceptions()` now preserves existing `exceptions.id` values by natural key `(type, reason, order_id, invoice_id, event_id)` so `audit_log` rows stay linked across quarantine replays and re-reconciliations (`F-02`).
- `rules.sql`: `v_overcharge_*` views fall back to `invoices.carrier_code` when `orders.carrier_code = 'UNKNOWN'` (`F-03`), and `v_order_facts.latest_status` breaks same-second `event_time` ties by `arrival_seq DESC` (`F-07`).
- `app.py`: `_render_email_card()` escapes untrusted email header/body strings via `html.escape()` (`F-04`), and unused colour constants were removed (`F-07`).
- `emails.py`: non-SLA branches of `diagnose_exception()` now cite exact invoice/event dates and human-readable reason labels (`F-05b`), passing `verify_grounded_text()` across all 18 exceptions.
- `tests/`: added 4 regression tests (`test_audit.py`, `test_rules.py`, `test_emails.py`, `test_app_data.py`).

## Database / schema
`swiftship.db` (gitignored, auto-bootstrapped on startup):
- `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 open | `exceptions`: 18 (`$18,241.00`) | `audit_log`: populated by operator UI actions.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 67 passed in 2.60s on Python 3.14.10.

## Outstanding
- Push `fix/audit-remediation`, open PR into `main`, verify CI passes, and merge (auto-redeploys `https://swiftshiplogistics.streamlit.app/`).
- **Mandatory user deliverable (`F-01`, 20 marks):** You write and commit `CUSTOMER_HANDOVER.md` before final submission.
