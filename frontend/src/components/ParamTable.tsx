import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { paramsApi } from "../api/client";
import { groupRows, paramText, STATUS_LABEL } from "../lib/params";

/** Performance-related init parameters, EF next to HD, read live from V$PARAMETER. */
export default function ParamTable() {
  const q = useQuery({ queryKey: ["parameters"], queryFn: paramsApi.get });
  const [onlyDiff, setOnlyDiff] = useState(false);
  const d = q.data;
  const groups = d ? groupRows(d.rows, d.groups, onlyDiff) : [];
  return (
    <section className="card params">
      <div className="card-head">
        <h2>Init parameters, EF vs HD</h2>
        <button className="link" onClick={() => q.refetch()} disabled={q.isFetching}>{q.isFetching ? "Reading…" : "Read again"}</button>
      </div>
      {q.error && <p className="error">{q.error.message}</p>}
      {d && (
        <>
          <p className="muted small">
            Read from <code>V$PARAMETER</code> on the instance each session lands on
            ({d.instances.ef ?? "?"} on EF, {d.instances.hd ?? "?"} on HD). Sizes and counts within 10% count as close.
            Every run records these too, and Compare warns when they differ.
          </p>
          <div className="param-summary">
            <span className="pstat differs">{d.counts.differs} differ</span>
            <span className="pstat close">{d.counts.close} close</span>
            <span className="pstat same">{d.counts.same} same</span>
            {d.counts.missing > 0 && <span className="pstat missing">{d.counts.missing} on one side only</span>}
            <label className="check inline">
              <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} /> Only differences
            </label>
          </div>
          {Object.entries(d.errors).map(([t, e]) => (
            <p key={t} className="warn-box small">
              {t.toUpperCase()}: could not read V$PARAMETER ({e}). Grant <code>SELECT ON sys.v_$parameter</code>, see sql/grants.sql.
            </p>
          ))}
          {groups.length === 0 ? (
            <p className="muted">{onlyDiff ? "No differences: EF and HD are set the same." : "No parameters read."}</p>
          ) : (
            <table className="grid param-table">
              <thead>
                <tr><th>Parameter</th><th className="ef-text">EF</th><th className="hd-text">HD</th><th /><th>Why it matters</th></tr>
              </thead>
              {groups.map(([g, rows]) => (
                <tbody key={g}>
                  <tr className="group-row"><th colSpan={5}>{g}</th></tr>
                  {rows.map((r) => (
                    <tr key={r.name} className={`p-${r.status}`}>
                      <td className="mono">{r.name}</td>
                      <td className="mono">{paramText(r.ef)}{r.ef && !r.ef.is_default && <span className="set" title="set explicitly (not the default)">*</span>}</td>
                      <td className="mono">{paramText(r.hd)}{r.hd && !r.hd.is_default && <span className="set" title="set explicitly (not the default)">*</span>}</td>
                      <td><span className={`pstat ${r.status}`}>{STATUS_LABEL[r.status]}</span></td>
                      <td className="muted small">{r.note}</td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
          )}
          <p className="muted small">* set explicitly in the spfile or by ALTER SYSTEM; the rest are defaults.</p>
        </>
      )}
    </section>
  );
}
