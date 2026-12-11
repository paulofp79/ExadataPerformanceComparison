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
