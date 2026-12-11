export class ApiError extends Error {
  constructor(public status: number, message: string, public errors: Record<string, string> = {}) {
    super(message);
  }
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 204) return undefined as T;
  let data: any = null;
  try {
    data = await res.json();
  } catch {
    /* non-JSON error page */
  }
  if (!res.ok) {
    const msg = data?.error ?? `HTTP ${res.status}`;
    const ref = data?.ref ? ` (ref ${data.ref})` : "";
    throw new ApiError(res.status, msg + ref, data?.errors ?? {});
  }
  return data as T;
}

export type Target = "ef" | "hd";
export const TARGETS: Target[] = ["ef", "hd"];

export const ACCESS_LABELS: Record<string, string> = {
  "v$mystat": "V$MYSTAT",
  "v$statname": "V$STATNAME",
  "v$sesstat": "V$SESSTAT",
  "v$sess_time_model": "V$SESS_TIME_MODEL",
  "v$session_event": "V$SESSION_EVENT",
  "v$sql": "V$SQL",
  dbms_xplan: "DBMS_XPLAN.DISPLAY_CURSOR",
  "v$cell": "V$CELL / V$CELL_CONFIG",
  alter_system: "ALTER SYSTEM (cache flush)",
};

export interface TargetInfo {
  target: Target;
  mode: "oracle" | "demo";
  user: string;
  dsn: string;
  sysdba: boolean;
  version: string;
  db_name: string;
  instance: string;
  host: string;
  rac_instances: number;
  cells: number;
  cell_version: string | null;
  cell_model: string | null;
  statistics_level: string | null;
  access: Record<string, boolean>;
  access_level: "full" | "partial" | "none";
  warnings: string[];
}

export interface Status {
  version: string;
  demo: boolean;
  ready: boolean;
  targets: Record<Target, { label: string; connected: boolean; info: TargetInfo | null }>;
}

export interface ConnectBody {
  dsn: string;
  user: string;
  password: string;
  sysdba: boolean;
  config_dir?: string | null;
  label?: string | null;
}

export interface SavedConnection {
  id: number;
  target: Target;
  label: string | null;
  dsn: string;
  username: string;
  sysdba: boolean;
  config_dir: string | null;
  last_used: string;
}

export const api = {
  status: () => request<Status>("GET", "/api/status"),
  test: (t: Target, b: ConnectBody) => request<TargetInfo>("POST", `/api/connections/${t}/test`, b),
  connect: (t: Target, b: ConnectBody) => request<TargetInfo>("POST", `/api/connections/${t}`, b),
  disconnect: (t?: Target) => request<void>("DELETE", t ? `/api/connections/${t}` : "/api/connections"),
  demo: () => request<{ targets: Record<Target, TargetInfo> }>("POST", "/api/demo"),
  saved: (t?: Target) =>
    request<{ connections: SavedConnection[] }>("GET", `/api/connections/saved${t ? `?target=${t}` : ""}`),
  deleteSaved: (id: number) => request<void>("DELETE", `/api/connections/saved/${id}`),
};

// ---- runs -----------------------------------------------------------------------------------
export interface Bind {
  name: string;
  type: "string" | "number";
  value: string;
}

export interface RunRequest {
  sql: string;
  binds: Bind[];
  alter_session: string[];
  iterations: number;
  warmups: number;
  count_only: boolean;
  arraysize: number;
  flush_cache: boolean;
  gather_stats: boolean;
  label: string | null;
}

export type RunStatus = "running" | "ok" | "failed" | "cancelled" | "interrupted";

export interface Iteration {
  id?: number;
  seq: number;
  target: Target;
  warmup: boolean;
  status: "running" | "ok" | "failed";
  elapsed_ms: number | null;
  rows: number | null;
  sql_id: string | null;
  plan_hash_value: number | null;
  error: string | null;
  stats?: Record<string, number>;
  notes?: string[];
}

export interface Spread {
  median: number;
  min: number;
  max: number;
  mean: number;
  n: number;
  spread_pct: number;
}

export interface SideSummary {
  iterations: number;
  elapsed_ms: Spread | null;
  plan_hash_values: number[];
  values: Record<string, Record<string, Spread>>;
}

export interface Run {
  id: number;
  query_id: number;
  created_at: string;
  finished_at: string | null;
  status: RunStatus;
  label: string | null;
  demo: boolean;
  params: Omit<RunRequest, "sql" | "label">;
  targets: Record<Target, TargetInfo>;
  error: string | null;
  sql_text: string;
  sql_hash: string;
}

export interface RunDetail extends Run {
  iterations: Iteration[];
  summary: Record<Target, SideSummary>;
}

export interface Plan {
  run_id: number;
  target: Target;
  plan_hash_value: number;
  child_number: number | null;
  format: string;
  plan_text: string;
}

export const runsApi = {
  start: (b: RunRequest) => request<{ id: number }>("POST", "/api/runs", b),
  list: () => request<{ runs: Run[]; active: number | null }>("GET", "/api/runs"),
  get: (id: number) => request<RunDetail>("GET", `/api/runs/${id}`),
  cancel: (id: number) => request<{ cancelling: boolean }>("POST", `/api/runs/${id}/cancel`),
  remove: (id: number) => request<void>("DELETE", `/api/runs/${id}`),
  plans: (id: number) => request<{ plans: Plan[] }>("GET", `/api/runs/${id}/plans`),
};

// ---- compare ----------------------------------------------------------------------------------
export interface Kpi {
  key: string;
  label: string;
  unit: "ms" | "count" | "bytes" | "pct";
  better: "lower" | "higher" | "neutral";
  a: number | null;
  b: number | null;
  diff_pct: number | null;
}

export interface Finding {
  severity: "headline" | "key" | "warn" | "info";
  rule: string;
  title: string;
  detail: string;
}

export interface CompareSide {
  run_id: number;
  target: Target;
  name: string;
  label: string | null;
  sql_text: string;
  sql_hash: string;
  created_at: string;
  demo: boolean;
  info: TargetInfo | null;
  plans: Plan[];
  iterations: number;
}

export interface Comparison {
  a: CompareSide;
  b: CompareSide;
  same_sql: boolean;
  metrics: { a: Record<string, number | null>; b: Record<string, number | null> };
  kpis: Kpi[];
  elapsed: { a: number[]; b: number[] };
  time_breakdown: { a: Record<string, number>; b: Record<string, number> };
  wait_events: { events: string[]; a: number[]; b: number[] };
  plan_hash_values: { a: number[]; b: number[] };
  plan_hash_differs: boolean;
  findings: Finding[];
}

export interface StatRow {
  kind: string;
  name: string;
  a_median: number;
  a_min: number;
  a_max: number;
  b_median: number;
  b_min: number;
  b_max: number;
  diff_pct: number | null;
}

export type SideRef = { run: number; target: Target };
export const sideParam = (s: SideRef) => `${s.run}:${s.target}`;

export const compareApi = {
  get: (a: SideRef, b: SideRef) =>
    request<Comparison>("GET", `/api/compare?a=${sideParam(a)}&b=${sideParam(b)}`),
  stats: (a: SideRef, b: SideRef) =>
    request<{ rows: StatRow[] }>("GET", `/api/compare/stats?a=${sideParam(a)}&b=${sideParam(b)}`),
};
