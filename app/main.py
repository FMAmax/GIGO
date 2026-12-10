"""Night Watch API entry point.

GET /health  -> {"status": "ok"}
POST /decide -> one event in, one decision out (wired up by Member 1 in app/sequencer.py + app/pipeline.py).
"""
import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Night Watch")


@app.get("/health")
async def health():
    return {"status": "ok"}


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
