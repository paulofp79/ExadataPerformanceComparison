import { describe, expect, it } from "vitest";
import { cellsText, racText, splitLogin } from "./format";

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
