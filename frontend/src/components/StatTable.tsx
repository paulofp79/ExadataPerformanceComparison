import { useVirtualizer } from "@tanstack/react-virtual";
import { useMemo, useRef, useState } from "react";
import type { StatRow } from "../api/client";
import { fmtNum, fmtPct } from "../lib/format";
import { KIND_LABEL, likeMatcher, SortKey, sortRows, toCsv } from "../lib/table";

const COLS: { key: SortKey; label: string; num?: boolean; side?: "a" | "b" }[] = [
  { key: "kind", label: "Kind" },
  { key: "name", label: "Name" },
  { key: "a_median", label: "median", num: true, side: "a" },
  { key: "a_min", label: "min", num: true, side: "a" },
  { key: "a_max", label: "max", num: true, side: "a" },
  { key: "b_median", label: "median", num: true, side: "b" },
  { key: "b_min", label: "min", num: true, side: "b" },
  { key: "b_max", label: "max", num: true, side: "b" },
  { key: "diff_pct", label: "diff", num: true },
];
const ROW_H = 30;

export default function StatTable({ rows, nameA, nameB, classA, classB }: {
  rows: StatRow[]; nameA: string; nameB: string; classA: string; classB: string;
}) {
  const [filter, setFilter] = useState("");
  const [kind, setKind] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "b_median", desc: true });
  const shown = useMemo(() => {
    const m = likeMatcher(filter);
    return sortRows(rows.filter((r) => m(r.name) && (!kind || r.kind === kind)), sort.key, sort.desc);
  }, [rows, filter, kind, sort]);
  const scroller = useRef<HTMLDivElement>(null);
  const v = useVirtualizer({ count: shown.length, getScrollElement: () => scroller.current, estimateSize: () => ROW_H, overscan: 12 });

  const exportCsv = () => {
    const blob = new Blob([toCsv(shown, nameA, nameB)], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `exacompare-stats-${nameA}-vs-${nameB}.csv`.replace(/\s+/g, "_");
    a.click();
    URL.revokeObjectURL(a.href);
  };
  const click = (key: SortKey) => setSort((s) => ({ key, desc: s.key === key ? !s.desc : key !== "name" && key !== "kind" }));

  return (
    <div className="stat-table">
      <div className="table-tools">
        <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by name, like '%cell%flash%'" aria-label="Filter statistics" />
        <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind">
          <option value="">All kinds</option>
          {Object.entries(KIND_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <span className="muted small">{shown.length} of {rows.length}</span>
        <button onClick={exportCsv} disabled={!shown.length}>Export CSV</button>
      </div>
      <div className="vt-head vt-row">
        {COLS.map((c) => (
          <button key={c.key} className={`vt-cell ${c.num ? "num" : ""} ${c.side === "a" ? classA : c.side === "b" ? classB : ""}`} onClick={() => click(c.key)}>
            {c.side ? `${c.side === "a" ? nameA : nameB} ${c.label}` : c.label}
            {sort.key === c.key ? (sort.desc ? " ▼" : " ▲") : ""}
          </button>
        ))}
      </div>
      <div ref={scroller} className="vt-body" style={{ height: Math.min(520, Math.max(3, shown.length) * ROW_H + 2) }}>
        <div style={{ height: v.getTotalSize(), position: "relative" }}>
          {v.getVirtualItems().map((it) => {
            const r = shown[it.index];
            return (
              <div key={it.key} className="vt-row" style={{ position: "absolute", top: 0, transform: `translateY(${it.start}px)`, height: ROW_H, width: "100%" }}>
                <span className="vt-cell muted small">{KIND_LABEL[r.kind] ?? r.kind}</span>
                <span className="vt-cell name" title={r.name}>{r.name}</span>
                <span className="vt-cell num">{fmtNum(r.a_median, 2)}</span>
                <span className="vt-cell num muted">{fmtNum(r.a_min, 2)}</span>
                <span className="vt-cell num muted">{fmtNum(r.a_max, 2)}</span>
                <span className="vt-cell num">{fmtNum(r.b_median, 2)}</span>
                <span className="vt-cell num muted">{fmtNum(r.b_min, 2)}</span>
                <span className="vt-cell num muted">{fmtNum(r.b_max, 2)}</span>
                <span className={`vt-cell num ${r.diff_pct != null && Math.abs(r.diff_pct) >= 10 ? "strong" : "muted"}`}>{fmtPct(r.diff_pct)}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
