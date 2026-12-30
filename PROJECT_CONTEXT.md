# Project Context

_Last updated: 2026-12-30, end of Milestone 2 (`feature/ingestion`)._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`) — merged into `main` (`7f3a727`).
- Milestone 1: Seed data (`feature/seed-data`) — merged into `main` (`91abd88`).
- Milestone 2: Ingestion (`feature/ingestion`) — implemented, tested locally, committed locally, **not pushed**.

## Current branch
`feature/ingestion` (branched from `main` @ `91abd88`).

## Implemented
- `.github/workflows/ci.yml`: Python 3.12 CI workflow (install, compileall, pytest).
- `seed.py` + `data/`: deterministic (`RANDOM_SEED = 42`) December 2026 datasets (`orders.csv`, `tracking.json`, `invoices.csv`, `rate_card.csv`, `fx_rates.csv`, `answer_key.md`).
- `ingest.py`:
  - SQLite schema (`orders`, `events`, `invoices`, `rate_card`, `quarantine`, `exceptions`, `audit_log`) with primary keys and `quarantine.raw_hash UNIQUE`.
  - Strict date/timestamp parsing (ISO 8601, `DD/MM/YYYY`, `DD-Mon-YYYY` only; never guesses; UTC `Z` storage).
  - Exact money parsing with `Decimal` (`ROUND_HALF_UP`) to integer US cents, with currency symbol validation.
  - Missing carrier codes normalised to `UNKNOWN`.
  - Idempotent loaders: first valid row wins (Decision #4), exact duplicates skipped and counted, conflicting same-ID rows and unreadable rows quarantined with exact reason and raw text.
  - Reusable single-row ingestion functions (`ingest_order_row`, `ingest_event_obj`, `ingest_invoice_row`) ready for Milestone 6 quarantine replay.
- `tests/test_ingest.py`: 29 tests covering dates, timestamps, money, idempotency, record conservation, Decision #4 conflicts, and carrier normalisation.

## Database / schema
Created by `ingest.py` (`swiftship.db`, gitignored):
- `orders`: 73 | `events`: 234 | `invoices`: 76 | `rate_card`: 4 | `quarantine`: 11 | `exceptions`: 0 | `audit_log`: 0.

## Tests
- `.venv/bin/python -m compileall -q -x '(\.venv|\.git)' .` — exit 0.
- `.venv/bin/python -m pytest -v` — 39 passed (5 smoke + 5 seed + 29 ingest) on Python 3.14.10.

## Architecture
`seed.py → data/ → ingest.py → SQLite (swiftship.db)`.
Remaining pipeline: `rules.sql → exceptions.py → app.py / emails.py`.

## Outstanding
- Push `feature/ingestion`, open PR into `main`, verify GitHub Actions CI passes, and merge (needs approval).
- Milestone 3 (`feature/rules-engine`): `rules.sql`, `exceptions.py`, hand-worked rule tests, and exact match against `data/answer_key.md`.
- Milestones 4–5 + final README + optional Stretch (Milestone 6).

## Known problems
- `gh` CLI is not logged in locally; PR creation/merging is done on GitHub web UI unless `gh auth login` is run.
- `requirements.txt` still uses major-version ranges; exact pins can be locked when authorised.

## Next approved task
None. Waiting for approval to push/PR `feature/ingestion`, or to start Milestone 3 (`feature/rules-engine`) after merge.
