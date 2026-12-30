# Project Context

_Last updated: 2026-12-30, end of Milestone 3 (`feature/rules-engine`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — merged into `main` (`91abd88`).
- Milestone 2: Ingestion (`feature/ingestion`) — merged into `main` (`250c095`).
- Milestone 3: Rules engine (`feature/rules-engine`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`feature/rules-engine` (branched from `main` @ `250c095`).

## Implemented
- `seed.py` + `data/`: deterministic December 2026 datasets and `answer_key.md`.
- `ingest.py`: idempotent SQLite loader with strict date/money parsing and quarantine.
- `rules.sql`: 10 SQLite views (`v_order_facts`, `v_sla_breach`, `v_stalled`, `v_overcharge_cancelled`, `v_overcharge_duplicate`, `v_overcharge_rate`, `v_orphan_event`, `v_orphan_invoice`, `v_conflict_after_delivered`, `v_conflict_cancelled_movement`) reading fixed `as_of = 2026-12-31T00:00:00Z` from `rule_params`.
- `exceptions.py`: rebuilds `exceptions` table with strict no-double-counting, computes reconciled totals by exception type and carrier, ranks top 3 fixes by dollars, and lists customer refund claims separately.
- `tests/test_rules.py`: 6 hand-worked boundary, rounding, deduplication, and full `answer_key.md` exact-match tests.

## Database / schema
`swiftship.db` (gitignored):
- `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 | `exceptions`: 18 (`$18,241.00` total at risk) | `audit_log`: 0.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 45 passed (5 smoke + 5 seed + 29 ingest + 6 rules) on Python 3.14.10.

## Architecture
`seed.py → data/ → ingest.py → SQLite → rules.sql → exceptions.py`.
Remaining pipeline: `app.py` (Milestone 4), `emails.py` (Milestone 5), optional Stretch (Milestone 6), final `README.md`.

## Outstanding
- Push `feature/rules-engine`, open PR into `main`, verify GitHub Actions CI passes, and merge (needs approval).
- Milestone 4 (`feature/dashboard`): Streamlit dashboard (`app.py`), auto-bootstrap DB, KPIs, filters, side-by-side detail view, and Streamlit Cloud deployment.
- Milestone 5 (`feature/diagnosis-emails`) + final README + optional Stretch (Milestone 6).

## Known problems
- `gh` CLI is not logged in locally; PR creation/merging is done on GitHub web UI unless `gh auth login` is run.
- `requirements.txt` still uses major-version ranges; exact pins can be locked when authorised.

## Next approved task
None. Waiting for approval to push/PR `feature/rules-engine`, or to start Milestone 4 (`feature/dashboard`) after merge.
