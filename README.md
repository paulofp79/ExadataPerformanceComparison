# ExaCompare

A local web tool for an Oracle / Exadata DBA to run **the same SQL on two Exadata systems**, one **all-flash (EF)**
and one with **hard disks (HD)**, and see exactly where the time goes on each: session statistics, time model,
wait events, smart scan and offload, flash cache, storage indexes, single-block and multiblock read latency, and
the execution plans side by side.

> **Status:** all five milestones are built and tested on demo data: connections, Setup, measured test runs, Compare,
> History with export and trend, and login + HTTPS for network access. Not yet tried against real EF and HD systems.

| Milestone | Delivers | State |
|---|---|---|
| M1 | Package, SQLite, CLI and `exacompare.sh`, demo source, connections and login page | done |
| M2 | Run engine: fresh session per iteration, stat snapshots with calibration, live progress (SSE) | done |
| M3 | Compare page: KPI tiles, charts, stat-delta table, plans, findings | done |
| M4 | Setup: DDL generator and loader on EF, HD or both | done |
| M5 | History, per-query trend, CSV/zip export, login + HTTPS for network access | done |

## What you get

| Page | Shows |
|---|---|
| **Connect** | Two cards, EF and HD. **Test** shows the DB version, instance and host, RAC instance count, storage cell count, cell model and cell software version (`V$CELL`, `V$CELL_CONFIG`), `statistics_level`, and whether the user can read `V$MYSTAT`, `V$STATNAME`, `V$SESSTAT`, `V$SESS_TIME_MODEL`, `V$SESSION_EVENT`, `V$SQL` and `DBMS_XPLAN.DISPLAY_CURSOR`, and has `ALTER SYSTEM` for the cache flush. The header badge shows what is connected; **Disconnect** returns here without a restart. Each card lists its **saved connections** (name, user@dsn, last used; never the password): one click fills the card and you type only the password. Untick "Save this connection" to leave one out. |
| **Overview** | Both systems, plus their **init parameters side by side**: about 50 performance-related parameters from `V$PARAMETER` in five groups (memory, CPU and processes, parallel query, optimizer, I/O and Exadata), each marked same, close (sizes and counts within 10%) or differs, with a line on why it matters and an "only differences" filter. Every run records them too, and Compare warns when the runs' parameters differ. |
| **Setup** | An editable DDL script for the test table and index (and, optionally, a schema-only owner with no password): row count, row size, compression (none, OLTP, HCC QUERY/ARCHIVE LOW/HIGH), `CELL_FLASH_CACHE` (DEFAULT/KEEP/NONE), load parallelism and statistics. Runs on EF, HD or both with live progress, then shows segment size and blocks per side and says whether the two sides match (size, rows, compression, flash cache setting). Setup and test runs never overlap. |
| **Run** | SQL with binds and pre-run `ALTER SESSION` statements; iterations alternating EF and HD (EF,HD then HD,EF), warm-up rounds to discard, fetch all rows or wrap in `count(*)`, arraysize, the `GATHER_PLAN_STATISTICS` hint, optional buffer cache flush. Each iteration appears as it finishes, with its elapsed time, rows, consistent gets, physical reads, offload-eligible bytes, SQL_ID and plan hash; the running median per side and the HD vs EF difference update live, and a warning shows when the plan hash values differ. One run at a time. |
| **Compare** | Any two measured sides: one run's EF vs HD (the default), or any run and side against any other. **Findings** first, rule-based, each with the numbers behind it: which side is slower and by how much, then why ("HD is slower because of cell single block physical read latency, not more I/O", "Smart scan did not happen on HD", "HD scans the same data more slowly", more physical reads, CPU-bound), then warnings (different plans, different amount of work, noisy iterations) and notes (storage index, flash cache). **KPI tiles** with both values and the % difference: elapsed median, DB CPU, DB wait time, consistent gets, physical reads and bytes, offload-eligible and interconnect bytes, offload efficiency, storage index savings, flash cache hit %, single-block, multiblock and smart scan latency. **Charts** (ECharts): elapsed per iteration with medians, where the time goes (DB CPU / DB waits / client) and wait events as stacked bars, read latency, and I/O and offload bytes. **Plans** side by side with a warning when the plan hash values differ. **All statistics**: every delta (statistics, time model, waits, `V$SQL` I/O) with median/min/max per side and the difference, a name filter that works like `LIKE` (`cell%flash%`, or plain text for `%text%`), sorting, and CSV export. |
| **History** | Every run with each side's median elapsed time, the HD vs EF difference, the iteration count and the plan hash values (flagged when they differ). Filter by text (SQL, label or query name), query, status, date range, and real or demo data. Tick one run to compare its EF and HD, or two runs to compare EF vs EF, HD vs HD, or crosswise. **Export** one run as CSV (long format: every statistic, time model, wait and `V$SQL` delta per iteration) or the ticked runs as a zip (per run: `run.json` with the parameters and both systems as probed, `query.sql`, `iterations.csv`, `values.csv`, `calibration.csv`, and the plans). **Trend** charts one query's EF and HD medians run after run, so you see when the gap changed; give the query a name to find it again. |

