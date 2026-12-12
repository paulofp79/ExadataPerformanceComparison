# ExaCompare - rules for working in this repo

- Never store a database password: not on disk, in SQLite, in logs, in run/ files or in the browser. Passwords live
  only in `engine/targets.py` sources while connected. Every log line, error and API/SSE payload goes through
  `app/redact.py`. `backend/tests/test_secret_leaks.py` greps the data folder for the password; keep it passing and
  extend it when you add a new place that writes data.
- Keep `oracle/demo_source.py` in parity with `oracle/oracle_source.py`: same methods, same result shapes. Every new
  source method gets a parity test in `backend/tests/test_parity.py`.
- All Oracle SQL lives in `backend/app/oracle/sql.py`. When a statement reads a new view, add the grant to
  `sql/grants.sql` and the README privileges table.
- After any UI change, run `make frontend` and commit `frontend/dist` with the source. `src/build-fresh.test.ts`
  fails when dist is stale.
- EF is always `--ef` (#3B76E1) and HD always `--hd` (#E8833A), in every chart and badge.
- `make test` (pytest + Vitest) must pass, and `make sim` must show every page working on demo data.
- With login on, every `/api/` route needs a session and every change needs the CSRF header; only `/api/health`,
  `/api/auth/state` and `/api/auth/login` are public. Keep it that way for new routes (`backend/tests/test_auth.py`).
- Exports (`engine/history.py`) pass through the redactor too; `test_history.py` checks that no export holds the password.
