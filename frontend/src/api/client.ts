export class ApiError extends Error {
  constructor(public status: number, message: string, public errors: Record<string, string> = {}) {
    super(message);
  }
}

/** Fired when the server answers 401: the app shows the sign-in page. */
export const AUTH_REQUIRED = "exacompare:auth-required";

export function csrfToken(): string {
  const m = document.cookie.match(/(?:^|;\s*)exacmp_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = csrfToken();
  const res = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event(AUTH_REQUIRED));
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
  "v$cell": "V$CELL",
  "v$cell_config": "V$CELL_CONFIG (cell model and version)",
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
  remember?: boolean;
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
  query_name?: string | null;
}

export interface SideMedian {
  n: number;
  median_ms: number | null;
  min_ms: number | null;
  max_ms: number | null;
  spread_pct: number | null;
  plan_hash_values: number[];
}

export interface RunRow extends Run {
  sides: Record<Target, SideMedian>;
  hd_vs_ef_pct: number | null;
}

export interface RunFilter {
  q?: string;
  status?: string;
  query_id?: number;
  since?: string;
  until?: string;
  demo?: boolean;
  limit?: number;
}

export interface QueryRow {
  id: number;
  sql_hash: string;
  sql_text: string;
  name: string | null;
  first_seen: string;
  runs: number;
  last_run: string;
}

export interface TrendPoint {
  run_id: number;
  created_at: string;
  label: string | null;
  status: RunStatus;
  demo: boolean;
  sides: Record<Target, SideMedian>;
  hd_vs_ef_pct: number | null;
  systems: Record<Target, Partial<TargetInfo>>;
}

export function queryString(f: object): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const historyApi = {
  runs: (f: RunFilter) => request<{ runs: RunRow[]; active: number | null }>("GET", `/api/runs${queryString(f)}`),
  queries: () => request<{ queries: QueryRow[] }>("GET", "/api/queries"),
  trend: (id: number) => request<{ query: QueryRow; points: TrendPoint[] }>("GET", `/api/queries/${id}/trend`),
  nameQuery: (id: number, name: string) => request<{ id: number; name: string | null }>("PATCH", `/api/queries/${id}`, { name }),
  csvUrl: (id: number) => `/api/runs/${id}/export.csv`,
  zipUrl: (ids: number[]) => `/api/export.zip?ids=${ids.join(",")}`,
};

export interface ParamValue {
  value: string | null;
  display: string | null;
  is_default: boolean;
}

export type ParamStatus = "same" | "close" | "differs" | "missing";

export interface ParamRow {
  name: string;
  group: string;
  note: string;
  ef: ParamValue | null;
  hd: ParamValue | null;
  status: ParamStatus;
}

export interface ParamComparison {
  rows: ParamRow[];
  counts: Record<ParamStatus, number>;
  groups: string[];
  errors: Partial<Record<Target, string>>;
  instances: Record<Target, string | null>;
}

export const paramsApi = {
  get: () => request<ParamComparison>("GET", "/api/parameters"),
};

export interface AuthState {
  auth_enabled: boolean;
  user: string | null;
  tls: boolean;
}

export const authApi = {
  state: () => request<AuthState>("GET", "/api/auth/state"),
  login: (username: string, password: string) =>
    request<{ user: string; csrf: string }>("POST", "/api/auth/login", { username, password }),
  logout: () => request<{ user: null }>("POST", "/api/auth/logout"),
};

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

// ---- setup ------------------------------------------------------------------------------------
export interface SetupOptions {
  owner: string;
  create_owner: boolean;
  drop_existing: boolean;
  tablespace: string;
  table: string;
  rows: number;
  row_size: number;
  compression: "none" | "oltp" | "query_low" | "query_high" | "archive_low" | "archive_high";
  cell_flash_cache: "DEFAULT" | "KEEP" | "NONE";
  parallel: number;
  index_c1: boolean;
  gather_stats: boolean;
}

export interface SegmentInfo {
  owner: string;
  table: string;
  exists: boolean;
  num_rows: number | null;
  last_analyzed: string | null;
  compression: string | null;
  compress_for: string | null;
  cell_flash_cache: string | null;
  segments: { name: string; type: string; bytes: number; blocks: number }[];
  total_bytes: number;
  total_blocks: number;
  table_blocks: number;
}

export interface SideResult {
  status: "running" | "ok" | "failed" | "cancelled";
  done: number;
  error: string | null;
  segments: SegmentInfo | null;
  segments_error?: string;
}

export interface SetupJob {
  id: number;
  created_at: string;
  finished_at: string | null;
  targets: "ef" | "hd" | "both";
  options: Record<string, unknown>;
  ddl: string;
  status: "running" | "ok" | "failed" | "cancelled" | "interrupted";
  result: Partial<Record<Target, SideResult>> | null;
}

export const setupApi = {
  ddl: (o: SetupOptions) => request<{ ddl: string; statements: number }>("POST", "/api/setup/ddl", o),
  start: (b: { targets: "ef" | "hd" | "both"; ddl: string; owner: string; table: string; options: SetupOptions }) =>
    request<{ id: number }>("POST", "/api/setup/jobs", b),
  jobs: () => request<{ jobs: SetupJob[]; active: number | null }>("GET", "/api/setup/jobs"),
  job: (id: number) => request<SetupJob>("GET", `/api/setup/jobs/${id}`),
  cancel: (id: number) => request<{ cancelling: boolean }>("POST", `/api/setup/jobs/${id}/cancel`),
  segments: (owner: string, table: string) =>
    request<{ segments: Partial<Record<Target, SegmentInfo>> }>(
      "GET", `/api/setup/segments?owner=${encodeURIComponent(owner)}&table=${encodeURIComponent(table)}`),
};
