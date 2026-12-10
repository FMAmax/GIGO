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
    for k in ("GEMINI_API_KEY", "GEMINI_MODEL"):
        line(bool(os.environ.get(k)) or None, f"env {k}", "present" if os.environ.get(k) else "missing (needed for live compile)")


def check_gemini():
    key, model = os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_MODEL")
    if not key or not model:
        line(None, "gemini live call", "skipped (no key/model)")
        return
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)
        t = time.time()
        r = client.models.generate_content(
            model=model,
            contents='Return exactly this JSON object: {"fact": "event.amount", "op": "gte", "value": 50000}',
            config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json"),
        )
        ms = int((time.time() - t) * 1000)
        obj = json.loads(r.text)
        ok = obj == {"fact": "event.amount", "op": "gte", "value": 50000}
        line(ok and (ms < 4000 or None), "gemini live call", f"{model} {ms} ms, json={'exact' if ok else r.text[:80]}")
    except Exception as e:  # noqa: BLE001
        line(False, "gemini live call", f"{type(e).__name__}: {str(e)[:200]}")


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
        line(all(v.get("env_present", {}).values()), "live env vars present", json.dumps(v.get("env_present")))
        degraded = {c: n for c, n in v.get("counts", {}).items() if any(k != "ok" for k in n)}
        line(not degraded or None, "live degradation counters", json.dumps(degraded) if degraded else "none")
    except Exception as e:  # noqa: BLE001
        line(None, "live /version", str(e)[:200])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="deployed base URL, e.g. https://gigo-night-watch.onrender.com")
    ap.add_argument("--no-gemini", action="store_true")
    a = ap.parse_args()
    load_dotenv()
    check_python()
    check_pins()
    check_env()
    if not a.no_gemini:
        check_gemini()
    if a.url:
        check_live(a.url)
    print(f"\n{'ALL GREEN' if not failures else f'{failures} FAILURE(S)'}")
    sys.exit(1 if failures else 0)
