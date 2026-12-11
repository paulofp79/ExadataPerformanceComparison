import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, Status } from "../api/client";
import TargetCard from "../components/TargetCard";

export default function Login({ status }: { status: Status }) {
  const qc = useQueryClient();
  const nav = useNavigate();
  const demo = useMutation({
    mutationFn: api.demo,
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["status"] });
      nav("/");
    },
  });
  return (
    <section className="page">
      <h1>Connect the two Exadata systems</h1>
      <p className="muted">
        Passwords stay in this server's memory while connected. They are never written to disk or kept in the browser.
      </p>
      <div className="cards2">
        <TargetCard target="ef" connected={status.targets.ef.info} />
        <TargetCard target="hd" connected={status.targets.hd.info} />
      </div>
      <div className="actions center-actions">
        {status.ready && (
          <button className="primary" onClick={() => nav("/")}>
            Continue
          </button>
        )}
        <button onClick={() => demo.mutate()} disabled={demo.isPending}>
          Open demo data
        </button>
      </div>
      {demo.error && <p className="error">{demo.error.message}</p>}
    </section>
  );
}
