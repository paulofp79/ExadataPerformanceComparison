import type { SegmentInfo, Target } from "../api/client";

export type StatementState = { status: "pending" | "running" | "done" | "failed"; elapsed_ms?: number | null; rowcount?: number | null; error?: string };

export type SetupEvent =
  | { type: "job_started"; statements: string[]; targets: Target[] }
  | { type: "statement"; target: Target; index: number; phase: "started" | "done" | "failed"; elapsed_ms?: number | null; rowcount?: number | null; error?: string }
  | { type: "side_finished"; target: Target; status: string; error: string | null; segments: SegmentInfo | null }
  | { type: "job_finished"; status: string };

/** Per side, the state of every statement, rebuilt from the event log. */
export function statementStates(events: SetupEvent[]): { statements: string[]; sides: Partial<Record<Target, StatementState[]>> } {
  const start = events.find((e) => e.type === "job_started") as Extract<SetupEvent, { type: "job_started" }> | undefined;
  const statements = start?.statements ?? [];
  const sides: Partial<Record<Target, StatementState[]>> = {};
  for (const t of start?.targets ?? []) sides[t] = statements.map(() => ({ status: "pending" as const }));
  for (const e of events) {
    if (e.type !== "statement") continue;
    const s = sides[e.target];
    if (!s || !s[e.index]) continue;
    s[e.index] = e.phase === "started" ? { status: "running" }
      : e.phase === "done" ? { status: "done", elapsed_ms: e.elapsed_ms, rowcount: e.rowcount }
      : { status: "failed", error: e.error };
  }
  return { statements, sides };
}

/** Do EF and HD hold the same table? Blocks within 2% (extent rounding), same rows when both analysed. */
export function sameTable(a?: SegmentInfo | null, b?: SegmentInfo | null): { same: boolean; reason: string } | null {
  if (!a || !b) return null;
  if (!a.exists || !b.exists) return { same: false, reason: `the table is missing on ${!a.exists ? "EF" : "HD"}` };
  const blocksOk = Math.abs(a.table_blocks - b.table_blocks) <= 0.02 * Math.max(a.table_blocks, b.table_blocks);
  if (!blocksOk) return { same: false, reason: `table blocks differ: ${a.table_blocks.toLocaleString()} vs ${b.table_blocks.toLocaleString()}` };
  if (a.num_rows != null && b.num_rows != null && a.num_rows !== b.num_rows)
    return { same: false, reason: `row counts differ: ${a.num_rows.toLocaleString()} vs ${b.num_rows.toLocaleString()}` };
  if ((a.compress_for ?? "") !== (b.compress_for ?? "")) return { same: false, reason: "compression differs" };
  if ((a.cell_flash_cache ?? "") !== (b.cell_flash_cache ?? "")) return { same: false, reason: "CELL_FLASH_CACHE differs" };
  return { same: true, reason: "same size, rows, compression and flash cache setting" };
}
