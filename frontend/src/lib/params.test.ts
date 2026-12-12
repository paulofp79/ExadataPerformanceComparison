import { describe, expect, it } from "vitest";
import { groupRows, paramText } from "./params";

const row = (name: string, group: string, status: any) => ({ name, group, status, note: "", ef: null, hd: null });

describe("groupRows", () => {
  const rows = [row("sga_max_size", "Memory", "close"), row("cpu_count", "CPU", "same"), row("db_writer_processes", "CPU", "differs")];
  it("keeps the server's group order and drops empty groups", () => {
    expect(groupRows(rows, ["Memory", "CPU", "Optimizer"], false).map(([g, r]) => [g, r.length])).toEqual([["Memory", 1], ["CPU", 2]]);
  });
  it("only differences hides the same ones", () => {
    expect(groupRows(rows, ["Memory", "CPU"], true).flatMap(([, r]) => r.map((x) => x.name))).toEqual(["sga_max_size", "db_writer_processes"]);
  });
});

describe("paramText", () => {
  it("prefers the display value and names empty values", () => {
    expect(paramText({ display: "64G", value: "68719476736" })).toBe("64G");
    expect(paramText({ display: "", value: "" })).toBe("(not set)");
    expect(paramText(null)).toBe("—");
  });
});
