import { describe, expect, it } from "vitest";
import type { Comparison } from "../api/client";
import { byteUnit, CATEGORY, elapsedOption, ioOption, latencyOption, pairColors, timeOption, waitsOption } from "./charts";
import { SIDE_COLOR } from "./theme";

const T = { text: "#000", muted: "#666", grid: "#ddd" };
const side = (target: "ef" | "hd", name: string) => ({
  run_id: 1, target, name, label: null, sql_text: "", sql_hash: "", created_at: "", demo: true, info: null, plans: [], iterations: 2,
});
const cmp = {
  a: side("ef", "EF"), b: side("hd", "HD"), same_sql: true,
  metrics: {
    a: { elapsed_ms: 10, physical_read_bytes: 2 * 1024 ** 3, single_block_ms: 0.2, multiblock_ms: null, smart_scan_avg_ms: null },
    b: { elapsed_ms: 30, physical_read_bytes: 1024 ** 3, single_block_ms: 5, multiblock_ms: null, smart_scan_avg_ms: null },
  },
  kpis: [], elapsed: { a: [9, 11], b: [29, 31] },
  time_breakdown: { a: { "DB CPU": 1, "DB waits": 8, "Client / network": 1 }, b: { "DB CPU": 1, "DB waits": 28, "Client / network": 1 } },
  wait_events: { events: ["cell single block physical read"], a: [8], b: [28] },
  plan_hash_values: { a: [1], b: [1] }, plan_hash_differs: false, findings: [],
} as unknown as Comparison;

describe("chart options", () => {
  it("EF and HD keep their fixed colours", () => {
    expect(pairColors("ef", "hd")).toEqual([SIDE_COLOR.ef, SIDE_COLOR.hd]);
    expect(elapsedOption(cmp, T).series.map((s) => s.color)).toEqual([SIDE_COLOR.ef, SIDE_COLOR.hd]);
    expect(ioOption(cmp, T).series.map((s) => s.color)).toEqual([SIDE_COLOR.ef, SIDE_COLOR.hd]);
  });
  it("two runs of the same system get two shades of its colour", () => {
    const [x, y] = pairColors("hd", "hd");
    expect(x).toBe(SIDE_COLOR.hd);
    expect(y).not.toBe(SIDE_COLOR.hd);
  });
  it("category colours never reuse EF or HD", () => {
    expect(CATEGORY).not.toContain(SIDE_COLOR.ef);
    expect(CATEGORY).not.toContain(SIDE_COLOR.hd);
  });
  it("stacks time and waits per side, EF on top", () => {
    const o = timeOption(cmp, T);
    expect(o.yAxis.data).toEqual(["HD", "EF"]);
    expect(o.series.map((s) => s.data)).toEqual([[1, 1], [28, 8], [1, 1]]);
    expect(waitsOption(cmp, T).series[0].data).toEqual([28, 8]);
  });
  it("picks one byte unit and drops latency types that never happened", () => {
    expect(ioOption(cmp, T).series[0].data[0]).toBe(2);
    expect(ioOption(cmp, T).yAxis.name).toBe("GB");
    expect(byteUnit(27 * 1024 ** 2)).toEqual(["MB", 1024 ** 2]);
    expect(byteUnit(0)).toEqual(["B", 1]);
    const l = latencyOption(cmp, T);
    expect(l.xAxis.data).toEqual(["Single-block read"]);
    expect(l.series[1].data).toEqual([5]);
  });
});

describe("trendOption", () => {
  it("draws EF and HD medians in their fixed colours, one point per run", async () => {
    const { trendOption } = await import("./charts");
    const side = (m: number | null) => ({ n: m == null ? 0 : 3, median_ms: m, min_ms: m, max_ms: m, spread_pct: 0, plan_hash_values: [] });
    const pts = [
      { run_id: 3, created_at: "2026-12-11T10:00:00+00:00", label: null, status: "ok", demo: true, sides: { ef: side(10), hd: side(40) }, hd_vs_ef_pct: 300, systems: { ef: {}, hd: {} } },
      { run_id: 5, created_at: "2026-12-11T11:00:00+00:00", label: "after", status: "ok", demo: true, sides: { ef: side(11), hd: side(null) }, hd_vs_ef_pct: null, systems: { ef: {}, hd: {} } },
    ] as any;
    const o = trendOption(pts, { text: "#000", muted: "#666", grid: "#ddd" });
    expect(o.xAxis.data).toEqual(["#3", "#5"]);
    expect(o.series.map((s) => s.color)).toEqual(["#3B76E1", "#E8833A"]);
    expect(o.series[1].data).toEqual([40, null]);
    expect(o.tooltip.formatter([{ dataIndex: 1 }])).toContain("HD: no data");
  });
});
