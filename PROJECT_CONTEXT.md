# Project Context

_Last updated: 2026-12-30, end of Milestone 1 (`feature/seed-data`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`feature/seed-data` (branched from `main` @ `7f3a727`).

## Implemented
- `.github/workflows/ci.yml`: Python 3.12 CI workflow (install, compileall, pytest).
- `seed.py`: deterministic (`RANDOM_SEED = 42`) December 2026 generator producing:
  - `data/orders.csv` (80 rows)
  - `data/tracking.json` (238 events)
  - `data/invoices.csv` (78 rows)
  - `data/rate_card.csv` (4 carriers: FAST, APEX, NOVA, BOLT)
  - `data/fx_rates.csv` (4 currencies: USD, EUR, GBP, INR)
  - `data/answer_key.md` (13 ingestion/format/boundary fault groups + 18 expected business-rule exceptions totaling `$18,241.00` / `1,824,100` cents)
- `tests/test_seed.py`: determinism, row counts, status/record_type coverage, raw-file fault checks, and answer key total verification.

## Database / schema
Not created yet (Milestone 2: `ingest.py`).

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 10 passed (5 smoke + 5 seed) on Python 3.14.10.

## Architecture
`seed.py → data/ (orders.csv, tracking.json, invoices.csv, rate_card.csv, fx_rates.csv, answer_key.md)`.
Remaining pipeline: `ingest.py → SQLite → rules.sql → exceptions.py → app.py / emails.py`.

## Outstanding
- Push `feature/seed-data`, open PR into `main`, verify GitHub Actions CI passes, and merge (needs approval).
- Milestone 2 (`feature/ingestion`): SQLite schema, strict parsing, quarantine, and idempotency tests.
- Milestones 3–5 + final README + optional Stretch (Milestone 6).

## Known problems
- `gh` CLI is not logged in locally; PR creation/merging is done on GitHub web UI unless `gh auth login` is run.
- `requirements.txt` still uses major-version ranges; exact pins can be locked when authorised.

## Next approved task
None. Waiting for approval to push/PR `feature/seed-data`, or to start Milestone 2 (`feature/ingestion`) after merge.
