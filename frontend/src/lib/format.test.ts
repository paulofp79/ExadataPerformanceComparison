import { describe, expect, it } from "vitest";
import { cellsText, fmtBytes, fmtMs, fmtNum, fmtPct, pctDiff, racText, splitLogin, withoutCredentials } from "./format";

describe("format", () => {
  it("describes cells and RAC", () => {
    expect(cellsText(0, null)).toBe("no cells visible");
    expect(cellsText(3, "24.1")).toBe("3 cells · 24.1");
    expect(racText(2)).toBe("RAC 2 instances");
    expect(racText(1)).toBe("single instance");
  });
  it("splits user@dsn like the backend", () => {
    expect(splitLogin("", "scott@h:1521/s")).toEqual({ user: "scott", dsn: "h:1521/s" });
    expect(splitLogin("", "scott/tiger@ALIAS")).toEqual({ user: "scott", dsn: "ALIAS" });
    expect(splitLogin("sys", "scott@h/s")).toEqual({ user: "sys", dsn: "h/s" });
    expect(splitLogin("u", "(DESCRIPTION=(HOST=a@b))").dsn).toBe("(DESCRIPTION=(HOST=a@b))");
  });
});


describe("number formats", () => {
  it("formats durations", () => {
    expect(fmtMs(0.2)).toBe("0.20 ms");
    expect(fmtMs(42.4)).toBe("42 ms");
    expect(fmtMs(1500)).toBe("1.50 s");
    expect(fmtMs(90_000)).toBe("1.5 min");
    expect(fmtMs(null)).toBe("—");
  });
  it("formats bytes and numbers", () => {
    expect(fmtBytes(512)).toBe("512 B");
    expect(fmtBytes(1536)).toBe("1.5 KB");
    expect(fmtBytes(409_600_000)).toBe("391 MB");
    expect(fmtNum(1234567)).toBe("1,234,567");
  });
  it("computes HD vs EF difference", () => {
    expect(pctDiff(100, 350)).toBe(250);
    expect(pctDiff(0, 5)).toBeNull();
    expect(fmtPct(250)).toBe("+250%");
    expect(fmtPct(-12.345)).toBe("-12.3%");
  });
});

describe("withoutCredentials", () => {
  it("drops a password pasted into the connect string", () => {
    expect(withoutCredentials("", "exacmp/Secret1@exa01-scan:1521/svc")).toEqual({ user: "exacmp", dsn: "exa01-scan:1521/svc" });
    expect(withoutCredentials("other", "exacmp/Secret1@h:1521/s")).toEqual({ user: "other", dsn: "h:1521/s" });
  });
  it("drops a password pasted into the user box", () => {
    expect(withoutCredentials("exacmp/Secret1@h:1521/s", "")).toEqual({ user: "exacmp", dsn: "h:1521/s" });
    expect(withoutCredentials("exacmp/Secret1", "h:1521/s")).toEqual({ user: "exacmp", dsn: "h:1521/s" });
  });
  it("leaves plain values and descriptors alone", () => {
    expect(withoutCredentials("exacmp", "h:1521/s")).toEqual({ user: "exacmp", dsn: "h:1521/s" });
    const desc = "(DESCRIPTION=(ADDRESS=(HOST=h)(PORT=1521))(CONNECT_DATA=(SERVICE_NAME=s)))";
    expect(withoutCredentials("u", desc)).toEqual({ user: "u", dsn: desc });
  });
});
