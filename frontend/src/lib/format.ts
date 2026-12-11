/** A short one-line description of a connected target for the header badge and cards. */
export function cellsText(cells: number, version: string | null): string {
  if (!cells) return "no cells visible";
  return `${cells} cell${cells === 1 ? "" : "s"}${version ? ` · ${version}` : ""}`;
}

export function racText(n: number): string {
  return n > 1 ? `RAC ${n} instances` : "single instance";
}

/** Mirror of the backend split: 'user@dsn' pasted into the connect-string box. */
export function splitLogin(user: string, dsn: string): { user: string; dsn: string } {
  const d = dsn.trim();
  if (!d.startsWith("(") && d.includes("@")) {
    const at = d.indexOf("@");
    let head = d.slice(0, at);
    const tail = d.slice(at + 1);
    if (head && tail) {
      if (head.includes("/")) head = head.slice(0, head.indexOf("/"));
      return { user: user.trim() || head, dsn: tail };
    }
  }
  return { user: user.trim(), dsn: d };
}

/** The user and connect string with any pasted password removed (user/password@dsn in either box), for the form
 *  after a connection: the browser keeps no password. */
export function withoutCredentials(user: string, dsn: string): { user: string; dsn: string } {
  let { user: u, dsn: d } = splitLogin(user, dsn);
  if (!d && u.includes("@")) {
    const at = u.indexOf("@");
    d = u.slice(at + 1);
    u = u.slice(0, at);
  }
  if (u.includes("/")) u = u.slice(0, u.indexOf("/"));
  return { user: u, dsn: d };
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms == null || Number.isNaN(ms)) return "—";
  if (ms >= 60_000) return `${(ms / 60_000).toFixed(1)} min`;
  if (ms >= 1000) return `${(ms / 1000).toFixed(ms >= 10_000 ? 1 : 2)} s`;
  if (ms >= 10) return `${ms.toFixed(0)} ms`;
  return `${ms.toFixed(2)} ms`;
}

export function fmtNum(v: number | null | undefined, digits = 0): string {
  if (v == null || Number.isNaN(v)) return "—";
  return v.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

export function fmtBytes(b: number | null | undefined): string {
  if (b == null || Number.isNaN(b)) return "—";
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let v = b;
  let i = 0;
  while (Math.abs(v) >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i === 0 ? 0 : v >= 100 ? 0 : 1)} ${units[i]}`;
}

/** HD relative to EF: +250% means HD takes 3.5x as long. */
export function pctDiff(ef: number | null | undefined, hd: number | null | undefined): number | null {
  if (ef == null || hd == null || ef === 0) return null;
  return ((hd - ef) / ef) * 100;
}

export function fmtPct(p: number | null): string {
  if (p == null) return "—";
  const sign = p > 0 ? "+" : "";
  return `${sign}${p.toFixed(Math.abs(p) >= 100 ? 0 : 1)}%`;
}
