"""Server-sent events from the job_events replay table, shared by runs and setup jobs."""
from __future__ import annotations

import asyncio
import json
from typing import Callable

from fastapi import Request
from fastapi.responses import StreamingResponse

TERMINAL = {"run_finished", "job_finished"}


def event_stream(request: Request, owner: str, still_running: Callable[[], bool]) -> StreamingResponse:
    """Every event of `owner` after Last-Event-ID (or ?after=), until its terminal event."""
    hub = request.app.state.hub
    try:
        after = int(request.headers.get("last-event-id") or request.query_params.get("after") or 0)
    except ValueError:
        after = 0

    async def stream():
        nonlocal after
        yield "retry: 2000\n\n"
        idle = 0
        while True:
            events = await asyncio.to_thread(hub.since, owner, after)
            for e in events:
                after = e["eid"]
                yield f"id: {e['eid']}\nevent: {e['type']}\ndata: {json.dumps(e)}\n\n"
                if e["type"] in TERMINAL:
                    return
            if not events and not hub.live(owner) and not still_running():
                return
            if await request.is_disconnected():
                return
            idle = idle + 1 if not events else 0
            if idle and idle % 60 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.25)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
