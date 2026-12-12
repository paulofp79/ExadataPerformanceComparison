import { describe, expect, it } from "vitest";
import type { Iteration } from "../api/client";
import { median, mergeIterations, RunEvent } from "./runEvents";

const done: Iteration = {
  seq: 1, target: "ef", warmup: true, status: "ok", elapsed_ms: 10, rows: 1, sql_id: "a", plan_hash_value: 1, error: null,
};

describe("mergeIterations", () => {
  it("adds started iterations and overlays finished ones", () => {
    const ev: RunEvent[] = [
      { type: "iteration_started", seq: 2, target: "hd", warmup: true },
      { type: "iteration", seq: 2, target: "hd", warmup: true, status: "ok", elapsed_ms: 30, rows: 1, sql_id: "b",
        plan_hash_value: 1, error: null },
      { type: "iteration_started", seq: 3, target: "hd", warmup: false },
    ];
    const m = mergeIterations([done], ev);
    expect(m.map((i) => [i.seq, i.status])).toEqual([[1, "ok"], [2, "ok"], [3, "running"]]);
    expect(m[1].elapsed_ms).toBe(30);
  });
  it("does not downgrade a finished iteration to running", () => {
    const m = mergeIterations([done], [{ type: "iteration_started", seq: 1, target: "ef", warmup: true }]);
    expect(m[0].status).toBe("ok");
  });
  it("median", () => {
    expect(median([3, 1, 2])).toBe(2);
    expect(median([4, 1, 2, 3])).toBe(2.5);
    expect(median([])).toBeNull();
  });
});
