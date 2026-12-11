import { describe, expect, it } from "vitest";
import type { StatRow } from "../api/client";
import { likeMatcher, sortRows, toCsv } from "./table";

const row = (name: string, a: number, diff: number | null): StatRow => ({
  kind: "stat", name, a_median: a, a_min: a, a_max: a, b_median: a * 2, b_min: a, b_max: a * 3, diff_pct: diff,
});

describe("likeMatcher", () => {
  it("plain text matches anywhere, case-insensitive", () => {
    const m = likeMatcher("CELL");
    expect(m("cell flash cache read hits")).toBe(true);
    expect(m("consistent gets")).toBe(false);
  });
  it("supports % and _ like Oracle LIKE", () => {
    expect(likeMatcher("cell%hits")("cell flash cache read hits")).toBe(true);
    expect(likeMatcher("cell%hits")("my cell flash hits")).toBe(false);
    expect(likeMatcher("%gets")("consistent gets")).toBe(true);
    expect(likeMatcher("db_time")("DB time")).toBe(true);
  });
  it("escapes regex characters", () => {
    expect(likeMatcher("SQL*Net%")("SQL*Net roundtrips to/from client")).toBe(true);
    expect(likeMatcher("(hard)")("parse count (hard)")).toBe(true);
  });
});

describe("sortRows / toCsv", () => {
  const rows = [row("b", 2, 10), row("a", 3, null), row("c", 1, -5)];
  it("sorts numbers and strings, nulls last", () => {
    expect(sortRows(rows, "a_median", false).map((r) => r.name)).toEqual(["c", "b", "a"]);
    expect(sortRows(rows, "name", true).map((r) => r.name)).toEqual(["c", "b", "a"]);
    expect(sortRows(rows, "diff_pct", true).map((r) => r.name)).toEqual(["b", "c", "a"]);
  });
  it("quotes CSV cells that need it", () => {
    const csv = toCsv([row('SQL*Net "x", y', 1, 0)], "EF", "HD");
    expect(csv.split("\n")[0]).toBe("kind,name,EF median,EF min,EF max,HD median,HD min,HD max,diff %");
    expect(csv.split("\n")[1]).toBe('stat,"SQL*Net ""x"", y",1,1,1,2,1,3,0.00');
  });
});
