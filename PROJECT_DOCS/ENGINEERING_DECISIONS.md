# Engineering Decisions

Each entry: the decision, why, and what else was considered.

## D1. SQLite with plain SQL, no ORM
- **Why:** one file, ships with Python, every query is readable and can be run by hand in `sqlite3` while debugging.
- **Alternatives:** SQLAlchemy (extra layer to explain), Postgres (needs hosting).

## D2. Money as integer US cents, converted with Decimal
- **Why:** floats cannot represent cents exactly (`0.1 + 0.2 != 0.3`). Integers add up exactly, so breakdowns always reconcile with the total.
- **Alternatives:** floats (rounding drift), storing Decimal as text (awkward to sum in SQL).

## D3. Only three date formats; never guess
- **Why:** `05/12/2026` could mean 5 December or 12 May. Accepting only ISO 8601, `DD/MM/YYYY` and `DD-Mon-YYYY` makes every accepted date unambiguous; anything else is quarantined with a reason.
- **Alternatives:** `dateutil.parser.parse` (guesses silently).

## D4. Contradictory status: Delivered stays effective
- **Decision:** if a non-Delivered event is timed after a Delivered event, the order counts as delivered (earliest Delivered time) and a $0 contradiction exception is raised. Both events stay in the database; tracking history is never deleted or rewritten.
- **Alternatives:** trust the latest event (would re-open delivered orders and invent stalls).

## D5. Billed cancelled order: count the bill once
- **Decision:** the invoice amount is counted under the cancelled-order billing exception. The related movement/status conflict carries $0 extra.
- **Why:** prevents double counting.

## D6. Conflicting rows sharing an ID: first valid row wins
- **Decision:** the first *valid* row for an ID is loaded; an identical later row is skipped and counted; a different later row is quarantined with raw text and exact reason. An invalid first occurrence goes to quarantine and does **not** block a later valid row.
- **Alternatives:** quarantine every version (loses good data).

## D7. Customer update email goes to the end customer
- **Decision:** the email to the end customer of a late order states the delay, current status and order details, and never mentions internal carrier disputes.

## D8. Normal merge commits into main
- **Why:** keeps each milestone's feature-branch history visible on `main`, which makes the development process easy to show.
- **Alternatives:** squash (loses per-commit history), rebase (rewrites commits).

## D9. CI on Python 3.12 only
- **Why:** matches the planned Streamlit Community Cloud runtime. Python 3.14 compatibility is checked locally, not in CI.
- **Alternatives:** a 3.12 + 3.14 matrix (doubles CI time for little benefit).

## D10. Version ranges in requirements.txt (for now)
- **Why:** no library may be installed locally until authorised, so exact versions cannot be resolved and verified yet. Ranges pin the major version (and Streamlit >= 1.40 for table row selection). They will be replaced by exact pins once an install has been run and verified.
- **Alternatives:** exact pins chosen blind (could name versions that fail to install).

## D11. CI workflow kept minimal
- **Why:** install, compile check and pytest are exactly what the brief requires. `permissions: contents: read` follows least privilege; `timeout-minutes: 10` stops a hung job from burning minutes.
- **Alternatives:** adding linters or coverage tools (extra dependencies, not required).
