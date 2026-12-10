"""Replay spec-derived Night Watch fixtures over HTTP.

For custom nights, delivery-level delay_ms is a wait before a sequential send
or an offset from the start of an ooo block. Event timestamps are simulated
bank data. Use raw_body for malformed JSON, with an optional event for labels.
"""

import argparse
import asyncio
import glob
import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx

LIMIT_S = 8.0
SLOW_S = 2.0
MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
FIELDS = {"decision": "rules/ledger", "reason_codes": "rules/ledger",
          "matched_rules": "rules", "actions": "consequences", "balance_after": "ledger"}
ABSENT = object()


@dataclass
class Result:
    session: str | None
    seq: int | None
    event_type: str
    status: int | None
    body: object
    seconds: float
    errors: list[str]


def _display(value):
    return "<missing>" if value is ABSENT else json.dumps(value, ensure_ascii=True)


def _diff(expected, actual, field):
    if type(expected) is type(actual):
        if isinstance(expected, dict):
            return [error for key in sorted(expected.keys() | actual.keys())
                    for error in _diff(expected.get(key, ABSENT), actual.get(key, ABSENT),
                                       f"{field}.{key}")]
        if isinstance(expected, list) and len(expected) == len(actual):
            return [error for i, (left, right) in enumerate(zip(expected, actual))
                    for error in _diff(left, right, f"{field}[{i}]")]
        if expected == actual:
            return []
    return [f"{field}: expected {_display(expected)}, got {_display(actual)}"]


def compare(delivery, status, body):
    expected_status, expected = delivery["status"], delivery["body"]
    errors = _diff(expected_status, status, "HTTP status (validation/ordering)")
    if not isinstance(body, dict):
        return errors + [f"body: expected a JSON object, got {_display(body)}"]
    if expected_status != 200:
        return errors + _diff(expected["error"], body.get("error", ABSENT), "error (validation/ordering)")
    event_type = delivery["event"]["type"]
    money = event_type in MONEY_IN or event_type in MONEY_OUT
    for field, dimension in FIELDS.items():
        actual = body.get(field, ABSENT)
        if field == "balance_after" and not money:
            if actual is not ABSENT:
                errors.extend(_diff(None, actual, "balance_after (ledger)"))
        else:
            errors.extend(_diff(expected[field], actual, f"{field} ({dimension})"))
    reaches_rules = event_type in MONEY_OUT and expected["reason_codes"] not in (
        ["ACCOUNT_FROZEN"], ["INSUFFICIENT_FUNDS"],
    )
    expected_facts = expected["facts"] if reaches_rules else expected.get("facts", {})
    actual_facts = body.get("facts", ABSENT if reaches_rules or expected_facts else {})
    if isinstance(actual_facts, dict):
        # The compiler uses unknown.* for phrases outside the keyword table. Null echoes
        # for those names are optional under Problem Statement §8.2.
        actual_facts = {name: value for name, value in actual_facts.items()
                        if not (name.startswith("unknown.") and value is None and name not in expected_facts)}
    errors.extend(_diff(expected_facts, actual_facts, "facts (facts/features)"))
    explanation = body.get("explanation", ABSENT)
    if money and (not isinstance(explanation, str) or not explanation.strip()):
        errors.append(f"explanation: expected a nonempty string, got {_display(explanation)}")
    return errors


async def _send(client, delivery, delay_ms, suffix, limit_s):
    await asyncio.sleep(delay_ms / 1000)
    event = delivery.get("event", {}).copy()
    if suffix and isinstance(event.get("session_id"), str):
        event["session_id"] += suffix
    if "raw_body" in delivery:
        request = {"content": delivery["raw_body"], "headers": {"Content-Type": "application/json"}}
    else:
        request = {"json": event}
    status, body = None, None
    start = time.monotonic()
    try:
        async with asyncio.timeout(limit_s):
            response = await client.post("/decide", **request)
        status = response.status_code
    except (TimeoutError, httpx.TimeoutException):
        errors = [f"timeout: expected HTTP {delivery['status']} within {limit_s:g} s, got no complete response"]
    except httpx.RequestError as exc:
        errors = [f"transport: expected HTTP {delivery['status']}, got {type(exc).__name__}"]
    elapsed = time.monotonic() - start
    if status is not None:
        try:
            body = response.json()
        except (ValueError, UnicodeError):
            errors = [f"body: expected JSON and HTTP {delivery['status']}, got invalid JSON"]
        else:
            errors = compare(delivery, status, body)
    if elapsed >= limit_s:
        errors.append(f"latency: expected under {limit_s:g} s, got {elapsed:.3f} s")
    minimum_ms = delivery.get("min_latency_ms", 0)
    if elapsed * 1000 < minimum_ms:
        errors.append(f"latency (ordering): expected at least {minimum_ms} ms, got {elapsed * 1000:.1f} ms")
    return Result(event.get("session_id"), event.get("seq"), event.get("type", "RAW"),
                  status, body, elapsed, errors)


