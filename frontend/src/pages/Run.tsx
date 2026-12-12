import { useMutation, useQuery } from "@tanstack/react-query";
import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bind, RunRequest, runsApi, setupApi, Status } from "../api/client";
import { examples, LEGACY_DEFAULT_SQL, testTable } from "../lib/testTable";

const DRAFT_KEY = "exacompare.runDraft";
const DEFAULT: RunRequest = {
  sql: "",                       // filled from the test table (see testTable)
  binds: [],
  alter_session: [],
  iterations: 5,
  warmups: 1,
  count_only: false,
  arraysize: 500,
  flush_cache: false,
  gather_stats: false,
  label: null,
};

function loadDraft(): RunRequest {
  try {
    const d = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? "null");
    const r = d ? { ...DEFAULT, ...d } : DEFAULT;
    return r.sql.trim() === LEGACY_DEFAULT_SQL ? { ...r, sql: "" } : r;
  } catch {
    return DEFAULT;
  }
}

export default function Run({ status }: { status: Status }) {
  const nav = useNavigate();
  const [req, setReq] = useState<RunRequest>(loadDraft);
  const [alter, setAlter] = useState(req.alter_session.join("\n"));
  const recent = useQuery({ queryKey: ["runs"], queryFn: runsApi.list });
  const jobs = useQuery({ queryKey: ["setup-jobs"], queryFn: setupApi.jobs });
  const table = testTable(jobs.data?.jobs, status);
  const ex = examples(table);
  useEffect(() => {
    // no draft yet: start from a full scan of the test table in the right schema
    if (!req.sql.trim() && !jobs.isPending) setReq((r) => (r.sql.trim() ? r : { ...r, sql: ex.scan }));
  }, [jobs.isPending, ex.scan]);   // eslint-disable-line react-hooks/exhaustive-deps
  const canFlush = (["ef", "hd"] as const).every((t) => status.targets[t].info?.access.alter_system);
  const start = useMutation({
    mutationFn: (b: RunRequest) => runsApi.start(b),
    onSuccess: ({ id }) => nav(`/runs/${id}`),
  });

  const set = <K extends keyof RunRequest>(k: K, v: RunRequest[K]) => setReq((r) => ({ ...r, [k]: v }));
  const setBind = (i: number, patch: Partial<Bind>) =>
    set("binds", req.binds.map((b, j) => (j === i ? { ...b, ...patch } : b)));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const body = { ...req, alter_session: alter.split("\n").map((s) => s.trim()).filter(Boolean) };
    localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...body, label: null }));   // SQL and options only
    start.mutate(body);
  };
  const busy = recent.data?.active != null;

  return (
    <section className="page">
      <h1>Run a test</h1>
      <p className="muted">
        The same query runs on EF and HD in alternating order, each iteration in a fresh session, with session
        statistics captured right before and after it.
      </p>
      <form className="card run-form" onSubmit={submit}>
        <label>
          <span className="label-row">
            SQL query (SELECT or WITH)
            <span className="examples">
              Examples on {table}:{" "}
              <button type="button" className="link" onClick={() => setReq((r) => ({ ...r, sql: ex.scan, binds: [] }))}>full scan</button>
              {" · "}
              <button type="button" className="link" onClick={() => setReq((r) => ({ ...r, sql: ex.index, binds: [{ name: "b1", type: "number", value: "4242" }] }))}>index lookup</button>
            </span>
          </span>
          <textarea className="sql" rows={8} value={req.sql} onChange={(e) => set("sql", e.target.value)} spellCheck={false} required />
        </label>

        <div className="binds">
          <div className="binds-head">
            <span className="label">Binds</span>
            <button type="button" className="link" onClick={() => set("binds", [...req.binds, { name: `b${req.binds.length + 1}`, type: "string", value: "" }])}>
              + add bind
            </button>
          </div>
          {req.binds.map((b, i) => (
            <div className="bind-row" key={i}>
              <span className="muted">:</span>
              <input aria-label="Bind name" value={b.name} onChange={(e) => setBind(i, { name: e.target.value })} />
              <select aria-label="Bind type" value={b.type} onChange={(e) => setBind(i, { type: e.target.value as Bind["type"] })}>
                <option value="string">string</option>
                <option value="number">number</option>
              </select>
              <input aria-label="Bind value" value={b.value} onChange={(e) => setBind(i, { value: e.target.value })} placeholder="value (empty = NULL)" />
              <button type="button" className="ghost" onClick={() => set("binds", req.binds.filter((_, j) => j !== i))} aria-label="Remove bind">
                ×
              </button>
            </div>
          ))}
        </div>

        <label>
          ALTER SESSION before each iteration (one per line)
          <textarea rows={2} value={alter} onChange={(e) => setAlter(e.target.value)} spellCheck={false}
            placeholder="ALTER SESSION SET cell_offload_processing = TRUE" />
        </label>

        <div className="opts">
          <label>
            Iterations per side
            <input type="number" min={1} max={200} value={req.iterations} onChange={(e) => set("iterations", Number(e.target.value))} />
          </label>
          <label>
            Warm-up rounds (discarded)
            <input type="number" min={0} max={20} value={req.warmups} onChange={(e) => set("warmups", Number(e.target.value))} />
          </label>
          <label>
            Arraysize
            <input type="number" min={1} max={100000} value={req.arraysize} onChange={(e) => set("arraysize", Number(e.target.value))} />
          </label>
          <label>
            Rows
            <select value={req.count_only ? "count" : "all"} onChange={(e) => set("count_only", e.target.value === "count")}>
              <option value="all">Fetch every row</option>
              <option value="count">Wrap in SELECT COUNT(*)</option>
            </select>
          </label>
          <label>
            Label (optional)
            <input value={req.label ?? ""} onChange={(e) => set("label", e.target.value || null)} />
          </label>
        </div>
        <label className="check">
          <input type="checkbox" checked={req.gather_stats} onChange={(e) => set("gather_stats", e.target.checked)} />
          Add the GATHER_PLAN_STATISTICS hint (actual rows in the plans when statistics_level is not ALL)
        </label>
        <label className={`check ${canFlush ? "" : "disabled"}`}>
          <input type="checkbox" disabled={!canFlush} checked={req.flush_cache && canFlush} onChange={(e) => set("flush_cache", e.target.checked)} />
          Flush the buffer cache before each iteration
          {!canFlush && <span className="muted"> (needs ALTER SYSTEM on both sides)</span>}
        </label>
        {req.flush_cache && canFlush && (
          <p className="warn-box">
            ALTER SYSTEM FLUSH BUFFER_CACHE empties the cache of the whole instance, for every session. Use it on test systems only.
          </p>
        )}
        {start.error && <p className="error">{start.error.message}</p>}
        <div className="actions">
          <button type="submit" className="primary" disabled={start.isPending || busy}>
            {busy ? "Another run is in progress" : start.isPending ? "Starting…" : `Run ${req.warmups + req.iterations} rounds`}
          </button>
          {busy && <Link to={`/runs/${recent.data!.active}`}>Go to the running test</Link>}
        </div>
      </form>

      {(recent.data?.runs.length ?? 0) > 0 && (
        <section className="card">
          <h2>Recent runs</h2>
          <table className="grid">
            <thead>
              <tr>
                <th>#</th><th>When</th><th>Status</th><th>Query</th><th className="num">Iterations</th>
              </tr>
            </thead>
            <tbody>
              {recent.data!.runs.slice(0, 10).map((r) => (
                <tr key={r.id}>
                  <td><Link to={`/runs/${r.id}`}>{r.id}</Link></td>
                  <td>{new Date(r.created_at).toLocaleString()}</td>
                  <td><span className={`st ${r.status}`}>{r.status}</span></td>
                  <td className="sql-cell" title={r.sql_text}>{r.label ? <b>{r.label} · </b> : null}{r.sql_text}</td>
                  <td className="num">{r.params.iterations} × 2</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </section>
  );
}
