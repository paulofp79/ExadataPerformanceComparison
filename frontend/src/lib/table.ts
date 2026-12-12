import type { StatRow } from "../api/client";

/** Oracle LIKE semantics, case-insensitive: '%' any run, '_' one character. A pattern without wildcards
 *  matches anywhere, as LIKE '%pattern%' would. */
export function likeMatcher(pattern: string): (name: string) => boolean {
  const p = pattern.trim();
  if (!p) return () => true;
  if (!/[%_]/.test(p)) {
    const needle = p.toLowerCase();
    return (n) => n.toLowerCase().includes(needle);
  }
  const re = new RegExp(
    "^" + p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/%/g, ".*").replace(/_/g, ".") + "$",
    "i",
  );
  return (n) => re.test(n);
}

export type SortKey = keyof StatRow;

export function sortRows(rows: StatRow[], key: SortKey, desc: boolean): StatRow[] {
  const dir = desc ? -1 : 1;
  return [...rows].sort((x, y) => {
    const a = x[key];
    const b = y[key];
    if (a == null && b == null) return 0;
    if (a == null) return 1;            // nulls last whatever the direction
    if (b == null) return -1;
    if (typeof a === "number" && typeof b === "number") return (a - b) * dir;
    return String(a).localeCompare(String(b)) * dir;
  });
}

const csvCell = (v: unknown) => {
  const s = v == null ? "" : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

export function toCsv(rows: StatRow[], nameA: string, nameB: string): string {
  const head = ["kind", "name", `${nameA} median`, `${nameA} min`, `${nameA} max`, `${nameB} median`, `${nameB} min`,
    `${nameB} max`, "diff %"];
  const body = rows.map((r) =>
    [r.kind, r.name, r.a_median, r.a_min, r.a_max, r.b_median, r.b_min, r.b_max,
      r.diff_pct == null ? "" : r.diff_pct.toFixed(2)].map(csvCell).join(","));
  return [head.map(csvCell).join(","), ...body].join("\n") + "\n";
}

export const KIND_LABEL: Record<string, string> = {
  stat: "Statistic",
  time: "Time model (µs)",
  event_waits: "Wait count",
  event_us: "Wait time (µs)",
  sqlio: "V$SQL I/O",
};
