import { describe, expect, it } from "vitest";
import { examples, testTable } from "./testTable";

const status = (user: string | null) => ({ targets: { ef: { info: user ? { user } : null }, hd: { info: null } } }) as any;
const job = (id: number, st: string, owner: string, table = "T_EXACMP") => ({ id, status: st, options: { owner, table } }) as any;

describe("testTable", () => {
  it("uses the newest successful Setup job", () => {
    expect(testTable([job(1, "ok", "exacmp"), job(3, "ok", "soe", "t_big"), job(4, "failed", "x")], status("SOE"))).toBe("SOE.T_BIG");
  });
  it("falls back to the connected user's schema", () => {
    expect(testTable([], status("soe"))).toBe("SOE.T_EXACMP");
    expect(testTable(undefined, status("SYS"))).toBe("T_EXACMP");
    expect(testTable([job(2, "ok", "bad name")], status(null))).toBe("T_EXACMP");
  });
  it("builds examples on that table", () => {
    expect(examples("SOE.T_EXACMP").index).toBe("SELECT * FROM SOE.T_EXACMP WHERE c1 = :b1");
  });
});
