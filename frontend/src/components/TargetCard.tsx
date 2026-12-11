import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FormEvent, useState } from "react";
import { api, ConnectBody, SavedConnection, Target, TargetInfo } from "../api/client";
import { withoutCredentials } from "../lib/format";
import { SIDE_LONG } from "../lib/theme";
import TargetDetails from "./TargetDetails";

const EMPTY: ConnectBody = { dsn: "", user: "", password: "", sysdba: false, config_dir: "", label: "" };

export default function TargetCard({ target, connected }: { target: Target; connected: TargetInfo | null }) {
  const qc = useQueryClient();
  const [form, setForm] = useState<ConnectBody>(EMPTY);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [tested, setTested] = useState<TargetInfo | null>(null);
  const saved = useQuery({ queryKey: ["saved", target], queryFn: () => api.saved(target) });

  const body = (): ConnectBody => ({ ...form, config_dir: form.config_dir || null, label: form.label || null });
  const test = useMutation({ mutationFn: () => api.test(target, body()), onSuccess: setTested });
  const connect = useMutation({
    mutationFn: () => api.connect(target, body()),
    onSuccess: async () => {
      // the browser keeps no password once connected, also one pasted as user/password@dsn
      setForm((f) => ({ ...f, ...withoutCredentials(f.user, f.dsn), password: "" }));
      setTested(null);
      await qc.invalidateQueries({ queryKey: ["status"] });
      await qc.invalidateQueries({ queryKey: ["saved", target] });
    },
  });
  const disconnect = useMutation({
    mutationFn: () => api.disconnect(target),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["status"] }),
  });
  const forget = useMutation({
    mutationFn: (id: number) => api.deleteSaved(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["saved", target] }),
  });

  const pick = (c: SavedConnection) => {
    setForm({ dsn: c.dsn, user: c.username, password: "", sysdba: c.sysdba, config_dir: c.config_dir ?? "", label: c.label ?? "" });
    if (c.config_dir) setShowAdvanced(true);
    setTested(null);
    document.getElementById(`${target}-password`)?.focus();
  };
  const set = (k: keyof ConnectBody) => (e: { target: HTMLInputElement | HTMLSelectElement }) =>
    setForm((f) => ({ ...f, [k]: k === "sysdba" ? e.target.value === "sysdba" : e.target.value }));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    connect.mutate();
  };
  const error = (connect.error ?? test.error)?.message;
  const busy = test.isPending || connect.isPending;

  return (
    <section className={`card target-card ${target}`}>
      <h2>
        <i className={`sw ${target}`} /> {SIDE_LONG[target]}
      </h2>
      {connected ? (
        <>
          <p className="ok-line">
            Connected to {connected.user}@{connected.dsn}
            {connected.mode === "demo" ? " (demo data)" : ""}
          </p>
          <TargetDetails info={connected} />
          <button className="ghost" onClick={() => disconnect.mutate()} disabled={disconnect.isPending}>
            Disconnect {target.toUpperCase()}
          </button>
        </>
      ) : (
        <form onSubmit={submit} autoComplete="off">
          {(saved.data?.connections.length ?? 0) > 0 && (
            <div className="chips" aria-label="Recent connections">
              {saved.data!.connections.map((c) => (
                <span key={c.id} className="chip">
                  <button type="button" onClick={() => pick(c)} title={`${c.username}@${c.dsn}`}>
                    {c.label || `${c.username}@${c.dsn}`}
                    {c.sysdba ? " · SYSDBA" : ""}
                  </button>
                  <button type="button" className="x" aria-label="Forget" onClick={() => forget.mutate(c.id)}>
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
          <label>
            Connect string
            <input
              value={form.dsn}
              onChange={set("dsn")}
              placeholder="host:port/service, TNS alias, descriptor, or user@…"
              spellCheck={false}
              required
            />
          </label>
          <div className="row2">
            <label>
              User
              <input value={form.user} onChange={set("user")} spellCheck={false} />
            </label>
            <label>
              Password
              <input id={`${target}-password`} type="password" value={form.password} onChange={set("password")} autoComplete="new-password" />
            </label>
          </div>
          <div className="row2">
            <label>
              Connect as
              <select value={form.sysdba ? "sysdba" : "normal"} onChange={set("sysdba")}>
                <option value="normal">Normal</option>
                <option value="sysdba">SYSDBA</option>
              </select>
            </label>
            <label>
              Label (optional)
              <input value={form.label ?? ""} onChange={set("label")} placeholder={`e.g. ${target.toUpperCase()} prod`} />
            </label>
          </div>
          <button type="button" className="link" onClick={() => setShowAdvanced((v) => !v)}>
            {showAdvanced ? "Hide" : "Show"} wallet / TNS_ADMIN
          </button>
          {showAdvanced && (
            <label>
              Wallet / TNS_ADMIN folder (on the server)
              <input value={form.config_dir ?? ""} onChange={set("config_dir")} placeholder="/home/oracle/wallet" spellCheck={false} />
            </label>
          )}
          {error && <p className="error">{error}</p>}
          {tested && <TargetDetails info={tested} />}
          <div className="actions">
            <button type="button" onClick={() => test.mutate()} disabled={busy || !form.dsn}>
              {test.isPending ? "Testing…" : "Test"}
            </button>
            <button type="submit" className="primary" disabled={busy || !form.dsn}>
              {connect.isPending ? "Connecting…" : "Connect"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
