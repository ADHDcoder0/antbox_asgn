# AGENTS.md

Permanent rules for any AI assistant working in this repository.
General engineering rules live in [agentGuardrails.md](agentGuardrails.md); this file adds project-specific rules.

## Project
SwiftShip Logistics take-home: reconcile ERP orders, carrier tracking and billing; size losses in exact cents; show them on a public Streamlit dashboard.

## Stack (nothing else without approval)
Python 3 (CI: 3.12), SQLite (`sqlite3`, no ORM), Pydantic, python-dateutil, Streamlit, pytest, GitHub Actions.
No LLM calls, API keys, React, FastAPI or Docker.

## Structure (flat)
`seed.py`, `ingest.py`, `rules.sql`, `exceptions.py`, `emails.py`, `app.py`, `tests/`, `data/`.
No managers, factories, repositories or service layers.

## Money and time rules
- Money is integer US cents, converted with `Decimal` and `ROUND_HALF_UP`.
- Every dollar figure comes from SQL or Python, never estimated.
- Business rules use the fixed as-of time `2026-12-31T00:00:00Z`, never the system clock.
- Dates: only ISO 8601, `DD/MM/YYYY`, `DD-Mon-YYYY`. Never guess. Store UTC.
- No dollar is counted twice.

## Git workflow
- Never work on `main`. Use `feature/`, `fix/`, `refactor/`, `test/`, `docs/` or `chore/` branches.
- Conventional Commits, one logical change per commit, stage explicit paths only.
- Commit on feature branches at the end of an approved milestone.
- Push, open PRs, merge and change remote settings only with explicit approval.
- PRs merge into `main` with **normal merge commits** after CI passes.
- Forbidden: `git reset --hard`, `git clean -fd`, `git push --force`, destructive checkouts.

## Every milestone
Run tests, review `git diff` and `git diff --check`, update `PROJECT_CONTEXT.md`, commit, report, then STOP for approval.

## Stop and ask when
The PDF conflicts with requirements; an architectural change, new dependency or destructive Git operation is needed; user changes could be overwritten; requirements are ambiguous; scope grows; a security or data-integrity issue appears.

## Never
Network access or library installs without permission. Claiming success without running it. Weakening tests to pass. Writing `CUSTOMER_HANDOVER.md` (the user writes it).
