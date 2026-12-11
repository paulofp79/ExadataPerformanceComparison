import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { RunEvent } from "../lib/runEvents";

/** Follows /api/runs/{id}/events while the run is running; REST is re-read when it finishes. */
export function useRunStream(runId: number, running: boolean): RunEvent[] {
  const qc = useQueryClient();
  const [events, setEvents] = useState<RunEvent[]>([]);

  useEffect(() => {
    setEvents([]);
    if (!running) return;
    const es = new EventSource(`/api/runs/${runId}/events`);
    const onEvent = (msg: MessageEvent) => {
      const e = JSON.parse(msg.data) as RunEvent;
      setEvents((prev) => [...prev, e]);
      if (e.type === "run_finished") {
        es.close();
        qc.invalidateQueries({ queryKey: ["run", runId] });
        qc.invalidateQueries({ queryKey: ["runs"] });
      }
    };
    for (const t of ["run_started", "iteration_started", "iteration", "run_finished"]) es.addEventListener(t, onEvent);
    return () => es.close();
  }, [runId, running, qc]);

  return events;
}