## Install

```bash
make venv            # python3 -m venv .venv && .venv/bin/pip install -e 'backend[dev]'
```

Python 3.11 or later. `python-oracledb` runs in **thin mode** by default, so no Oracle Client is needed (database
12.1 or later). Use `--thick` (and `--lib-dir`) for Instant Client, for example for native network encryption.

The UI is prebuilt in `frontend/dist`, so the server needs no Node.js. Node 20+ is only needed to change the UI
(`make frontend`).

## Run

```bash
bash exacompare.sh start            # http://127.0.0.1:8050/
bash exacompare.sh start 8050 --demo
bash exacompare.sh status | stop | restart | log  [port]
```

`status`, `stop` and `start` look at the process that really listens on the port (from `/proc`), not only at the PID
file in `run/`: an ExaCompare started some other way (or whose PID file was lost) is found and can be stopped, and when
another program holds the port, its pid and command are shown. The script never stops a program that is not ExaCompare.

or in the foreground: `cd backend && ../.venv/bin/python -m app --open`, or `make sim` for demo data.

The browser opens the **login page** with one card per system:
- **Connect string:** `host:port/service`, a TNS alias, or a full descriptor. You can also paste `user@host:port/service` and it splits the user out.
- **User and password.**
- **Connect as:** Normal or SYSDBA.
- **Wallet / TNS_ADMIN folder:** optional, for wallets or TNS aliases. It is a folder on the machine running ExaCompare.

The password goes only to this local server and is held in memory while you are connected. It is never written to
disk, to the SQLite file, to the logs, or stored in the browser. Recent connections (without passwords) are offered as
a one-click list on each card. **Open demo data** loads synthetic EF and HD systems so you can try every page without a database.

By default the server listens on `127.0.0.1` only. From another machine, tunnel the port:
`ssh -N -L 8050:127.0.0.1:8050 you@server`, then open `http://127.0.0.1:8050/`.

### Network access

Any other bind address turns on **login and HTTPS**, the same rules as EasyOracleWorkloadCreation:

```bash
.venv/bin/python -m app set-login                 # asks for a password (10+ characters); user 'admin'
.venv/bin/python -m app set-login --user dba2     # more logins; run again to change a password
.venv/bin/python -m app logins | delete-login NAME
EXACOMPARE_HOST=0.0.0.0 bash exacompare.sh start  # https://<this host>:8050/
```

- Logins are ExaCompare logins, not database logins. They are created on the server only, stored as scrypt hashes in
  the SQLite file, and use the same `EXACOMPARE_DB` as the server. The server refuses to start on a network address
  until one exists.
- A sign-in gives an HttpOnly, SameSite=Strict session cookie (8 hours idle, 24 hours at most; a restart signs
  everyone out), and every change must carry the CSRF token. Five failed sign-ins from one address lock it out for a
  minute.
- HTTPS uses a self-signed certificate made once with `openssl` in `<data dir>/tls/` (the log prints its SHA-256
  fingerprint to check in the browser), or your own with `EXACOMPARE_TLS_CERT` and `EXACOMPARE_TLS_KEY`.
  `EXACOMPARE_TLS=off` is only for running behind a reverse proxy that terminates HTTPS.
- Database passwords are handled exactly as on loopback: in server memory only while connected.

Command-line options (all optional):

| Option | Environment | Default | Meaning |
|---|---|---|---|
| `--host` | `EXACOMPARE_HOST` | `127.0.0.1` | Bind address. Any non-loopback address turns on login and HTTPS (see Network access). |
| `--port` | `EXACOMPARE_PORT` | `8050` | Port. |
| | `EXACOMPARE_DB` | `~/.exacompare/exacompare.db` | SQLite file for saved connections and run history. |
| `--demo` | | off | Start with the demo source on both sides. |
| `--open` | | off | Open the browser once the server is up. |
| `--thick` | | off | Use Oracle Instant Client (thick mode). |
| `--lib-dir DIR` | | system path | Instant Client directory for `--thick`. |
| `--timeout SECONDS` | | `600` | `call_timeout` for every Oracle round trip. |
| `--pidfile FILE` | | | Written by `exacompare.sh`. |
| | `EXACOMPARE_AUTH` | off | `on` requires a login even on `127.0.0.1`. |
| | `EXACOMPARE_TLS` | `auto` | `auto` (HTTPS on a network address), `on`, or `off` (behind a proxy that adds HTTPS). |
| | `EXACOMPARE_TLS_CERT`, `EXACOMPARE_TLS_KEY` | self-signed | Your own certificate and key (PEM). |

