import { useQueryClient } from "@tanstack/react-query";
import type { RunEvent } from "../lib/runEvents";
import { useEventStream } from "./useEventStream";

/** Follows /api/runs/{id}/events while the run is running; REST is re-read when it finishes. */
export function useRunStream(runId: number, running: boolean): RunEvent[] {
  const qc = useQueryClient();
  return useEventStream<RunEvent>(`/api/runs/${runId}/events`, running,
    ["run_started", "iteration_started", "iteration", "run_finished"], "run_finished", () => {
      qc.invalidateQueries({ queryKey: ["run", runId] });
      qc.invalidateQueries({ queryKey: ["runs"] });
    });
}
