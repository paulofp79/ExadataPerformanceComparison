import { useEffect, useState } from "react";

/** Collects server-sent events from `url` while `active`; calls onDone after the terminal event. */
export function useEventStream<E extends { type: string }>(
  url: string, active: boolean, types: string[], terminal: string, onDone: () => void,
): E[] {
  const [events, setEvents] = useState<E[]>([]);
  useEffect(() => {
    setEvents([]);
    if (!active) return;
    const es = new EventSource(url);
    const onEvent = (msg: MessageEvent) => {
      const e = JSON.parse(msg.data) as E;
      setEvents((prev) => [...prev, e]);
      if (e.type === terminal) {
        es.close();
        onDone();
      }
    };
    for (const t of types) es.addEventListener(t, onEvent);
    return () => es.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, active]);
  return events;
}
