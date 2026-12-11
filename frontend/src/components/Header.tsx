import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { api, authApi, Status, TARGETS } from "../api/client";
import { applyTheme, loadTheme, nextTheme, SIDE_NAME, ThemeChoice } from "../lib/theme";

const THEME_LABEL: Record<ThemeChoice, string> = { system: "Auto", light: "Light", dark: "Dark" };

export default function Header({ status, user }: { status: Status; user: string | null }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const loc = useLocation();
  const [theme, setTheme] = useState<ThemeChoice>(loadTheme());
  const disconnect = useMutation({
    mutationFn: () => api.disconnect(),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["status"] });
      nav("/login");
    },
  });
  const signOut = useMutation({
    mutationFn: () => authApi.logout(),
    onSettled: () => qc.invalidateQueries({ queryKey: ["auth"] }),
  });
  const anyConnected = TARGETS.some((t) => status.targets[t].connected);

  return (
    <header className="header">
      <div className="brand">
        <span className="logo" aria-hidden>
          <i className="sw ef" />
          <i className="sw hd" />
        </span>
        ExaCompare
      </div>
      {status.ready && (
        <nav className="nav">
          <NavLink to="/" end>Overview</NavLink>
          <NavLink to="/setup">Setup</NavLink>
          <NavLink to="/run" className={({ isActive }) => (isActive || loc.pathname.startsWith("/runs/") ? "active" : "")}>
            Run
          </NavLink>
          <NavLink to="/compare">Compare</NavLink>
          <NavLink to="/history">History</NavLink>
        </nav>
      )}
      <div className="header-right">
        {status.demo && <span className="pill demo">Demo data</span>}
        {TARGETS.map((t) => {
          const info = status.targets[t].info;
          return (
            <span
              key={t}
              className={`badge ${t} ${info ? "on" : "off"}`}
              title={info ? `${info.user}@${info.dsn} · ${info.db_name} ${info.version}` : "not connected"}
            >
              <i className="dot" />
              {SIDE_NAME[t]} {info ? `${info.db_name} ${info.version.split(".").slice(0, 2).join(".")}` : "—"}
            </span>
          );
        })}
        <button
          className="ghost"
          onClick={() => {
            const n = nextTheme(theme);
            applyTheme(n);
            setTheme(n);
          }}
          title="Colour theme: automatic follows your system"
        >
          Theme: {THEME_LABEL[theme]}
        </button>
        {anyConnected && (
          <button className="ghost" onClick={() => disconnect.mutate()} disabled={disconnect.isPending}>
            Disconnect
          </button>
        )}
        {user && (
          <button className="ghost" onClick={() => signOut.mutate()} title={`Signed in as ${user}`}>
            Sign out {user}
          </button>
        )}
      </div>
    </header>
  );
}
