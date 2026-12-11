import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { historyApi, RunFilter, RunRow, runsApi } from "../api/client";
import EChart, { useChartTheme } from "../components/EChart";
import { trendOption } from "../lib/charts";
import { fmtMs, fmtPct } from "../lib/format";
import { compareLinks, dayToUtc, sqlPreview } from "../lib/history";

const LIMIT = 500;

function phvText(r: RunRow): { text: string; differs: boolean } {
  const ef = r.sides.ef.plan_hash_values, hd = r.sides.hd.plan_hash_values;
  const all = [...new Set([...ef, ...hd])];
  const differs = ef.length > 0 && hd.length > 0 && (ef.join() !== hd.join() || all.length > 1);
  return { text: all.join(", ") || "—", differs };
}

function Trend({ queryId, onClose }: { queryId: number; onClose: () => void }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const theme = useChartTheme();
  const trend = useQuery({ queryKey: ["trend", queryId], queryFn: () => historyApi.trend(queryId) });
  const [name, setName] = useState<string | null>(null);
  const rename = useMutation({
    mutationFn: (n: string) => historyApi.nameQuery(queryId, n),
    onSuccess: () => {
      setName(null);
      qc.invalidateQueries({ queryKey: ["trend", queryId] });
      qc.invalidateQueries({ queryKey: ["queries"] });
      qc.invalidateQueries({ queryKey: ["history"] });
    },
  });
  const points = trend.data?.points ?? [];
  const option = useMemo(() => trendOption(points, theme), [points, theme]);
  const q = trend.data?.query;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Trend: {q?.name || `query ${queryId}`}</h2>
        <button className="link" onClick={onClose}>Close</button>
      </div>
      {q && (
        <div className="trend-meta">
          {name === null ? (
            <button className="link" onClick={() => setName(q.name ?? "")}>{q.name ? "Rename" : "Name this query"}</button>
          ) : (
            <form className="inline-form" onSubmit={(e) => { e.preventDefault(); rename.mutate(name); }}>
              <input autoFocus maxLength={80} value={name} placeholder="e.g. full scan of T_EXACMP" onChange={(e) => setName(e.target.value)} />
              <button className="primary" disabled={rename.isPending}>Save</button>
              <button type="button" className="link" onClick={() => setName(null)}>Cancel</button>
            </form>
          )}
          <pre className="sql-preview" title={q.sql_text}>{q.sql_text}</pre>
        </div>
      )}
      {trend.isPending && <p className="muted">Loading…</p>}
      {trend.error && <p className="error">{trend.error.message}</p>}
      {trend.data && points.length === 0 && <p className="muted">No measured iterations for this query yet.</p>}
      {points.length > 0 && (
        <>
          <EChart option={option} height={280} label="Median elapsed per run, EF and HD"
            onClick={(p) => points[p.dataIndex] && nav(`/runs/${points[p.dataIndex].run_id}`)} />
          <p className="muted small">
            One point per run of this SQL, each side's median elapsed time. Click a point to open the run. A change in
            the gap usually means a different plan, data or system: the tooltip shows the plan hash values.
          </p>
        </>
      )}
    </section>
  );
}

