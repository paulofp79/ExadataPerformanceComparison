-- ExaCompare SQLite schema. Idempotent: every statement is IF NOT EXISTS.
-- No table holds a password, ever. Saved connections keep everything else.

CREATE TABLE IF NOT EXISTS saved_connections (
  id              INTEGER PRIMARY KEY,
  target          TEXT NOT NULL CHECK (target IN ('ef', 'hd')),
  label           TEXT,
  dsn             TEXT NOT NULL,
  username        TEXT NOT NULL,
  sysdba          INTEGER NOT NULL DEFAULT 0,
  config_dir      TEXT,
  wallet_location TEXT,
  last_used       TEXT NOT NULL,
  UNIQUE (target, dsn, username, sysdba)
);

-- One row per distinct SQL text (normalised), to group runs for the trend chart.
CREATE TABLE IF NOT EXISTS queries (
  id         INTEGER PRIMARY KEY,
  sql_hash   TEXT NOT NULL UNIQUE,
  sql_text   TEXT NOT NULL,
  name       TEXT,
  first_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
  id           INTEGER PRIMARY KEY,
  query_id     INTEGER REFERENCES queries(id),
  created_at   TEXT NOT NULL,
  finished_at  TEXT,
  status       TEXT NOT NULL,           -- running | ok | failed | cancelled | interrupted
  label        TEXT,
  demo         INTEGER NOT NULL DEFAULT 0,
  params_json  TEXT NOT NULL,           -- binds, ALTER SESSION, iterations, warm-ups, fetch mode, arraysize, flush
  targets_json TEXT NOT NULL,           -- probe result per side at run time
  error        TEXT
);
CREATE INDEX IF NOT EXISTS runs_query ON runs(query_id, created_at);

CREATE TABLE IF NOT EXISTS iterations (
  id              INTEGER PRIMARY KEY,
  run_id          INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  seq             INTEGER NOT NULL,
  target          TEXT NOT NULL CHECK (target IN ('ef', 'hd')),
  warmup          INTEGER NOT NULL DEFAULT 0,
  started_at      TEXT NOT NULL,
  elapsed_ms      REAL,
  rows            INTEGER,
  sql_id          TEXT,
  child_number    INTEGER,
  plan_hash_value INTEGER,
  status          TEXT NOT NULL,        -- running | ok | failed
  error           TEXT,
  UNIQUE (run_id, seq)
);

-- Long format: one row per non-zero delta. kind: stat | time | event_waits | event_us | sqlio
CREATE TABLE IF NOT EXISTS iteration_values (
  iteration_id INTEGER NOT NULL REFERENCES iterations(id) ON DELETE CASCADE,
  kind         TEXT NOT NULL,
  name         TEXT NOT NULL,
  value        REAL NOT NULL,
  PRIMARY KEY (iteration_id, kind, name)
) WITHOUT ROWID;

-- What the snapshot queries cost in that session; subtracted from every delta.
CREATE TABLE IF NOT EXISTS calibrations (
  iteration_id INTEGER NOT NULL REFERENCES iterations(id) ON DELETE CASCADE,
  kind         TEXT NOT NULL,
  name         TEXT NOT NULL,
  value        REAL NOT NULL,
  PRIMARY KEY (iteration_id, kind, name)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS plans (
  run_id          INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  target          TEXT NOT NULL,
  plan_hash_value INTEGER NOT NULL,
  child_number    INTEGER,
  format          TEXT NOT NULL,
  plan_text       TEXT NOT NULL,
  PRIMARY KEY (run_id, target, plan_hash_value)
);

CREATE TABLE IF NOT EXISTS setup_jobs (
  id           INTEGER PRIMARY KEY,
  created_at   TEXT NOT NULL,
  finished_at  TEXT,
  targets      TEXT NOT NULL,           -- ef | hd | both
  options_json TEXT NOT NULL,
  ddl          TEXT NOT NULL,
  status       TEXT NOT NULL,
  result_json  TEXT,
  error        TEXT
);

-- Replay buffer for SSE clients that reconnect. owner: 'run:<id>' or 'job:<id>'
CREATE TABLE IF NOT EXISTS job_events (
  owner        TEXT NOT NULL,
  seq          INTEGER NOT NULL,
  ts           TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  PRIMARY KEY (owner, seq)
) WITHOUT ROWID;

-- Logins for network access (python -m app set-login). scrypt hashes of ExaCompare logins, never a
-- database password. Schema version 2.
CREATE TABLE IF NOT EXISTS logins (
  username   TEXT PRIMARY KEY,
  pw_hash    TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
