import type { Iteration } from "../api/client";

/** Server-sent run events (see backend/app/engine/runner.py). */
export type RunEvent =
  | { type: "run_started"; eid: number; run_id: number; total: number }
  | { type: "iteration_started"; seq: number; target: Iteration["target"]; warmup: boolean }
  | ({ type: "iteration"; status: "ok" | "failed" } & Omit<Iteration, "status">)
  | { type: "run_finished"; eid: number; run_id: number; status: string; error: string | null };

/** Merge live events over the iterations REST returned; the newest word on a seq wins. */
export function mergeIterations(base: Iteration[], events: RunEvent[]): Iteration[] {
  const bySeq = new Map<number, Iteration>(base.map((i) => [i.seq, i]));
  for (const e of events) {
    if (e.type === "iteration_started") {
      if (!bySeq.has(e.seq))
        bySeq.set(e.seq, {
          seq: e.seq, target: e.target, warmup: e.warmup, status: "running", elapsed_ms: null, rows: null,
          sql_id: null, plan_hash_value: null, error: null,
        });
    } else if (e.type === "iteration") {
      const prev = bySeq.get(e.seq);
      bySeq.set(e.seq, {
        ...prev,
        seq: e.seq, target: e.target, warmup: e.warmup, status: e.status,
        elapsed_ms: e.elapsed_ms ?? null, rows: e.rows ?? null, sql_id: e.sql_id ?? null,
        plan_hash_value: e.plan_hash_value ?? null, error: e.error ?? null, stats: e.stats, notes: e.notes,
      });
    }
  }
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq);
}

export function median(xs: number[]): number | null {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
