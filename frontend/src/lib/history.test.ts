import { describe, expect, it } from "vitest";
import { compareLinks, dayToUtc, sqlPreview } from "./history";

describe("compareLinks", () => {
  it("offers EF vs HD for one run", () => {
    expect(compareLinks([{ id: 7 }])).toEqual([{ label: "#7: EF vs HD", href: "/compare?run=7" }]);
  });
  it("offers same-side and cross comparisons for two runs, oldest as A", () => {
    const l = compareLinks([{ id: 9 }, { id: 4 }]);
    expect(l.map((x) => x.href)).toEqual([
      "/compare?a=4:ef&b=9:ef", "/compare?a=4:hd&b=9:hd", "/compare?a=4:ef&b=9:hd", "/compare?a=4:hd&b=9:ef",
    ]);
    expect(l[0].label).toBe("#4 EF vs #9 EF");
  });
  it("offers nothing for none or three", () => {
    expect(compareLinks([])).toEqual([]);
    expect(compareLinks([{ id: 1 }, { id: 2 }, { id: 3 }])).toEqual([]);
  });
});

describe("sqlPreview", () => {
  it("folds whitespace and cuts long text", () => {
    expect(sqlPreview("select *\n  from t")).toBe("select * from t");
    expect(sqlPreview("x".repeat(100), 10)).toBe("xxxxxxxxx…");
  });
});

describe("dayToUtc", () => {
  it("turns a local day into a UTC timestamp, end of day is the next midnight", () => {
    const start = dayToUtc("2026-12-11")!;
    const end = dayToUtc("2026-12-11", true)!;
    expect(new Date(end).getTime() - new Date(start).getTime()).toBe(24 * 3600 * 1000);
    expect(dayToUtc("")).toBeUndefined();
    expect(dayToUtc("11/12/2026")).toBeUndefined();
  });
});
