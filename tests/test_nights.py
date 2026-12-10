"""Exercise the real application over loopback HTTP with offline rule fixtures."""

import json
import importlib.util
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from tests.replay import replay_night, report

ROOT = Path(__file__).resolve().parents[1]
NIGHTS = sorted((ROOT / "tests" / "nights").glob("*.json"))


@pytest.fixture(scope="module")
def local_server(tmp_path_factory):
    log_path = tmp_path_factory.mktemp("nightwatch") / "uvicorn.log"
    env = {**os.environ, "NW_COMPILER": "fixture", "PYTHONUNBUFFERED": "1"}
    with log_path.open("wb") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", "0", "--workers", "1"],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(timeout=0.5, trust_env=False) as client:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and server.poll() is None:
                    logs = log_path.read_text(encoding="utf-8", errors="replace")
                    address = re.search(r"Uvicorn running on (http://127\.0\.0\.1:\d+)", logs)
                    if address:
                        url = address.group(1)
                        try:
                            health = client.get(url + "/health")
                        except httpx.RequestError:
                            pass
                        else:
                            assert health.status_code == 200 and health.json() == {"status": "ok"}, health.text
                            print(f"/health HTTP {health.status_code} {health.text}")
                            break
                    time.sleep(0.05)
                else:
                    pytest.fail(f"Uvicorn did not become ready (exit={server.poll()}):\n"
                                + log_path.read_text(encoding="utf-8", errors="replace"))
            yield url
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


@pytest.mark.asyncio
@pytest.mark.parametrize("path", NIGHTS, ids=lambda path: path.stem)
async def test_night_over_http(local_server, path):
    if path.stem == "validation" and importlib.util.find_spec("app.validate") is None:
        pytest.skip("production validator is absent from this checkout; replay validation on an integrated build")
    night = json.loads(path.read_text(encoding="utf-8"))
    async with httpx.AsyncClient(base_url=local_server, timeout=None, trust_env=False) as client:
        results = await replay_night(night, client, fresh=True)
    output = report(night["night"], results)
    print(output)
    assert all(not result.errors for result in results), output
