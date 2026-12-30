# Project Context

_Last updated: 2026-12-30, end of CI milestone._

## Completed milestones
- CI pipeline (`feature/ci-pipeline`). Committed locally, **not pushed**, CI **not yet run on GitHub**.

## Current branch
`feature/ci-pipeline` (branched from `main` @ `166a774`).

## Implemented
- `.github/workflows/ci.yml`: Python 3.12 job with install, compile check and pytest.
- `requirements.txt` (version ranges; see D10), `.gitignore`.
- `tests/test_smoke.py`: dependency import checks.
- Docs: `AGENTS.md`, `ENGINEERING_DECISIONS.md`, this file, starter `README.md`.

## Database / schema
Not created yet (Milestone 2).

## Tests
- `tests/test_smoke.py` written. **Not run locally:** pytest, dateutil and streamlit are not installed, and installing needs approval.
- Compile check run locally with the system Python 3.14.

## Architecture
No application code yet. Planned flow: `seed.py → data/ → ingest.py → SQLite → rules.sql → exceptions.py → app.py / emails.py`.

## Outstanding
- Push the branch, open a PR, and confirm a real GitHub Actions run (needs approval).
- Branch protection on `main` (needs a public repo and admin access; see README).
- Local venv install (needs approval), then exact version pins.

## Known problems
- `gh` CLI is not logged in, so PRs and protection must be done via `gh auth login` or the GitHub web UI.

## Next approved task
None. Waiting for approval to push, or to start Milestone 1 (`feature/seed-data`).
