"""Night Watch API entry point.

GET  /health  -> {"status": "ok"}            (graded; keep exactly this)
GET  /version -> deployed commit, python, env-var presence, degradation counters (for us, not graded)
POST /decide  -> one event in, one decision out (Member 1 wires validate -> sequencer -> pipeline)
"""
import json
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import diag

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
        event = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})
    if not isinstance(event, dict):
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})
    # TODO(Member 1): validate -> sequencer -> pipeline. Stub answer until then.
    return {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
