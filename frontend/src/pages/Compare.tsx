import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { compareApi, Comparison, Kpi, Plan, runsApi, SideRef, Target } from "../api/client";
import EChart, { useChartTheme } from "../components/EChart";
import StatTable from "../components/StatTable";
import { elapsedOption, ioOption, latencyOption, timeOption, waitsOption } from "../lib/charts";
import { fmtBytes, fmtMs, fmtNum, fmtPct } from "../lib/format";

function parseSide(v: string | null): SideRef | null {
  const m = /^(\d+):(ef|hd)$/.exec(v ?? "");
  return m ? { run: Number(m[1]), target: m[2] as Target } : null;
}

export function fmtKpi(unit: Kpi["unit"], v: number | null): string {
  if (v == null) return "—";
  if (unit === "ms") return fmtMs(v);
  if (unit === "bytes") return fmtBytes(v);
  if (unit === "pct") return `${v.toFixed(1)}%`;
  return fmtNum(v);
}

/** Is B better or worse than A on this KPI? Drives the colour of the difference only. */
export function verdict(k: Kpi): "better" | "worse" | "" {
  if (k.diff_pct == null || k.better === "neutral" || Math.abs(k.diff_pct) < 5) return "";
  const up = k.diff_pct > 0;
  return (k.better === "lower") === up ? "worse" : "better";
}

function SidePicker({ label, value, runs, onChange }: {
  label: string; value: SideRef | null; runs: { id: number; text: string }[]; onChange: (s: SideRef) => void;
}) {
  return (
    <label>
      {label}
      <span className="picker">
        <select value={value?.run ?? ""} onChange={(e) => onChange({ run: Number(e.target.value), target: value?.target ?? "ef" })}>
          {!value && <option value="">choose a run</option>}
          {runs.map((r) => <option key={r.id} value={r.id}>{r.text}</option>)}
        </select>
        <select value={value?.target ?? "ef"} onChange={(e) => value && onChange({ ...value, target: e.target.value as Target })}>
          <option value="ef">EF</option>
          <option value="hd">HD</option>
        </select>
      </span>
    </label>
  );
}

function Plans({ c }: { c: Comparison }) {
  const [pa, setPa] = useState(0);
  const [pb, setPb] = useState(0);
  const col = (side: "a" | "b", plans: Plan[], idx: number, set: (i: number) => void) => {
    const s = c[side];
    const p = plans[Math.min(idx, plans.length - 1)];
    return (
      <div className={`plan-col ${s.target}`}>
        <div className="plan-head">
          <b>{s.name}</b>
          {plans.length > 1 ? (
            <select value={idx} onChange={(e) => set(Number(e.target.value))}>
              {plans.map((x, i) => <option key={x.plan_hash_value} value={i}>plan {x.plan_hash_value}</option>)}
            </select>
          ) : p ? <span className="muted small">plan hash {p.plan_hash_value} · {p.format}</span> : null}
        </div>
        <pre className="plan">{p ? p.plan_text : "No plan captured (no access to DBMS_XPLAN / V$SQL_PLAN, or the cursor aged out)."}</pre>
      </div>
    );
  };
  return (
    <div className="plans2">
      {col("a", c.a.plans, pa, setPa)}
      {col("b", c.b.plans, pb, setPb)}
    </div>
  );
}

