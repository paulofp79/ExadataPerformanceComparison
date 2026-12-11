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
