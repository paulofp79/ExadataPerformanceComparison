import type { SetupJob, Status } from "../api/client";

/** The old built-in default, which assumed the EXACMP schema. A draft still holding it is replaced. */
export const LEGACY_DEFAULT_SQL = "SELECT COUNT(*) FROM exacmp.t_exacmp WHERE pad LIKE '%X%'";

const IDENT = /^[A-Za-z][A-Za-z0-9_$#]*$/;

/** OWNER.TABLE of the test table: the newest successful Setup job, else the connected user's schema. */
export function testTable(jobs: SetupJob[] | undefined, status: Status): string {
  const ok = (jobs ?? []).filter((j) => j.status === "ok").sort((a, b) => b.id - a.id)[0];
  const owner = ok?.options.owner, table = ok?.options.table;
  if (typeof owner === "string" && typeof table === "string" && IDENT.test(owner) && IDENT.test(table))
    return `${owner}.${table}`.toUpperCase();
  const user = status.targets.ef.info?.user ?? status.targets.hd.info?.user ?? "";
  const schema = IDENT.test(user) && !/^SYS$/i.test(user) ? user.toUpperCase() : null;
  return schema ? `${schema}.T_EXACMP` : "T_EXACMP";
}

export const examples = (t: string) => ({
  scan: `SELECT COUNT(*) FROM ${t} WHERE pad LIKE '%X%'`,
  index: `SELECT * FROM ${t} WHERE c1 = :b1`,
});
