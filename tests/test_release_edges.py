"""Targeted HTTP regressions for compiler failure and concurrent duplicates."""

import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest

from tests.replay import replay_night, report
from tests.test_nights import local_server

NIGHTS = Path(__file__).with_name("nights")
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
COMPILE_ERROR = {"error": "COMPILATION_FAILED"}


def samples():
    deliveries = json.loads((NIGHTS / "ledger_basic.json").read_text(encoding="utf-8"))["deliveries"]
    return (deliveries[i]["event"] for i in (0, 3, -1))


def entry(sample, seq, body, status=200, *, wave="seq", **fields):
    ts = f"2026-12-10T22:{seq:02d}:00+06:00"
    return {"event": {**sample, "seq": seq, "ts": ts, "received_at": ts, **fields},
            "wave": wave, "status": status, "body": body}


def money(balance, *, hold=False):
    return {"decision": "HOLD" if hold else "APPROVE",
            "reason_codes": ["SOCIAL_ENGINEERING_SCAM" if hold else "NONE"],
            "matched_rules": ["R-H"] if hold else [], "actions": [], "facts": {},
            "balance_after": balance}


async def run(local_server, name, deliveries, waves=()):
    async with httpx.AsyncClient(base_url=local_server, timeout=None, trust_env=False) as client:
        results = await replay_night({"waves": waves, "deliveries": deliveries}, client, fresh=True)
    assert all(not row.errors for row in results), report(name, results)
    return results


@pytest.mark.asyncio
async def test_compile_failure_consumes_sequence_and_preserves_active_rules(local_server):
    start, transfer, end = samples()
    start["config"]["accounts"][0]["balance"] = 5000
    hold_night = json.loads((NIGHTS / "hold_verdicts.json").read_text(encoding="utf-8"))
    good_rules = hold_night["deliveries"][0]["event"]["config"]["rules"]
    bad_rules = deepcopy(good_rules)
    bad_rules["rules"][0]["text"] = "An intentionally absent offline translation fixture."
    start["config"]["rules"] = bad_rules
    update = {"session_id": start["session_id"], "type": "RULES_UPDATE"}
    failed_start = entry(start, 1, COMPILE_ERROR, 422)
    failed_update = entry(update, 4, COMPILE_ERROR, 422, rules=bad_rules)
    await run(local_server, "fixture_compile_failure", [
        failed_start,
        {**failed_start, "wave": "dup"},
        entry(transfer, 2, money(4900), amount=100),  # Failed start retains the session and default.
        entry(update, 3, ACK, rules=good_rules),
        failed_update,
        {**failed_update, "wave": "dup"},
        entry(transfer, 5, money(3900, hold=True), amount=1000),  # Failed update retains the live rule.
        entry(end, 6, ACK),
    ])


@pytest.mark.asyncio
async def test_concurrent_duplicates_park_and_debit_once(local_server):
    start, transfer, end = samples()  # Starts with 1000 and no rules.
    later = {**entry(transfer, 3, money(300), wave="ooo", amount=500), "block": 0, "delay_ms": 0}
    duplicate = {**deepcopy(later), "delay_ms": 25}
    conflict = {**entry(transfer, 3, {"error": "PAYLOAD_MISMATCH"}, 409, wave="ooo", amount=501),
                "block": 0, "delay_ms": 50}
    earlier = {**entry(transfer, 2, money(800), wave="ooo", amount=200), "block": 0, "delay_ms": 100}
    results = await run(local_server, "concurrent_duplicates", [
        entry(start, 1, ACK),
        earlier, later, duplicate, conflict,
        entry(transfer, 4, money(0), amount=300),
        entry(end, 5, ACK),
    ], waves=[{"kind": "ooo", "order": [3, 3, 3, 2]}])
    assert results[1].body == results[2].body


@pytest.mark.asyncio
async def test_exact_funds_hold_blocks_next_debit_until_release(local_server):
    start, transfer, end = samples()
    hold_night = json.loads((NIGHTS / "hold_verdicts.json").read_text(encoding="utf-8"))
    start["config"]["rules"] = hold_night["deliveries"][0]["event"]["config"]["rules"]
    verdict = {"session_id": start["session_id"], "type": "ANALYST_VERDICT", "ref_seq": 2, "verdict": "FRAUD"}
    insufficient = {**money(0), "decision": "DECLINE", "reason_codes": ["INSUFFICIENT_FUNDS"]}
    await run(local_server, "exact_funds_hold", [
        entry(start, 1, ACK),
        entry(transfer, 2, money(0, hold=True), amount=1000),
        entry(transfer, 3, insufficient, amount=1),
        entry(verdict, 4, ACK),
        entry(transfer, 5, money(1), amount=999),
        entry(transfer, 6, money(0), amount=1),
        entry(end, 7, ACK),
    ])