export default function Compare() {
  const [params, setParams] = useSearchParams();
  const runs = useQuery({ queryKey: ["runs"], queryFn: runsApi.list });
  const okRuns = (runs.data?.runs ?? []).filter((r) => r.status === "ok" || r.status === "cancelled");
  const runParam = Number(params.get("run")) || null;
  const fallback = runParam ?? okRuns[0]?.id ?? null;
  const a = parseSide(params.get("a")) ?? (fallback ? { run: fallback, target: "ef" as Target } : null);
  const b = parseSide(params.get("b")) ?? (fallback ? { run: fallback, target: "hd" as Target } : null);
  const enabled = !!a && !!b;
  const cmp = useQuery({ queryKey: ["compare", a, b], queryFn: () => compareApi.get(a!, b!), enabled });
  const stats = useQuery({ queryKey: ["compare-stats", a, b], queryFn: () => compareApi.stats(a!, b!), enabled });
  const theme = useChartTheme();
  const c = cmp.data;
  const charts = useMemo(() => (c ? {
    elapsed: elapsedOption(c, theme), time: timeOption(c, theme), waits: waitsOption(c, theme),
    io: ioOption(c, theme), latency: latencyOption(c, theme),
  } : null), [c, theme]);

  const pick = (k: "a" | "b") => (s: SideRef) => {
    const next = new URLSearchParams();
    next.set("a", `${(k === "a" ? s : a!).run}:${(k === "a" ? s : a!).target}`);
    next.set("b", `${(k === "b" ? s : b!).run}:${(k === "b" ? s : b!).target}`);
    setParams(next, { replace: true });
  };
  const runOptions = okRuns.map((r) => ({ id: r.id, text: `#${r.id} ${r.label ? r.label + " · " : ""}${r.sql_text.slice(0, 60)}` }));

  if (runs.isSuccess && !okRuns.length)
    return (
      <section className="page">
        <h1>Compare</h1>
        <p className="muted">No finished runs yet. <Link to="/run">Run a test</Link> first.</p>
      </section>
    );

  return (
    <section className="page">
      <h1>Compare</h1>
      <div className="card pickers">
        <SidePicker label="A" value={a} runs={runOptions} onChange={pick("a")} />
        <span className="vs">vs</span>
        <SidePicker label="B" value={b} runs={runOptions} onChange={pick("b")} />
      </div>
      {cmp.isError && <p className="error">{cmp.error.message}</p>}
      {c && charts && (
        <>
          {!c.same_sql && <p className="warn-box">A and B ran different SQL. The comparison is still shown, but it compares different work.</p>}
          {c.a.iterations === 0 || c.b.iterations === 0 ? (
            <p className="warn-box">One side has no successful measured iteration.</p>
          ) : null}

          <section className="card findings">
            <h2>Findings</h2>
            <ul>
              {c.findings.map((f) => (
                <li key={f.rule + f.title} className={`finding ${f.severity}`}>
                  <b>{f.title}</b>
                  <span>{f.detail}</span>
                </li>
              ))}
            </ul>
          </section>

          <div className="kpi-grid">
            {c.kpis.filter((k) => !!k.a || !!k.b).map((k) => (
              <div key={k.key} className="kpi2">
                <div className="kpi-label">{k.label}</div>
                <div className="kpi-pair">
                  <span className={`side-val ${c.a.target}`}>{fmtKpi(k.unit, k.a)}</span>
                  <span className={`side-val ${c.b.target} ${c.a.target === c.b.target ? "alt" : ""}`}>{fmtKpi(k.unit, k.b)}</span>
                </div>
                <div className={`kpi-diff ${verdict(k)}`}>{k.unit === "pct" ? "" : fmtPct(k.diff_pct)}</div>
              </div>
            ))}
          </div>
          <p className="muted small legend-line">
            <span className={`side-val ${c.a.target}`}>{c.a.name}</span> vs{" "}
            <span className={`side-val ${c.b.target} ${c.a.target === c.b.target ? "alt" : ""}`}>{c.b.name}</span>, medians of{" "}
            {c.a.iterations} and {c.b.iterations} measured iterations; the difference is B relative to A.
          </p>

          <div className="charts2">
            <section className="card"><h2>Elapsed per iteration</h2><EChart option={charts.elapsed} label="Elapsed time per iteration" /></section>
            <section className="card"><h2>Where the time goes</h2><EChart option={charts.time} height={200} label="DB CPU, DB waits and client time per side" /></section>
            <section className="card"><h2>Wait events</h2><EChart option={charts.waits} height={220} label="Wait event time per side" /></section>
            <section className="card"><h2>Read latency</h2><EChart option={charts.latency} label="Average read latency per I/O type" /></section>
            <section className="card wide"><h2>I/O and offload</h2><EChart option={charts.io} label="Bytes read, offloaded, returned and saved" /></section>
          </div>

          <section className="card">
            <h2>Execution plans</h2>
            {c.plan_hash_differs && (
              <p className="warn-box">
                Plan hash values differ: {c.a.name} {c.plan_hash_values.a.join(", ") || "—"} vs {c.b.name} {c.plan_hash_values.b.join(", ") || "—"}.
              </p>
            )}
            <Plans c={c} />
          </section>

          <section className="card">
            <h2>All statistics</h2>
            {stats.data && (
              <StatTable rows={stats.data.rows} nameA={c.a.name} nameB={c.b.name} classA={`th-${c.a.target}`} classB={`th-${c.b.target}`} />
            )}
          </section>
        </>
      )}
    </section>
  );
}
