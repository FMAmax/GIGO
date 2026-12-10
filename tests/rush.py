"""Check a 30-request debit burst and five overlapping nights over HTTP."""

import argparse
import asyncio
import json
import random
from pathlib import Path

import httpx

if __package__:
    from .replay import replay_night, report
else:
    from replay import replay_night, report


NIGHTS = Path(__file__).with_name("nights")
SCENARIOS = ("ledger_basic", "hold_verdicts", "internal_transfer", "hold_capacity", "freeze")


def load(name):
    return json.loads((NIGHTS / f"{name}.json").read_text(encoding="utf-8"))


def burst(seed):
    ledger = load("ledger_basic")["deliveries"]
    start, transfer, end = ledger[0], ledger[3], ledger[-1]
    start["event"]["config"]["accounts"][0]["balance"] = 10_000
    deliveries = [start]
    order = list(range(2, 32))
    random.Random(seed).shuffle(order)
    for seq in range(2, 32):
        # The balance is fixed by the first ten sequence numbers that spend 1000.
        approved = seq <= 11
        ts = f"2026-12-10T22:02:{seq:02d}+06:00"
        event = {**transfer["event"], "seq": seq, "amount": 1000, "ts": ts, "received_at": ts}
        body = {"decision": "APPROVE" if approved else "DECLINE",
                "reason_codes": ["NONE" if approved else "INSUFFICIENT_FUNDS"],
                "matched_rules": [], "actions": [], "facts": {},
                "balance_after": (11 - seq) * 1000 if approved else 0}
        deliveries.append({"wave": "ooo", "block": 0, "delay_ms": 0,
                           "event": event, "status": 200, "body": body})
    end["event"]["seq"] = 32
    deliveries.append(end)
    return {"night": f"rush-seed-{seed}", "waves": [{"kind": "ooo", "order": order}],
            "deliveries": deliveries}


async def run(base_url, seed):
    night = burst(seed)
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=None, trust_env=False) as client:
        results = await replay_night(night, client, fresh=True)
        print(report(night["night"], results))
        if any(row.errors for row in results):
            return 1
        print("Burst verified: 10 approvals, 20 insufficient-funds declines, final balance 0")
        concurrent = await asyncio.gather(*(replay_night(load(name), client, fresh=True) for name in SCENARIOS))
    for name, results in zip(SCENARIOS, concurrent):
        print(report(name, results))
    return int(any(row.errors for results in concurrent for row in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    return asyncio.run(run(args.base_url, args.seed))


if __name__ == "__main__":
    raise SystemExit(main())
