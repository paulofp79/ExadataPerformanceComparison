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