At startup the log prints one banner line per target: user, DSN, mode, database and version, RAC instances, cells
and cell version, and the access level (`full`, `partial` or `none`).

## Privileges

Create the test user on **both** systems with [`sql/grants.sql`](sql/grants.sql). The short version:

| Needed for | Grant |
|---|---|
| Logging in, creating the test table | `CREATE SESSION`, `CREATE TABLE`, quota on the tablespace |
| Session statistics before and after each query | `SELECT` on `V_$MYSTAT`, `V_$STATNAME`, `V_$SESSTAT`, `V_$SESS_TIME_MODEL`, `V_$SESSION_EVENT` |
| The cursor's I/O columns and its plan | `SELECT` on `V_$SQL`, `V_$SESSION`, `V_$SQL_PLAN`, `V_$SQL_PLAN_STATISTICS_ALL` |
| Login card details and the init parameter comparison | `SELECT` on `GV_$INSTANCE`, `V_$CELL`, `V_$CELL_CONFIG`, `V_$PARAMETER` |
| All of the above at once | `SELECT_CATALOG_ROLE` or `SELECT ANY DICTIONARY` |
| Setup page: segment sizes per side | `SELECT` on `DBA_SEGMENTS` (without it, only tables the connected user owns are shown, from `USER_SEGMENTS`); `ALL_TABLES` and `ALL_INDEXES` need no grant |
| Setup page: a table in another schema | `CREATE ANY TABLE`, `CREATE ANY INDEX`, `DROP ANY TABLE`, `ANALYZE ANY` and quota for the owner, or run the script as that owner |
| Setup page: create the owner as a schema-only account (optional, 18c+) | `CREATE USER` |
| Flushing the buffer cache (optional) | `ALTER SYSTEM`. It affects every session on the instance: use it on test systems only. |

None of these views need the Diagnostics or Tuning Pack.

## How the measurement works

Each iteration runs in a **fresh session** (a new standalone connection, not from the pool), which runs your
`ALTER SESSION` statements and, if asked, the buffer cache flush. ExaCompare then takes four snapshots back to back;
the median of the three deltas is what the snapshot query itself costs in that session. The last of the four is the
"before" snapshot. A snapshot is one statement over `V$MYSTAT` + `V$STATNAME`, `V$SESS_TIME_MODEL` and
`V$SESSION_EVENT`, for this SID (non-idle events, plus `SQL*Net message from client` for fetch round trips). Your SQL then runs
(tagged `/* EXACMP:<run_id>:<iter> */`) and every row is fetched with your arraysize, or only the count, and the
elapsed time is measured around execute plus fetch. Then the "after" snapshot. The delta minus the snapshot cost is
what the query did; counters never go below zero. Still in the same session (so RAC is no problem), the tag finds the
cursor in `V$SQL` for its I/O columns
(`physical_read_bytes`, `io_cell_offload_eligible_bytes`, `io_interconnect_bytes`, `io_cell_uncompressed_bytes`,
`io_cell_offload_returned_bytes`) and `DBMS_XPLAN.DISPLAY_CURSOR(..., 'ALLSTATS LAST')` for the plan.

Limits:
- Session statistics cover the query coordinator's session. Parallel query slaves roll most counters up to it, but
  not all wait events.
- Each iteration's tag is different, so each iteration hard-parses once; parse statistics are shown apart.
- Plans have actual row counts only with `statistics_level = ALL` or the `GATHER_PLAN_STATISTICS` hint option.
- A buffer cache flush affects the whole instance, and only the instance the session runs on.
- Warm-up rounds are stored and shown, but left out of every median and comparison.

## Development

```bash
make test            # pytest (backend) + Vitest (frontend, including the "dist is fresh" check)
make dev-backend     # uvicorn --reload on :8050
make dev-frontend    # Vite on :5173, proxying /api to :8050
make frontend        # rebuild frontend/dist; commit it with the source change
```

Charts use Apache ECharts, bundled into `frontend/dist` (only the bar and line modules), so they work on machines with no internet access: there is nothing to switch for offline use.

See [CLAUDE.md](CLAUDE.md) for the project rules.
