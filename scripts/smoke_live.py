"""Replay a night (Night 0 format) against any base URL — the deployed one is what counts.

    python scripts/smoke_live.py https://gigo-night-watch.onrender.com [tests/nights/night0.json]

Rewrites session_id to a fresh value, sends `seq` deliveries one by one and `ooo` blocks concurrently in
`waves[block].order`, compares status + decision, reason_codes, matched_rules, actions, balance_after, facts
(ignores explanation). Exits 1 on any mismatch or any response slower than 8 s.
"""
import asyncio
import json
import pathlib
import random
import string
import sys
import time

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIELDS = ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "facts")


def compare(exp_status, exp_body, status, body):
    errs = []
    if status != exp_status:
        errs.append(f"status {status} != {exp_status}")
    if exp_status != 200:
        if body.get("error") != exp_body.get("error"):
            errs.append(f"error {body.get('error')} != {exp_body.get('error')}")
        return errs
    for f in FIELDS:
        if f in exp_body and body.get(f) != exp_body[f]:
            errs.append(f"{f}: got {json.dumps(body.get(f))} want {json.dumps(exp_body[f])}")
    if "balance_after" in exp_body and not body.get("explanation"):
        errs.append("explanation missing on money event")
    return errs


async def main(base, path):
    night = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    suffix = "-smoke-" + "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    dels = night["deliveries"]
    for d in dels:
        d["event"]["session_id"] += suffix
    fails, slow = 0, 0
    async with httpx.AsyncClient(base_url=base.rstrip("/"), timeout=10) as c:
        r = await c.get("/health")
        print(f"/health {r.status_code} {r.text}")

        async def send(d, delay=0.0):
            await asyncio.sleep(delay)
            t = time.time()
            r = await c.post("/decide", json=d["event"])
            ms = int((time.time() - t) * 1000)
            try:
                body = r.json()
            except ValueError:
                body = {"_raw": r.text[:200]}
            return d, r.status_code, body, ms

        i = 0
        while i < len(dels):
            d = dels[i]
            if d.get("wave") == "ooo":
                block = d.get("block", 0)
                group = [x for x in dels[i:] if x.get("wave") == "ooo" and x.get("block", 0) == block]
                order = night["waves"][block]["order"]
                group.sort(key=lambda x: order.index(x["event"]["seq"]))
                results = await asyncio.gather(*(send(x, 0.05 * k) for k, x in enumerate(group)))
                i += len(group)
            else:
                results = [await send(d)]
                i += 1
            for dd, st, body, ms in results:
                errs = compare(dd["status"], dd["body"], st, body)
                slow += ms > 8000
                fails += bool(errs) or ms > 8000
                print(f"{'PASS' if not errs and ms <= 8000 else 'FAIL'} seq={dd['event']['seq']:<3} "
                      f"{dd['event']['type']:<15} {ms:>5} ms {'; '.join(errs)}")
    print(f"\n{len(dels) - fails}/{len(dels)} passed, {slow} slow (>8 s)")
    return 1 if fails else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    default = ROOT / "tests" / "nights" / "night0.json"
    sys.exit(asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else default)))
