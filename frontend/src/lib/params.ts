import type { ParamRow, ParamStatus } from "../api/client";

export const STATUS_LABEL: Record<ParamStatus, string> = {
  same: "same",
  close: "close",
  differs: "differs",
  missing: "one side only",
};

/** Rows to show, grouped in the server's group order. */
export function groupRows(rows: ParamRow[], groups: string[], onlyDiff: boolean): [string, ParamRow[]][] {
  const shown = onlyDiff ? rows.filter((r) => r.status !== "same") : rows;
  return groups.map((g) => [g, shown.filter((r) => r.group === g)] as [string, ParamRow[]]).filter(([, r]) => r.length > 0);
}

export function paramText(v: { display: string | null; value: string | null } | null): string {
  if (!v) return "—";
  const s = v.display ?? v.value ?? "";
  return s === "" ? "(not set)" : s;
}
