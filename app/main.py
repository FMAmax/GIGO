"""Night Watch API entry point.

GET  /health  -> {"status": "ok"}            (graded; keep exactly this)
GET  /version -> deployed commit, python, env-var presence, degradation counters (for us, not graded)
POST /decide  -> one event in, one decision out (Member 1 wires validate -> sequencer -> pipeline)
"""
import json
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import diag, sequencer
from app._compat import validate

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Night Watch — team GIGO")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/version")
async def version():
    return diag.snapshot()


@app.post("/decide")
async def decide(request: Request):
    raw = await request.body()
    try:
        event, err = validate(raw, sequencer.sessions)
    except Exception as e:  # noqa: BLE001 - a validator bug must never become a 500
        diag.record("validate", "crash", f"{type(e).__name__}: {e}")
        try:
            event, err = json.loads(raw), None
        except ValueError:
            event, err = None, (400, {"error": "MALFORMED_JSON"})
        if err is None and (not isinstance(event, dict) or event.get("session_id") not in sequencer.sessions
                            and event.get("type") != "SESSION_START"):
            err = (400, {"error": "MALFORMED_JSON" if not isinstance(event, dict) else "UNKNOWN_SESSION"})
    if err is not None:
        status, body = err
        return JSONResponse(status_code=status, content=body)
    status, body = await sequencer.handle(event)
    return JSONResponse(status_code=status, content=body)
