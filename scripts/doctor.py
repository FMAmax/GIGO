"""Doctor: run at the start, after every merge, and after every deploy (post-mortem §6.1 item 6).

    python scripts/doctor.py                      # local environment + one live Gemini call
    python scripts/doctor.py --url https://...    # also checks the DEPLOYED service and its commit

Prints one line per check; exits 1 if anything is red. Never prints secret values.
"""
import argparse
import importlib.metadata as md
import json
import os
import pathlib
import platform
import re
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
RED, GREEN, YELLOW, END = "\033[31m", "\033[32m", "\033[33m", "\033[0m"
failures = 0


def line(ok, name, detail=""):
    global failures
    tag = f"{GREEN}OK  {END}" if ok is True else (f"{YELLOW}WARN{END}" if ok is None else f"{RED}FAIL{END}")
    if ok is False:
        failures += 1
    print(f"[{tag}] {name}: {detail}")


def load_dotenv():
    env = ROOT / ".env"
    if env.exists():
        for raw in env.read_text(encoding="utf-8").splitlines():
            if "=" in raw and not raw.lstrip().startswith("#"):
                k, v = raw.split("=", 1)
                if v.strip() and not os.environ.get(k.strip()):
                    os.environ[k.strip()] = v.strip()


def check_python():
    want = (ROOT / ".python-version").read_text().strip()
    have = platform.python_version()
    line(have.startswith(want), "python", f"have {have}, .python-version says {want}")


def check_pins():
    bad = []
    for raw in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-\[\]]+)==([^\s;]+)", raw.strip())
        if not m:
            continue
        name, ver = re.sub(r"\[.*\]", "", m.group(1)), m.group(2)
        try:
            have = md.version(name)
        except md.PackageNotFoundError:
            if ";" not in raw:          # platform-specific pins may legitimately be absent
                bad.append(f"{name} missing")
            continue
        if have != ver:
            bad.append(f"{name} {have}!={ver}")
    line(not bad, "pinned packages", "all match requirements.txt" if not bad else ", ".join(bad[:8]))


def check_env():
    primary = os.environ.get("NW_PRIMARY", "gemini")
    line(primary in ("gemini", "groq"), "env NW_PRIMARY", primary)
    for k in ("GEMINI_API_KEY", "GEMINI_MODEL", "GROQ_API_KEY"):
        need = (k.startswith("GROQ") and primary == "groq") or (k.startswith("GEMINI") and primary == "gemini")
        have = bool(os.environ.get(k))
        line(True if have else (False if need else None), f"env {k}",
             "present" if have else ("MISSING - primary provider can't run" if need else "missing (fallback disabled)"))


def check_providers():
    """One live call per provider through the APP'S OWN code path (app.rules.compiler.generate)."""
    sys.path.insert(0, str(ROOT))
    try:
        import asyncio
        import httpx
        from app.rules.compiler import generate
    except Exception as e:  # noqa: BLE001
        line(None, "provider live calls", f"skipped: {type(e).__name__}: {e}")
        return
    prompt = 'Return exactly this JSON object and nothing else: {"fact": "event.amount", "op": "gte", "value": 50000}'
    want = {"fact": "event.amount", "op": "gte", "value": 50000}
    primary = os.environ.get("NW_PRIMARY", "gemini")
    for provider in ("groq", "gemini"):
        keys = ("GROQ_API_KEY",) if provider == "groq" else ("GEMINI_API_KEY", "GEMINI_MODEL")
        role = "primary" if provider == primary else "fallback"
        if not all(os.environ.get(k) for k in keys):
            line(False if role == "primary" else None, f"{provider} ({role}) live call", "skipped (no key/model)")
            continue

        async def call():
            async with httpx.AsyncClient(timeout=8) as c:
                return await generate(c, provider, prompt)
        try:
            t = time.time()
            raw = asyncio.run(call())
            ms = int((time.time() - t) * 1000)
            ok = json.loads(raw) == want
            line(ok and (ms < 3600 or None), f"{provider} ({role}) live call",
                 f"{ms} ms, json={'exact' if ok else raw[:80]}")
        except Exception as e:  # noqa: BLE001
            line(False, f"{provider} ({role}) live call", f"{type(e).__name__}: {str(e)[:200]}")


def get(url, timeout=90):
    t = time.time()
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, json.loads(r.read()), int((time.time() - t) * 1000)


def check_live(url):
    url = url.rstrip("/")
    try:
        st, body, ms = get(url + "/health")
        line(st == 200 and body == {"status": "ok"}, "live /health", f"{st} {body} {ms} ms")
    except Exception as e:  # noqa: BLE001
        line(False, "live /health", str(e)[:200])
        return
    try:
        st, v, ms = get(url + "/version", 30)
        try:
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
            main = subprocess.check_output(["git", "rev-parse", "origin/main"], cwd=ROOT, text=True).strip()
        except Exception:  # noqa: BLE001
            head = main = "?"
        line(v.get("commit") == main or None, "deployed commit", f"live {v.get('commit','?')[:7]} / origin/main {main[:7]} / local HEAD {head[:7]}")
        envp, prim = v.get("env_present", {}), v.get("primary", "gemini")
        need = ["GROQ_API_KEY"] if prim == "groq" else ["GEMINI_API_KEY", "GEMINI_MODEL"]
        line(all(envp.get(k) for k in need), f"live env (primary={prim})", json.dumps(envp))
        degraded = {c: n for c, n in v.get("counts", {}).items() if any(k != "ok" for k in n)}
        line(not degraded or None, "live degradation counters", json.dumps(degraded) if degraded else "none")
    except Exception as e:  # noqa: BLE001
        line(None, "live /version", str(e)[:200])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="deployed base URL, e.g. https://gigo-night-watch.onrender.com")
    ap.add_argument("--no-gemini", "--no-llm", action="store_true")
    a = ap.parse_args()
    load_dotenv()
    check_python()
    check_pins()
    check_env()
    if not a.no_gemini:
        check_providers()
    if a.url:
        check_live(a.url)
    print(f"\n{'ALL GREEN' if not failures else f'{failures} FAILURE(S)'}")
    sys.exit(1 if failures else 0)
