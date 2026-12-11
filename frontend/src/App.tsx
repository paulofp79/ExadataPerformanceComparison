import { useQuery } from "@tanstack/react-query";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api } from "./api/client";
import Header from "./components/Header";
import Compare from "./pages/Compare";
import Home from "./pages/Home";
import Login from "./pages/Login";
import Placeholder from "./pages/Placeholder";
import Run from "./pages/Run";
import RunDetail from "./pages/RunDetail";
import Setup from "./pages/Setup";

export default function App() {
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
      <Header status={s} />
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
              <Route path="/history" element={<Placeholder title="History" milestone="M5" />} />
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
