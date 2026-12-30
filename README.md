# SwiftShip Reconciliation Pipeline

> Work in progress. This README grows with each milestone.

Connects SwiftShip Logistics' ERP orders, carrier tracking and billing ledger, finds where money is lost, sizes it in exact dollars and shows it on a public Streamlit dashboard.

## CI/CD

### Continuous integration (GitHub Actions)
Workflow: [.github/workflows/ci.yml](.github/workflows/ci.yml)

| Trigger | When |
|---|---|
| `push` | to any `feature/**`, `fix/**`, `refactor/**`, `test/**`, `docs/**`, `chore/**` branch |
| `pull_request` | targeting `main` |

The single job, `test (Python 3.12)`, runs on `ubuntu-24.04`:
1. `python -m pip install -r requirements.txt`
2. `python -m compileall -q -x '(\.venv|\.git)' .`: fails on any syntax error
3. `python -m pytest -v`: fails on any failing test

If any step fails, the job fails and the PR shows a red check.

Run the same checks locally:
```bash
python3.12 -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements.txt
python -m compileall -q -x '(\.venv|\.git)' .
python -m pytest -v
```

### Branch protection for `main` (manual setup)
Requires a **public** repository (or a paid plan) and admin rights. On GitHub: **Settings → Branches → Add branch ruleset** (or classic **Branch protection rule**) for `main`:

- [x] Require a pull request before merging
- [x] Require status checks to pass, required check: **`test (Python 3.12)`**. It only appears in the list after the workflow has run once.
- [x] Require branches to be up to date before merging
- [x] Block force pushes
- [x] Restrict deletions
- Do not tick "Require linear history". It would forbid the merge commits this project uses.

Under **Settings → General → Pull Requests**, keep **Allow merge commits** enabled. Optionally disable squash and rebase merging so merge commits are the only option.

Check the result (after `gh auth login`):
```bash
gh api repos/ADHDcoder0/antbox_asgn/branches/main/protection
```

### Continuous deployment (Streamlit Community Cloud)
`app.py` automatically seeds (if needed), ingests, and reconciles `swiftship.db` on first startup — no API keys, secrets, or manual DB setup required.

**Manual setup steps:**
1. Ensure the GitHub repository (`ADHDcoder0/antbox_asgn`) is **public**.
2. Merge `feature/dashboard` into `main` after GitHub Actions CI passes.
3. Open [share.streamlit.io](https://share.streamlit.io) and sign in with GitHub.
4. Click **Create app** → **Deploy a public app from GitHub**:
   - **Repository:** `ADHDcoder0/antbox_asgn`
   - **Branch:** `main`
   - **Main file path:** `app.py`
5. Click **Advanced settings** → set **Python version** to **`3.12`**.
6. Click **Deploy**.
7. Verify the live URL opens in a private/incognito browser window with no login required.
8. Every subsequent merge to `main` automatically redeploys the live dashboard.

> **Note:** Streamlit Community Cloud uses an ephemeral filesystem; when the container restarts, `swiftship.db` is rebuilt deterministically from `data/`.

## Merge strategy
Feature branches merge into `main` through pull requests using **normal merge commits** (see [ENGINEERING_DECISIONS.md](ENGINEERING_DECISIONS.md), D8).
