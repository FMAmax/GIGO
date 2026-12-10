import asyncio
import json
import time
from copy import deepcopy

import httpx
import pytest

from tests.replay import compare, replay_night

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
TRANSFER = {
    "decision": "HOLD", "reason_codes": ["ACCOUNT_TAKEOVER", "MULE_ACTIVITY"],
    "matched_rules": ["R-1", "R-2"], "actions": [], "balance_after": 65000,
    "facts": {"counterparty.is_new": True, "f.mins_since_sim_swap": None},
}


def delivery(seq, *, kind="seq", **extra):
    return {"wave": kind, "event": {"session_id": "S-test", "seq": seq, "type": "LOGIN"},
            "status": 200, "body": ACK, **extra}


def test_matching_response_ignores_explanation_wording():
    expected = {"event": {"type": "TRANSFER"}, "status": 200, "body": TRANSFER}
    assert compare(expected, 200, {**TRANSFER, "explanation": "An independent explanation."}) == []


@pytest.mark.parametrize(("change", "field"), [
    ({"decision": "APPROVE"}, "decision"),
    ({"balance_after": 64999}, "balance_after"),
    ({"balance_after": 65000.0}, "balance_after"),
    ({"facts": {"counterparty.is_new": True}}, "facts (facts/features).f.mins_since_sim_swap"),
    ({"facts": {**TRANSFER["facts"], "counterparty.is_new": 1}}, "facts (facts/features).counterparty.is_new"),
    ({"matched_rules": ["R-2", "R-1"]}, "matched_rules"),
    ({"explanation": "  "}, "explanation"),
])
def test_rejects_wrong_money_response(change, field):
    expected = {"event": {"type": "TRANSFER"}, "status": 200, "body": TRANSFER}
    actual = {**TRANSFER, "explanation": "Held by rule.", **change}
    assert any(error.startswith(field) for error in compare(expected, 200, actual))


def test_rejects_wrong_error_code_and_status():
    expected = {"status": 409, "body": {"error": "STALE_SEQ"}}
    assert compare(expected, 409, {"error": "STALE_SEQ"}) == []
    errors = compare(expected, 400, {"error": "INVALID_FIELD"})
    assert len(errors) == 2
    assert "expected 409, got 400" in errors[0]
    assert 'expected "STALE_SEQ", got "INVALID_FIELD"' in errors[1]


@pytest.mark.asyncio
async def test_wave_dispatches_in_metadata_order_and_keeps_duplicate_payloads():
    night = {"waves": [{"kind": "ooo", "order": [4, 3]}], "deliveries": [
        delivery(1), delivery(3, kind="ooo", block=0, delay_ms=75),
        delivery(4, kind="ooo", block=0, delay_ms=0), delivery(4, kind="dup"),
    ]}
    original = deepcopy(night)
    seen = []
    seq_three_arrived = asyncio.Event()

    async def respond(request):
        event = json.loads(request.content)
        seen.append((event, time.monotonic()))
        if event["seq"] == 3:
            seq_three_arrived.set()
        if event["seq"] == 4:
            await seq_three_arrived.wait()
        return httpx.Response(200, json=ACK)

    async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(respond)) as client:
        results = await replay_night(night, client, fresh=True, limit_s=1)
        second = await replay_night(night, client, fresh=True, limit_s=1)
    assert all(not result.errors for result in [*results, *second])
    assert [event["seq"] for event, _ in seen] == [1, 4, 3, 4] * 2
    assert seen[2][1] - seen[1][1] >= 0.06
    assert seen[1][0] == seen[3][0]
    assert len({row.session for row in results}) == 1
    assert results[0].session != second[0].session
    assert night == original


@pytest.mark.asyncio
async def test_identical_duplicate_requires_original_response():
    first = {"event": {"type": "TRANSFER", "session_id": "s", "seq": 2},
             "status": 200, "body": TRANSFER, "wave": "seq"}
    explanations = iter(["Original explanation", "A new explanation"])

    def respond(request):
        return httpx.Response(200, json={**TRANSFER, "explanation": next(explanations)})

    async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(respond)) as client:
        original, duplicate = await replay_night({"deliveries": [first, {**first, "wave": "dup"}]}, client)
    assert not original.errors
    assert any(error.startswith("cached response (idempotency).explanation") for error in duplicate.errors)


@pytest.mark.asyncio
async def test_reports_timeout():
    async def respond(request):
        await asyncio.sleep(1)
        return httpx.Response(200, json=ACK)

    async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(respond)) as client:
        [result] = await replay_night({"deliveries": [delivery(1)]}, client, limit_s=0.03)
    assert result.status is None
    assert any(error.startswith("timeout") for error in result.errors)
