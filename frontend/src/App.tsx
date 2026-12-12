import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, AUTH_REQUIRED, authApi, AuthState } from "./api/client";
import Header from "./components/Header";
import Compare from "./pages/Compare";
import Home from "./pages/Home";
import Login from "./pages/Login";
import History from "./pages/History";
import Run from "./pages/Run";
import RunDetail from "./pages/RunDetail";
import Setup from "./pages/Setup";
import SignIn from "./pages/SignIn";

export default function App() {
  const qc = useQueryClient();
  const auth = useQuery({ queryKey: ["auth"], queryFn: authApi.state, staleTime: 60_000 });
  const signedIn = !!auth.data && (!auth.data.auth_enabled || !!auth.data.user);
  useEffect(() => {
    // any 401 (session expired, server restarted) brings the sign-in page back
    const onAuth = () => qc.setQueryData<AuthState>(["auth"], (a) => (a ? { ...a, user: null } : a));
    window.addEventListener(AUTH_REQUIRED, onAuth);
    return () => window.removeEventListener(AUTH_REQUIRED, onAuth);
  }, [qc]);

  if (auth.isPending) return <div className="center muted">Loading…</div>;
  if (auth.isError)
    return <div className="center error">Cannot reach the ExaCompare server: {String(auth.error.message)}</div>;
  if (!signedIn) return <SignIn tls={auth.data.tls} />;
  return <Signed user={auth.data.user} />;
}

function Signed({ user }: { user: string | null }) {
  const status = useQuery({ queryKey: ["status"], queryFn: api.status, refetchInterval: 30_000 });
  const loc = useLocation();

  if (status.isPending) return <div className="center muted">Loading…</div>;
  if (status.isError)
    return <div className="center error">Cannot reach the ExaCompare server: {String(status.error.message)}</div>;

  const s = status.data;
  const anyConnected = s.targets.ef.connected || s.targets.hd.connected;
  const onLogin = loc.pathname === "/login";

  return (
    <div className="app">
      <Header status={s} user={user} />
      <main className="main">
        <Routes>
          <Route path="/login" element={<Login status={s} />} />
          {!s.ready ? (
            <Route path="*" element={<Navigate to="/login" replace />} />
          ) : (
            <>
              <Route path="/" element={<Home status={s} />} />
              <Route path="/setup" element={<Setup status={s} />} />
              <Route path="/run" element={<Run status={s} />} />
              <Route path="/runs/:id" element={<RunDetail />} />
              <Route path="/compare" element={<Compare />} />
              <Route path="/history" element={<History />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </>
          )}
        </Routes>
        {onLogin && anyConnected && !s.ready && (
          <p className="muted small center-text">Connect the other side too, or open the demo data.</p>
        )}
      </main>
    </div>
  );
}