def _ordered_wave(wave, deliveries):
    if wave["kind"] != "ooo":
        raise ValueError(f"expected ooo wave, got {wave['kind']!r}")
    pending = list(deliveries)
    for index, seq in enumerate(wave["order"]):
        for offset, delivery in enumerate(pending):
            if delivery["event"]["seq"] == seq:
                yield pending.pop(offset), index * 50
                break
        else:
            raise ValueError(f"wave order names seq {seq!r} without a matching delivery")
    if pending:
        raise ValueError("wave order leaves deliveries unscheduled")


async def replay_night(night, client, *, fresh=False, limit_s=LIMIT_S):
    suffix = f"-{uuid.uuid4().hex}" if fresh else ""
    deliveries = night["deliveries"]
    results, seen_blocks = [], set()
    originals = {}

    def record(delivery, result):
        if not result.errors and result.status in (200, 422):
            payload = json.dumps(delivery["event"], sort_keys=True)
            original = originals.setdefault(payload, result)
            if delivery["wave"] == "dup" and original is not result:
                result.errors.extend(_diff(original.body, result.body, "cached response (idempotency)"))
        results.append(result)

    for delivery in deliveries:
        kind = delivery["wave"]
        if kind == "ooo":
            block = delivery["block"]
            if block in seen_blocks:
                continue
            if type(block) is not int or not 0 <= block < len(night["waves"]):
                raise ValueError(f"invalid wave block {block!r}")
            seen_blocks.add(block)
            members = [item for item in deliveries if item["wave"] == "ooo" and item["block"] == block]
            ordered = list(_ordered_wave(night["waves"][block], members))
            offsets = [item.get("delay_ms", default) for item, default in ordered]
            if any(b < a or b - a > 100 for a, b in zip(offsets, offsets[1:])):
                raise ValueError(f"wave {block} arrival offsets must follow wave order and be at most 100 ms apart")
            wave_results = await asyncio.gather(*(_send(client, item, delay, suffix, limit_s)
                                                  for (item, _), delay in zip(ordered, offsets)))
            for (item, _), result in zip(ordered, wave_results):
                record(item, result)
        elif kind in {"seq", "dup", "late"}:
            delay = delivery.get("delay_ms", 4000 if kind == "late" else 0)
            if kind == "late" and delay < 4000:
                raise ValueError("a late delivery must wait at least 4000 ms")
            record(delivery, await _send(client, delivery, delay, suffix, limit_s))
        elif kind != "drop":
            raise ValueError(f"unsupported delivery wave {kind!r}")
    if not results:
        raise ValueError("night contains no deliveries to check")
    return results


def report(night, results):
    rows = []
    for result in results:
        outcome = "FAIL" if result.errors else "PASS"
        slow = " SLOW" if result.seconds > SLOW_S else ""
        row = (f"{outcome} {night} session={result.session} seq={result.seq} {result.event_type} "
               f"HTTP={result.status} {result.seconds * 1000:.1f} ms{slow}")
        if result.errors:
            row += " | " + "; ".join(result.errors)
        elif result.event_type in MONEY_IN | MONEY_OUT and result.status == 200:
            row += f" | {result.body['decision']} balance_after={result.body['balance_after']}"
        rows.append(row)
    passed = sum(not result.errors for result in results)
    return "\n".join([*rows, f"{night}: {passed}/{len(results)} passed"])


async def _run(base_url, paths, fresh):
    failed = False
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=None, trust_env=False) as client:
        for path in paths:
            try:
                night = json.loads(path.read_text(encoding="utf-8"))
                results = await replay_night(night, client, fresh=fresh)
            except (KeyError, OSError, TypeError, ValueError) as exc:
                print(f"FAIL {path}: invalid or unreadable fixture ({exc})")
                failed = True
                continue
            print(report(night.get("night", path.stem), results))
            failed |= any(result.errors for result in results)
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("nights", nargs="+")
    args = parser.parse_args()
    paths = [Path(match) for pattern in args.nights for match in (sorted(glob.glob(pattern)) or [pattern])]
    return asyncio.run(_run(args.base_url, paths, args.fresh))


if __name__ == "__main__":
    raise SystemExit(main())
