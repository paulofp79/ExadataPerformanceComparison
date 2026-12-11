import type { Comparison, Target, TrendPoint } from "../api/client";
import { SIDE_COLOR } from "./theme";

/** Second shade, used only when both sides of a comparison are the same system (two EF runs). */
const SIDE_ALT: Record<Target, string> = { ef: "#93B4EE", hd: "#F3BC8F" };

/** Colours for things that are not EF or HD (time components, wait events). No blue or orange here, so
 *  nobody mistakes a wait event for a system. */
export const CATEGORY = ["#2A9D8F", "#7B61C9", "#C44E52", "#B8A43C", "#5E8C61", "#A05195", "#8D6E63", "#9AA5B1"];

export function pairColors(a: Target, b: Target): [string, string] {
  return a === b ? [SIDE_COLOR[a], SIDE_ALT[b]] : [SIDE_COLOR[a], SIDE_COLOR[b]];
}

export interface ChartTheme {
  text: string;
  muted: string;
  grid: string;
}

const base = (t: ChartTheme) => ({
  textStyle: { color: t.text, fontFamily: "system-ui, -apple-system, Segoe UI, Roboto, sans-serif" },
  tooltip: { trigger: "axis" as const, axisPointer: { type: "shadow" as const } },
  legend: { top: 0, textStyle: { color: t.text } },
  grid: { left: 12, right: 24, top: 36, bottom: 8, containLabel: true },
});

const valueAxis = (t: ChartTheme, name: string, extra: object = {}) => ({
  type: "value" as const,
  name,
  nameTextStyle: { color: t.muted },
  axisLabel: { color: t.muted },
  splitLine: { lineStyle: { color: t.grid } },
  ...extra,
});

const catAxis = (t: ChartTheme, data: (string | number)[], extra: object = {}) => ({
  type: "category" as const,
  data,
  axisLabel: { color: t.text },
  axisLine: { lineStyle: { color: t.grid } },
  axisTick: { show: false },
  ...extra,
});

const r2 = (v: number) => Math.round(v * 100) / 100;

/** Elapsed time of each measured iteration, one line per side, with its median. */
export function elapsedOption(c: Comparison, t: ChartTheme) {
  const [ca, cb] = pairColors(c.a.target, c.b.target);
  const n = Math.max(c.elapsed.a.length, c.elapsed.b.length);
  const med = (k: "a" | "b") => c.metrics[k].elapsed_ms;
  const line = (name: string, data: number[], color: string, m: number | null) => ({
    name, type: "line" as const, data: data.map(r2), color, symbolSize: 7,
    markLine: m == null ? undefined : {
      silent: true, symbol: "none", label: { formatter: "median", position: "insideEndTop" as const, color }, lineStyle: { color, type: "dashed" as const },
      data: [{ yAxis: r2(m) }],
    },
  });
  return {
    ...base(t),
    tooltip: { trigger: "axis" as const, valueFormatter: (v: unknown) => `${v} ms` },
    xAxis: catAxis(t, Array.from({ length: n }, (_, i) => i + 1), { name: "iteration", nameTextStyle: { color: t.muted } }),
    yAxis: valueAxis(t, "ms", { min: 0 }),
    series: [line(c.a.name, c.elapsed.a, ca, med("a")), line(c.b.name, c.elapsed.b, cb, med("b"))],
  };
}

/** Where the elapsed time goes: DB CPU, DB waits, and client/network round trips; stacked per side. */
export function timeOption(c: Comparison, t: ChartTheme) {
  const parts = Object.keys(c.time_breakdown.a);
  return {
    ...base(t),
    tooltip: { trigger: "axis" as const, axisPointer: { type: "shadow" as const }, valueFormatter: (v: unknown) => `${v} ms` },
    xAxis: valueAxis(t, "ms", { min: 0 }),
    yAxis: catAxis(t, [c.b.name, c.a.name]),
    series: parts.map((p, i) => ({
      name: p, type: "bar" as const, stack: "t", color: CATEGORY[i], barWidth: "55%",
      data: [r2(c.time_breakdown.b[p] ?? 0), r2(c.time_breakdown.a[p] ?? 0)],
    })),
  };
}

/** Wait events by time, stacked per side (top events; idle client time is in the time chart). */
export function waitsOption(c: Comparison, t: ChartTheme) {
  return {
    ...base(t),
    tooltip: { trigger: "axis" as const, axisPointer: { type: "shadow" as const }, valueFormatter: (v: unknown) => `${v} ms` },
    xAxis: valueAxis(t, "ms", { min: 0 }),
    yAxis: catAxis(t, [c.b.name, c.a.name]),
    series: c.wait_events.events.map((e, i) => ({
      name: e, type: "bar" as const, stack: "w", color: CATEGORY[i % CATEGORY.length], barWidth: "55%",
      data: [r2(c.wait_events.b[i]), r2(c.wait_events.a[i])],
    })),
  };
}