export default function History() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [queryId, setQueryId] = useState(params.get("query") ?? "");
  const [since, setSince] = useState(params.get("since") ?? "");
  const [until, setUntil] = useState(params.get("until") ?? "");
  const [demo, setDemo] = useState(params.get("demo") ?? "");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const trendId = Number(params.get("trend")) || null;

  const filter: RunFilter = {
    q: q.trim() || undefined, status: status || undefined, query_id: queryId ? Number(queryId) : undefined,
    since: dayToUtc(since), until: dayToUtc(until, true), demo: demo ? demo === "demo" : undefined, limit: LIMIT,
  };
  const runs = useQuery({
    queryKey: ["history", filter], queryFn: () => historyApi.runs(filter), placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data?.active != null ? 3000 : false),
  });
  const queries = useQuery({ queryKey: ["queries"], queryFn: historyApi.queries });
  const remove = useMutation({
    mutationFn: (id: number) => runsApi.remove(id),
    onSuccess: (_, id) => {
      setSelected((s) => { const n = new Set(s); n.delete(id); return n; });
      qc.invalidateQueries({ queryKey: ["history"] });
      qc.invalidateQueries({ queryKey: ["queries"] });
      qc.invalidateQueries({ queryKey: ["runs"] });
    },
  });

  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next, { replace: true });
  };
  const bind = (k: string, set: (v: string) => void) => (v: string) => { set(v); setParam(k, v); };
  const rows = runs.data?.runs ?? [];
  const chosen = rows.filter((r) => selected.has(r.id));
  const links = compareLinks(chosen);
  const toggle = (id: number) => setSelected((s) => {
    const n = new Set(s);
    if (n.has(id)) n.delete(id); else n.add(id);
    return n;
  });
  const allTicked = rows.length > 0 && rows.every((r) => selected.has(r.id));

  return (
    <section className="page">
      <h1>History</h1>
      <p className="muted">Every run with its parameters, statistics and plans. Tick runs to compare or export them.</p>

      <form className="card filters" onSubmit={(e) => e.preventDefault()}>
        <label className="grow">Search<input value={q} placeholder="SQL text, label or query name" onChange={(e) => bind("q", setQ)(e.target.value)} /></label>
        <label>Query
          <select value={queryId} onChange={(e) => bind("query", setQueryId)(e.target.value)}>
            <option value="">All</option>
            {queries.data?.queries.map((x) => (
              <option key={x.id} value={x.id}>{x.name || sqlPreview(x.sql_text, 50)} ({x.runs})</option>
            ))}
          </select>
        </label>
        <label>Status
          <select value={status} onChange={(e) => bind("status", setStatus)(e.target.value)}>
            <option value="">All</option>
            {["ok", "running", "failed", "cancelled", "interrupted"].map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label>From<input type="date" value={since} onChange={(e) => bind("since", setSince)(e.target.value)} /></label>
        <label>To<input type="date" value={until} onChange={(e) => bind("until", setUntil)(e.target.value)} /></label>
        <label>Data
          <select value={demo} onChange={(e) => bind("demo", setDemo)(e.target.value)}>
            <option value="">All</option><option value="real">Real systems</option><option value="demo">Demo</option>
          </select>
        </label>
      </form>

      {trendId && <Trend queryId={trendId} onClose={() => setParam("trend", "")} />}

      <section className="card">
        <div className="toolbar">
          <span className="muted">{rows.length}{rows.length === LIMIT ? "+" : ""} run{rows.length === 1 ? "" : "s"}
            {selected.size > 0 && <> · <b>{chosen.length} ticked</b></>}</span>
          {links.map((l) => <Link key={l.href} className="btn" to={l.href}>Compare {l.label}</Link>)}
          {chosen.length > 2 && <span className="muted small">Tick one or two runs to compare.</span>}
          {chosen.length > 0 && (
            <>
              <a className="btn" href={historyApi.zipUrl(chosen.map((r) => r.id))} download>Export zip ({chosen.length})</a>
              <button className="link" onClick={() => setSelected(new Set())}>Clear</button>
            </>
          )}
        </div>
        {runs.error && <p className="error">{runs.error.message}</p>}
        {runs.isPending ? <p className="muted">Loading…</p> : rows.length === 0 ? (
          <p className="muted">No runs match. {params.toString() ? "Clear the filters, or s" : "S"}tart one on the <Link to="/run">Run</Link> page.</p>
        ) : (
          <div className="table-scroll">
            <table className="grid history">
              <thead>
                <tr>
                  <th><input type="checkbox" aria-label="Tick all" checked={allTicked}
                    onChange={() => setSelected(allTicked ? new Set() : new Set(rows.map((r) => r.id)))} /></th>
                  <th>#</th><th>When</th><th>Status</th><th>Query</th>
                  <th className="num ef-text">EF median</th><th className="num hd-text">HD median</th>
                  <th className="num">HD vs EF</th><th className="num">n</th><th>Plan hash</th><th />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const phv = phvText(r);
                  return (
                    <tr key={r.id} className={selected.has(r.id) ? "ticked" : ""}>
                      <td><input type="checkbox" aria-label={`Tick run ${r.id}`} checked={selected.has(r.id)} onChange={() => toggle(r.id)} /></td>
                      <td><Link to={`/runs/${r.id}`}>{r.id}</Link></td>
                      <td className="nowrap">{new Date(r.created_at).toLocaleString()}</td>
                      <td className="nowrap"><span className={`st ${r.status}`}>{r.status}</span>{r.demo && <span className="pill demo small-pill">demo</span>}</td>
                      <td className="sql-cell" title={r.sql_text}>
                        {r.query_name && <b>{r.query_name} · </b>}{r.label && <i>{r.label} · </i>}{sqlPreview(r.sql_text)}
                      </td>
                      <td className="num">{fmtMs(r.sides.ef.median_ms)}</td>
                      <td className="num">{fmtMs(r.sides.hd.median_ms)}</td>
                      <td className={`num ${r.hd_vs_ef_pct == null ? "" : r.hd_vs_ef_pct > 0 ? "worse" : "better"}`}>{fmtPct(r.hd_vs_ef_pct)}</td>
                      <td className="num">{r.sides.ef.n}+{r.sides.hd.n}</td>
                      <td className={phv.differs ? "warn-text" : "muted"} title={phv.differs ? "The plans differ between or within the sides" : ""}>
                        {phv.differs ? "⚠ " : ""}{phv.text}
                      </td>
                      <td className="nowrap"><span className="row-actions">
                        <button className="link" onClick={() => setParam("trend", String(r.query_id))}>Trend</button>
                        <a href={historyApi.csvUrl(r.id)} download>CSV</a>
                        <button className="link danger" disabled={r.status === "running" || remove.isPending}
                          onClick={() => { if (window.confirm(`Delete run ${r.id} and all its data?`)) remove.mutate(r.id); }}>Delete</button>
                      </span></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </section>
  );
}
