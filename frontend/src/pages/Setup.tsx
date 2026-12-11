import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { SegmentInfo, setupApi, SetupOptions, Status, Target, TARGETS } from "../api/client";
import { useEventStream } from "../hooks/useEventStream";
import { fmtBytes, fmtMs, fmtNum } from "../lib/format";
import { sameTable, SetupEvent, statementStates } from "../lib/setup";
import { SIDE_LONG, SIDE_NAME } from "../lib/theme";

const COMPRESSION: [SetupOptions["compression"], string][] = [
  ["none", "None"], ["oltp", "OLTP (ROW STORE COMPRESS ADVANCED)"], ["query_low", "HCC QUERY LOW"],
  ["query_high", "HCC QUERY HIGH"], ["archive_low", "HCC ARCHIVE LOW"], ["archive_high", "HCC ARCHIVE HIGH"],
];

function Segments({ info, side }: { info: SegmentInfo | null | undefined; side: Target }) {
  if (!info) return <p className="muted small">No segment information.</p>;
  if (!info.exists) return <p className="muted small">{info.owner}.{info.table} does not exist on {SIDE_NAME[side]}.</p>;
  return (
    <div>
      <table className="grid">
        <thead><tr><th>Segment</th><th>Type</th><th className="num">Size</th><th className="num">Blocks</th></tr></thead>
        <tbody>
          {info.segments.map((s) => (
            <tr key={s.name + s.type}><td className="mono">{s.name}</td><td>{s.type}</td><td className="num">{fmtBytes(s.bytes)}</td><td className="num">{fmtNum(s.blocks)}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        Rows (stats): {info.num_rows == null ? "not analysed" : fmtNum(info.num_rows)} · compression{" "}
        {info.compress_for ?? info.compression ?? "?"} · CELL_FLASH_CACHE {info.cell_flash_cache ?? "?"}
      </p>
    </div>
  );
}

export default function Setup({ status }: { status: Status }) {
  const qc = useQueryClient();
  const [opts, setOpts] = useState<SetupOptions>({
    owner: status.targets.ef.info?.user ?? "EXACMP", create_owner: false, drop_existing: true, tablespace: "USERS",
    table: "T_EXACMP", rows: 10_000_000, row_size: 200, compression: "none", cell_flash_cache: "DEFAULT", parallel: 8,
    index_c1: true, gather_stats: true,
  });
  const [ddl, setDdl] = useState("");
  const [edited, setEdited] = useState(false);
  const [targets, setTargets] = useState<"ef" | "hd" | "both">("both");
  const [jobId, setJobId] = useState<number | null>(null);
  const jobs = useQuery({ queryKey: ["setup-jobs"], queryFn: setupApi.jobs });
  const gen = useMutation({ mutationFn: setupApi.ddl, onSuccess: (r) => { setDdl(r.ddl); setEdited(false); } });

  useEffect(() => {
    if (!edited) gen.mutate(opts);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opts]);
  useEffect(() => {
    if (jobId == null && jobs.data?.jobs.length) setJobId(jobs.data.active ?? jobs.data.jobs[0].id);
  }, [jobs.data, jobId]);

  const job = useQuery({ queryKey: ["setup-job", jobId], queryFn: () => setupApi.job(jobId!), enabled: jobId != null });
  const running = job.data?.status === "running";
  const events = useEventStream<SetupEvent>(`/api/setup/jobs/${jobId}/events`, running && jobId != null,
    ["job_started", "statement", "side_finished", "job_finished"], "job_finished", () => {
      qc.invalidateQueries({ queryKey: ["setup-job", jobId] });
      qc.invalidateQueries({ queryKey: ["setup-jobs"] });
      qc.invalidateQueries({ queryKey: ["segments"] });
    });
  const start = useMutation({
    mutationFn: () => setupApi.start({ targets, ddl, owner: opts.owner, table: opts.table, options: opts }),
    onSuccess: ({ id }) => { setJobId(id); qc.invalidateQueries({ queryKey: ["setup-job", id] }); qc.invalidateQueries({ queryKey: ["setup-jobs"] }); },
  });
  const cancel = useMutation({ mutationFn: () => setupApi.cancel(jobId!) });
  const segs = useQuery({ queryKey: ["segments", opts.owner, opts.table], queryFn: () => setupApi.segments(opts.owner, opts.table) });

  const set = <K extends keyof SetupOptions>(k: K, v: SetupOptions[K]) => setOpts((o) => ({ ...o, [k]: v }));
  const live = statementStates(events);
  const result = job.data?.result;
  const check = sameTable(segs.data?.segments.ef, segs.data?.segments.hd);

  return (
    <section className="page">
      <h1>Setup: the test table</h1>
      <p className="muted">Generate the DDL, edit it if you like, and run the same script on both systems so they hold the same data.</p>
      <div className="setup-grid">
        <form className="card" onSubmit={(e) => e.preventDefault()}>
          <h2>Options</h2>
          <div className="row2">
            <label>Owner (schema)<input value={opts.owner} onChange={(e) => set("owner", e.target.value.toUpperCase())} /></label>
            <label>Table<input value={opts.table} onChange={(e) => set("table", e.target.value.toUpperCase())} /></label>
          </div>
          <label className="check"><input type="checkbox" checked={opts.create_owner} onChange={(e) => set("create_owner", e.target.checked)} />
            <span>Create the owner as a schema-only account (no password; needs CREATE USER, 18c+)</span></label>
          <div className="row2">
            <label>Tablespace<input value={opts.tablespace} onChange={(e) => set("tablespace", e.target.value.toUpperCase())} /></label>
            <label>Rows<input type="number" min={1000} step={1000} value={opts.rows} onChange={(e) => set("rows", Number(e.target.value))} /></label>
          </div>
          <div className="row2">
            <label>Row padding (bytes)<input type="number" min={10} max={4000} value={opts.row_size} onChange={(e) => set("row_size", Number(e.target.value))} /></label>
            <label>Load parallel degree<input type="number" min={1} max={256} value={opts.parallel} onChange={(e) => set("parallel", Number(e.target.value))} /></label>
          </div>
          <div className="row2">
            <label>Compression
              <select value={opts.compression} onChange={(e) => set("compression", e.target.value as SetupOptions["compression"])}>
                {COMPRESSION.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <label>CELL_FLASH_CACHE
              <select value={opts.cell_flash_cache} onChange={(e) => set("cell_flash_cache", e.target.value as SetupOptions["cell_flash_cache"])}>
                <option>DEFAULT</option><option>KEEP</option><option>NONE</option>
              </select>
            </label>
          </div>
          <label className="check"><input type="checkbox" checked={opts.index_c1} onChange={(e) => set("index_c1", e.target.checked)} />
            <span>Index on C1 (for single-block, index-driven tests: <code>WHERE c1 = :b1</code>)</span></label>
          <label className="check"><input type="checkbox" checked={opts.gather_stats} onChange={(e) => set("gather_stats", e.target.checked)} />
            Gather optimizer statistics</label>
          <label className="check"><input type="checkbox" checked={opts.drop_existing} onChange={(e) => set("drop_existing", e.target.checked)} />
            Drop the table first if it exists</label>
          <p className="muted small">
            Estimated table size before compression: {fmtBytes(opts.rows * (opts.row_size + 32))}. Try{" "}
            <code>SELECT COUNT(*) FROM {opts.owner}.{opts.table} WHERE pad LIKE '%X%'</code> for smart scan.
          </p>
        </form>

        <section className="card">
          <div className="title-row">
            <h2 style={{ margin: 0 }}>DDL script</h2>
            {edited && <button className="link" onClick={() => gen.mutate(opts)}>Regenerate (discards your edits)</button>}
          </div>
          <textarea className="sql ddl" rows={24} value={ddl} spellCheck={false}
            onChange={(e) => { setDdl(e.target.value); setEdited(true); }} />
          <div className="actions">
            <select value={targets} onChange={(e) => setTargets(e.target.value as "ef" | "hd" | "both")} aria-label="Run on">
              <option value="both">Run on EF and HD</option>
              <option value="ef">Run on EF only</option>
              <option value="hd">Run on HD only</option>
            </select>
            <button className="primary" disabled={!ddl.trim() || start.isPending || running} onClick={() => start.mutate()}>
              {running ? "Running…" : "Run script"}
            </button>
            {running && <button onClick={() => cancel.mutate()}>Cancel</button>}
          </div>
          {start.error && <p className="error">{start.error.message}</p>}
        </section>
      </div>

      {job.data && (
        <section className="card">
          <h2>Setup job {job.data.id} <span className={`st ${job.data.status}`}>{job.data.status}</span></h2>
          {running ? (
            <div className="stmt-grid">
              {(Object.keys(live.sides) as Target[]).map((t) => (
                <div key={t} className={`stmt-col ${t}`}>
                  <b>{SIDE_LONG[t]}</b>
                  <ol className="stmts">
                    {live.statements.map((s, i) => {
                      const st = live.sides[t]![i];
                      return (
                        <li key={i} className={st.status}>
                          <span className="mono">{s}</span>
                          <span className="muted small">{st.status === "done" ? `${fmtMs(st.elapsed_ms)}${st.rowcount ? ` · ${fmtNum(st.rowcount)} rows` : ""}` : st.status === "running" ? "running…" : st.error ?? ""}</span>
                        </li>
                      );
                    })}
                  </ol>
                </div>
              ))}
            </div>
          ) : (
            <div className="stmt-grid">
              {TARGETS.filter((t) => result?.[t]).map((t) => (
                <div key={t} className={`stmt-col ${t}`}>
                  <b>{SIDE_LONG[t]}</b>: <span className={`st ${result![t]!.status}`}>{result![t]!.status}</span>, {result![t]!.done} statement(s) done
                  {result![t]!.error && <p className="error small">{result![t]!.error}</p>}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <section className="card">
        <div className="title-row">
          <h2 style={{ margin: 0 }}>{opts.owner}.{opts.table} on both sides</h2>
          <button onClick={() => segs.refetch()} disabled={segs.isFetching}>{segs.isFetching ? "Checking…" : "Check segments"}</button>
        </div>
        {segs.error && <p className="error">{segs.error.message}</p>}
        {check && <p className={check.same ? "ok-line" : "warn-box"}>{check.same ? "✓ Same on EF and HD: " : "Not the same: "}{check.reason}.</p>}
        <div className="stmt-grid">
          {TARGETS.map((t) => (
            <div key={t} className={`stmt-col ${t}`}>
              <b>{SIDE_LONG[t]}</b>
              <Segments info={segs.data?.segments[t]} side={t} />
            </div>
          ))}
        </div>
      </section>
    </section>
  );
}
