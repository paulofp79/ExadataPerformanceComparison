import type { RunRow, Target } from "../api/client";

export interface CompareLink {
  label: string;
  href: string;
}

const side = (run: number, t: Target) => `${run}:${t}`;

/** What "compare" offers for the ticked runs: one run is its EF vs HD; two runs can be compared side by side
 *  (EF vs EF, HD vs HD) or crosswise. Runs are ordered oldest first so A is the earlier one. */
export function compareLinks(selected: Pick<RunRow, "id">[]): CompareLink[] {
  const ids = selected.map((r) => r.id).sort((a, b) => a - b);
  if (ids.length === 1) return [{ label: `#${ids[0]}: EF vs HD`, href: `/compare?run=${ids[0]}` }];
  if (ids.length !== 2) return [];
  const [a, b] = ids;
  const link = (ta: Target, tb: Target) => ({
    label: `#${a} ${ta.toUpperCase()} vs #${b} ${tb.toUpperCase()}`,
    href: `/compare?a=${side(a, ta)}&b=${side(b, tb)}`,
  });
  return [link("ef", "ef"), link("hd", "hd"), link("ef", "hd"), link("hd", "ef")];
}

/** One line of SQL for a table cell. */
export function sqlPreview(sql: string, max = 90): string {
  const one = sql.replace(/\s+/g, " ").trim();
  return one.length > max ? one.slice(0, max - 1) + "…" : one;
}

/** A date box value (YYYY-MM-DD) is local; the server compares UTC ISO timestamps. */
export function dayToUtc(day: string, endOfDay = false): string | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return undefined;
  const d = new Date(`${day}T00:00:00`);
  if (endOfDay) d.setDate(d.getDate() + 1);
  return d.toISOString();
}