const IO_KEYS: [string, string][] = [
  ["physical_read_bytes", "Physical read"],
  ["offload_eligible_bytes", "Offload eligible"],
  ["interconnect_bytes", "Interconnect"],
  ["storage_index_saved_bytes", "Saved by storage index"],
];

/** The largest unit that keeps the biggest value at 1 or more. */
export function byteUnit(max: number): [string, number] {
  const units: [string, number][] = [["TB", 1024 ** 4], ["GB", 1024 ** 3], ["MB", 1024 ** 2], ["KB", 1024]];
  return units.find(([, d]) => max >= d) ?? ["B", 1];
}

/** Bytes per I/O path, side by side, in one unit chosen from the largest value. */
export function ioOption(c: Comparison, t: ChartTheme) {
  const [ca, cb] = pairColors(c.a.target, c.b.target);
  const raw = (k: "a" | "b", key: string) => (c.metrics[k][key] as number | null) ?? 0;
  const keys = IO_KEYS;
  const [unit, div] = byteUnit(Math.max(...keys.flatMap(([k]) => [raw("a", k), raw("b", k)])));
  const val = (k: "a" | "b", key: string) => r2(raw(k, key) / div);
  return {
    ...base(t),
    tooltip: { trigger: "axis" as const, axisPointer: { type: "shadow" as const }, valueFormatter: (v: unknown) => `${v} ${unit}` },
    xAxis: catAxis(t, keys.map(([, l]) => l)),
    yAxis: valueAxis(t, unit, { min: 0 }),
    series: [
      { name: c.a.name, type: "bar" as const, color: ca, data: keys.map(([k]) => val("a", k)) },
      { name: c.b.name, type: "bar" as const, color: cb, data: keys.map(([k]) => val("b", k)) },
    ],
  };
}

/** Average read latency per I/O type, side by side; only the types that happened. */
export function latencyOption(c: Comparison, t: ChartTheme) {
  const [ca, cb] = pairColors(c.a.target, c.b.target);
  const keys = ([
    ["single_block_ms", "Single-block read"],
    ["multiblock_ms", "Multiblock read"],
    ["smart_scan_avg_ms", "Smart scan wait"],
  ] as [string, string][]).filter(([k]) => c.metrics.a[k] != null || c.metrics.b[k] != null);
  const val = (k: "a" | "b", key: string) => {
    const v = c.metrics[k][key];
    return v == null ? null : Math.round(v * 1000) / 1000;
  };
  return {
    ...base(t),
    tooltip: { trigger: "axis" as const, axisPointer: { type: "shadow" as const }, valueFormatter: (v: unknown) => (v == null ? "—" : `${v} ms`) },
    xAxis: catAxis(t, keys.map(([, l]) => l)),
    yAxis: valueAxis(t, "ms per wait", { min: 0 }),
    series: [
      { name: c.a.name, type: "bar" as const, color: ca, data: keys.map(([k]) => val("a", k)),
        label: { show: true, position: "top" as const, color: t.muted, formatter: (p: { value: number }) => `${p.value}` } },
      { name: c.b.name, type: "bar" as const, color: cb, data: keys.map(([k]) => val("b", k)),
        label: { show: true, position: "top" as const, color: t.muted, formatter: (p: { value: number }) => `${p.value}` } },
    ],
  };
}

/** One point per run of the same SQL: each side's median elapsed, with min-max as a light band in the tooltip. */
export function trendOption(points: TrendPoint[], t: ChartTheme) {
  const x = points.map((p) => `#${p.run_id}`);
  const side = (k: Target, name: string) => ({
    name, type: "line" as const, color: SIDE_COLOR[k], symbolSize: 8, connectNulls: true,
    data: points.map((p) => (p.sides[k].median_ms == null ? null : r2(p.sides[k].median_ms!))),
  });
  return {
    ...base(t),
    tooltip: {
      trigger: "axis" as const,
      formatter: (items: { dataIndex: number }[]) => {
        const p = points[items[0]?.dataIndex ?? 0];
        if (!p) return "";
        const row = (k: Target, n: string) => {
          const s = p.sides[k];
          return s.median_ms == null ? `${n}: no data` :
            `<span style="color:${SIDE_COLOR[k]}">●</span> ${n}: ${r2(s.median_ms)} ms (${r2(s.min_ms!)}–${r2(s.max_ms!)}, n=${s.n})` +
            (s.plan_hash_values.length ? `, plan ${s.plan_hash_values.join("/")}` : "");
        };
        const diff = p.hd_vs_ef_pct == null ? "" : `<br/>HD vs EF: ${p.hd_vs_ef_pct > 0 ? "+" : ""}${p.hd_vs_ef_pct}%`;
        return `Run #${p.run_id}${p.label ? ` · ${p.label}` : ""}<br/>${p.created_at.slice(0, 16).replace("T", " ")} UTC<br/>` +
          `${row("ef", "EF")}<br/>${row("hd", "HD")}${diff}`;
      },
    },
    xAxis: catAxis(t, x),
    yAxis: valueAxis(t, "median ms", { min: 0 }),
    series: [side("ef", "EF median"), side("hd", "HD median")],
  };
}
