"""Init parameters on the connected systems, EF vs HD."""
from __future__ import annotations

from fastapi import APIRouter, Request

from ..engine.params import compare
from ..oracle.source import TARGETS
from ..redact import REDACTOR

router = APIRouter(prefix="/api")


@router.get("/parameters")
def parameters(request: Request):
    """Read live from each connected side (V$PARAMETER of the instance the session lands on)."""
    reg = request.app.state.targets
    got, errors = {}, {}
    for t in TARGETS:
        src = reg.get(t)
        if src is None:
            errors[t] = "not connected"
            continue
        try:
            got[t] = src.parameters()
        except Exception as exc:  # noqa: BLE001 - shown per side, the other side still works
            first = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
            errors[t] = REDACTOR.text(first)
    out = compare(got.get("ef"), got.get("hd"))
    out["errors"] = errors
    out["instances"] = {t: (reg.info(t).instance if reg.info(t) else None) for t in TARGETS}
    return out
