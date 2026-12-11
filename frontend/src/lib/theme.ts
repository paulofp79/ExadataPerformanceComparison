/** Fixed categorical palette: EF and HD keep the same two colours everywhere, in light and dark. */
export const SIDE_COLOR = { ef: "#3B76E1", hd: "#E8833A" } as const;
export const SIDE_NAME = { ef: "EF", hd: "HD" } as const;
export const SIDE_LONG = { ef: "EF · all-flash", hd: "HD · hard disk" } as const;

export type ThemeChoice = "system" | "light" | "dark";
const KEY = "exacompare.theme";

export function nextTheme(t: ThemeChoice): ThemeChoice {
  return t === "system" ? "light" : t === "light" ? "dark" : "system";
}

export function loadTheme(storage: Pick<Storage, "getItem"> | undefined = globalThis.localStorage): ThemeChoice {
  const v = storage?.getItem(KEY);
  return v === "light" || v === "dark" ? v : "system";
}

export function applyTheme(t: ThemeChoice): void {
  if (t === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", t);
  if (t === "system") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, t);
}
