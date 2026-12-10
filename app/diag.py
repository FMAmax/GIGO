"""Make silent degradation loud (post-mortem action 3).

Any module that falls back, retries, or fails records it here. The counters are exposed at GET /version,
and every non-"ok" outcome is logged at WARNING, so a dead primary provider can never hide behind 200s.

    from app import diag
    diag.record("gemini_primary", "ok")
    diag.record("gemini_primary", "error", "HTTP 400 schema")   # -> WARNING log line
"""
import logging
import os
import platform
import threading
import time
from collections import defaultdict

log = logging.getLogger("nightwatch.diag")
_lock = threading.Lock()
_counts: dict = defaultdict(lambda: defaultdict(int))
_last: dict = {}
STARTED = time.time()


def record(component: str, outcome: str, detail: str = "") -> None:
    with _lock:
        _counts[component][outcome] += 1
        _last[component] = {"outcome": outcome, "detail": detail[:300], "at": int(time.time())}
    if outcome != "ok":
        log.warning("degraded component=%s outcome=%s detail=%s", component, outcome, detail[:300])


def snapshot() -> dict:
    with _lock:
        return {
            "commit": os.environ.get("RENDER_GIT_COMMIT", "local"),
            "python": platform.python_version(),
            "uptime_s": int(time.time() - STARTED),
            "primary": os.environ.get("NW_PRIMARY", "gemini"),
            "env_present": {k: bool(os.environ.get(k)) for k in ("GEMINI_API_KEY", "GEMINI_MODEL", "GROQ_API_KEY")},
            "compiler_mode": os.environ.get("NW_COMPILER", "gemini"),
            "counts": {c: dict(v) for c, v in _counts.items()},
            "last": dict(_last),
        }
