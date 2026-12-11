import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { Iteration, runsApi, Target, TARGETS } from "../api/client";
import { useRunStream } from "../hooks/useRunStream";
import { fmtBytes, fmtMs, fmtNum, fmtPct, pctDiff } from "../lib/format";
import { median, mergeIterations } from "../lib/runEvents";
import { SIDE_LONG, SIDE_NAME } from "../lib/theme";

function sideStats(its: Iteration[], t: Target) {
  const ok = its.filter((i) => i.target === t && !i.warmup && i.status === "ok" && i.elapsed_ms != null);
  const ms = ok.map((i) => i.elapsed_ms!);
  return { n: ok.length, median: median(ms), min: ms.length ? Math.min(...ms) : null, max: ms.length ? Math.max(...ms) : null };
}

export default function RunDetail() {
  const id = Number(useParams().id);
  const run = useQuery({ queryKey: ["run", id], queryFn: () => runsApi.get(id) });
  const running = run.data?.status === "running";
  const events = useRunStream(id, running);
  const cancel = useMutation({ mutationFn: () => runsApi.cancel(id) });

  if (run.isPending) return <p className="muted">Loading…</p>;
  if (run.isError) return <p className="error">{run.error.message}</p>;
  const r = run.data;
  const its = mergeIterations(r.iterations, events);
  const total = (r.params.warmups + r.params.iterations) * 2;
  const done = its.filter((i) => i.status !== "running").length;
  const finished = events.find((e) => e.type === "run_finished");
  const status = finished && finished.type === "run_finished" ? finished.status : r.status;
  const ef = sideStats(its, "ef");
  const hd = sideStats(its, "hd");
  const diff = pctDiff(ef.median, hd.median);
  const phv = (t: Target) => [...new Set(its.filter((i) => i.target === t && i.plan_hash_value != null).map((i) => i.plan_hash_value))];

  return (
    <section className="page">
      <div className="title-row">
        <h1>
          Run {r.id}
          {r.label ? ` · ${r.label}` : ""}
        </h1>
        <span className={`st ${status}`}>{status}</span>
        {status === "running" && (
          <button onClick={() => cancel.mutate()} disabled={cancel.isPending}>
            {cancel.isPending ? "Cancelling…" : "Cancel"}
          </button>
        )}
        {status === "ok" && <Link className="button-link" to={`/compare?run=${r.id}`}>Compare EF vs HD →</Link>}
      </div>
      <pre className="sql-box">{r.sql_text}</pre>
      <p className="muted small">
        {r.params.iterations} iterations per side after {r.params.warmups} warm-up round(s) ·{" "}
        {r.params.count_only ? "wrapped in COUNT(*)" : `fetch all rows, arraysize ${r.params.arraysize}`}
        {r.params.flush_cache ? " · buffer cache flushed before each" : ""}
        {r.params.gather_stats ? " · GATHER_PLAN_STATISTICS" : ""}
        {r.params.binds.length ? ` · binds ${r.params.binds.map((b) => `:${b.name}=${b.value}`).join(", ")}` : ""}
        {r.demo ? " · demo data" : ""}
      </p>
      {r.error && <p className="error">{r.error}</p>}

      <div className="progress" aria-label="Progress">
        <div style={{ width: `${(done / total) * 100}%` }} />
        <span>
          {done} / {total} iterations
        </span>
      </div>

      <div className="kpis">
        {([["ef", ef], ["hd", hd]] as const).map(([t, s]) => (
          <div key={t} className={`kpi ${t}`}>
            <div className="kpi-label">{SIDE_LONG[t]} · median elapsed</div>
            <div className="kpi-value">{fmtMs(s.median)}</div>
            <div className="muted small">
              {s.n} measured · min {fmtMs(s.min)} · max {fmtMs(s.max)}
            </div>
          </div>
        ))}
        <div className="kpi">
          <div className="kpi-label">HD vs EF</div>
          <div className="kpi-value">{fmtPct(diff)}</div>
          <div className="muted small">
            {diff == null ? "waiting for measured iterations" : diff > 0 ? `HD takes ${(1 + diff / 100).toFixed(2)}× as long` : `HD is faster`}
          </div>
        </div>
      </div>
      {TARGETS.some((t) => phv(t).length > 1) || (phv("ef").length && phv("hd").length && phv("ef")[0] !== phv("hd")[0]) ? (
        <p className="warn-box">
          Plan hash values differ: EF {phv("ef").join(", ") || "—"} · HD {phv("hd").join(", ") || "—"}. The two sides are not
          running the same plan.
        </p>
      ) : null}

      <section className="card">
        <h2>Iterations</h2>
        <div className="table-wrap">
          <table className="grid">
            <thead>
              <tr>
                <th className="num">#</th><th>Side</th><th></th><th>Status</th><th className="num">Elapsed</th>
                <th className="num">Rows</th><th className="num">Consistent gets</th><th className="num">Physical reads</th>
                <th className="num">Offload eligible</th><th>SQL_ID</th><th className="num">Plan hash</th>
              </tr>
            </thead>
            <tbody>
              {its.map((i) => (
                <tr key={i.seq} className={i.warmup ? "dim" : ""}>
                  <td className="num">{i.seq}</td>
                  <td><span className={`side ${i.target}`}>{SIDE_NAME[i.target]}</span></td>
                  <td className="muted small">{i.warmup ? "warm-up" : ""}</td>
                  <td>
                    <span className={`st ${i.status}`}>{i.status}</span>
                    {i.error && <div className="error small">{i.error}</div>}
                  </td>
                  <td className="num">{fmtMs(i.elapsed_ms)}</td>
                  <td className="num">{fmtNum(i.rows)}</td>
                  <td className="num">{i.stats ? fmtNum(i.stats["consistent gets"]) : ""}</td>
                  <td className="num">{i.stats ? fmtNum(i.stats["physical reads"]) : ""}</td>
                  <td className="num">{i.stats ? fmtBytes(i.stats["cell physical IO bytes eligible for predicate offload"]) : ""}</td>
                  <td className="mono">{i.sql_id ?? ""}</td>
                  <td className="num mono">{i.plan_hash_value ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </section>
  );
}
