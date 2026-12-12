import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FormEvent, useState } from "react";
import { authApi } from "../api/client";

/** Network access: an ExaCompare login (created on the server with `python -m app set-login`). */
export default function SignIn({ tls }: { tls: boolean }) {
  const qc = useQueryClient();
  const [user, setUser] = useState("");
  const [pw, setPw] = useState("");
  const login = useMutation({
    mutationFn: () => authApi.login(user.trim(), pw),
    onSuccess: async () => {
      setPw("");
      await qc.invalidateQueries();
    },
    onError: () => setPw(""),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (user.trim() && pw) login.mutate();
  };
  return (
    <section className="page signin">
      <form className="card" onSubmit={submit}>
        <h1>Sign in to ExaCompare</h1>
        <p className="muted small">
          This server is open to the network, so it asks for an ExaCompare login. It is not a database login: the
          server's owner creates it with <code>python -m app set-login</code>.
        </p>
        <label>User<input autoFocus autoComplete="username" value={user} onChange={(e) => setUser(e.target.value)} /></label>
        <label>Password<input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} /></label>
        <button className="primary" disabled={!user.trim() || !pw || login.isPending}>
          {login.isPending ? "Signing in…" : "Sign in"}
        </button>
        {login.error && <p className="error">{login.error.message}</p>}
        {!tls && <p className="warn-box small">This connection is not HTTPS. Use it only behind a proxy that adds HTTPS.</p>}
      </form>
    </section>
  );
}
