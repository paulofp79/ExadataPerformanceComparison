import { describe, expect, it } from "vitest";
import type { SegmentInfo } from "../api/client";
import { sameTable, SetupEvent, statementStates } from "./setup";

const seg = (blocks: number, rows: number | null = 1000, extra: Partial<SegmentInfo> = {}): SegmentInfo => ({
  owner: "X", table: "T", exists: true, num_rows: rows, last_analyzed: null, compression: "DISABLED", compress_for: null,
  cell_flash_cache: "DEFAULT", segments: [], total_bytes: 0, total_blocks: blocks, table_blocks: blocks, ...extra,
});

describe("setup helpers", () => {
  it("rebuilds statement states per side", () => {
    const ev: SetupEvent[] = [
      { type: "job_started", statements: ["a", "b"], targets: ["ef", "hd"] },
      { type: "statement", target: "ef", index: 0, phase: "started" },
      { type: "statement", target: "ef", index: 0, phase: "done", elapsed_ms: 5, rowcount: 0 },
      { type: "statement", target: "hd", index: 0, phase: "failed", error: "ORA-1031" },
    ];
    const s = statementStates(ev);
    expect(s.sides.ef!.map((x) => x.status)).toEqual(["done", "pending"]);
    expect(s.sides.hd![0]).toEqual({ status: "failed", error: "ORA-1031" });
  });
  it("checks both sides hold the same table", () => {
    expect(sameTable(seg(1000), seg(1010))!.same).toBe(true);
    expect(sameTable(seg(1000), seg(1200))!.reason).toMatch(/blocks differ/);
    expect(sameTable(seg(1000), seg(1000, 999))!.same).toBe(false);
    expect(sameTable(seg(1000), seg(1000, null))!.same).toBe(true);
    expect(sameTable(seg(1000), seg(1000, 1000, { compress_for: "QUERY HIGH" }))!.reason).toBe("compression differs");
    expect(sameTable(seg(1000), { ...seg(0), exists: false })!.reason).toMatch(/missing on HD/);
    expect(sameTable(undefined, seg(1))).toBeNull();
  });
});
