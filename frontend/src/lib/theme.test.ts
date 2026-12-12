import { describe, expect, it } from "vitest";
import { SIDE_COLOR, loadTheme, nextTheme } from "./theme";

describe("theme", () => {
  it("cycles system -> light -> dark -> system", () => {
    expect(nextTheme("system")).toBe("light");
    expect(nextTheme("light")).toBe("dark");
    expect(nextTheme("dark")).toBe("system");
  });
  it("reads a stored choice and ignores junk", () => {
    expect(loadTheme({ getItem: () => "dark" })).toBe("dark");
    expect(loadTheme({ getItem: () => "purple" })).toBe("system");
    expect(loadTheme(undefined)).toBe("system");
  });
  it("EF and HD have distinct fixed colours", () => {
    expect(SIDE_COLOR.ef).not.toBe(SIDE_COLOR.hd);
  });
});
