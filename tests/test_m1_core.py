"""Member 1's own checks for ordering, idempotency, gaps, ledger and the rush. Member 3 owns the full suite."""
import asyncio
import copy
import json
import pathlib
import uuid

import httpx
import pytest

from app.main import app

ROOT = pathlib.Path(__file__).resolve().parent.parent
NIGHT0 = json.loads((ROOT / "tests" / "nights" / "night0.json").read_text(encoding="utf-8"))
FIELDS = ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "facts")


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def night0_events(sid):
    evs = [copy.deepcopy(d) for d in NIGHT0["deliveries"]]
    for d in evs:
        d["event"]["session_id"] = sid
    return evs


def check(d, r):
    assert r.status_code == d["status"], (d["event"]["seq"], r.text)
    body = r.json()
    for f in FIELDS:
        if f in d["body"]:
            assert body.get(f) == d["body"][f], (d["event"]["seq"], f, body.get(f), d["body"][f])


@pytest.mark.asyncio
async def test_night0_in_grader_order():
    sid = "T-" + uuid.uuid4().hex[:6]
    dels = {d["event"]["seq"]: d for d in night0_events(sid)}
    async with client() as c:
        for s in (1, 2):
            check(dels[s], await c.post("/decide", json=dels[s]["event"]))
        r4, r3 = await asyncio.gather(c.post("/decide", json=dels[4]["event"]),
                                      c.post("/decide", json=dels[3]["event"]))
        check(dels[4], r4)
        check(dels[3], r3)
        for s in (5, 6, 7):
            check(dels[s], await c.post("/decide", json=dels[s]["event"]))
        # duplicate of seq 6 -> identical answer; changed payload -> 409
        r = await c.post("/decide", json=dels[6]["event"])
        check(dels[6], r)
        bad = copy.deepcopy(dels[6]["event"])
        bad["amount"] = 1
        r = await c.post("/decide", json=bad)
        assert r.status_code == 409 and r.json() == {"error": "PAYLOAD_MISMATCH"}


def start(sid, balance=10000, cap=5, rules=None):
    return {"session_id": sid, "seq": 1, "type": "SESSION_START", "ts": "2026-12-10T22:00:00+06:00",
            "received_at": "2026-12-10T22:00:00+06:00",
            "config": {"night_start": "2026-12-10T22:00:00+06:00", "night_end": "2026-12-11T04:00:00+06:00",
                       "hold_capacity_per_hour": cap, "gap_timeout_ms": 300,
                       "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": balance},
                                    {"account_id": "A-2", "customer_id": "C-2", "balance": 0}],
                       "rules": rules or {"version": "R", "default": {"decision": "APPROVE", "reason": "NONE"},
                                          "rules": []}}}


CUST = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 100,
        "last_active_days": 1, "avg_monthly_out": 1000, "home_geo": "Dhaka"}


def transfer(sid, seq, amount, minute=10, rail="NPSB", to="X-9"):
    ts = f"2026-12-10T22:{minute:02d}:00+06:00"
    return {"session_id": sid, "seq": seq, "type": "TRANSFER", "ts": ts, "received_at": ts, "customer": CUST,
            "account_id": "A-1", "amount": amount, "rail": rail, "device_id": "D-1", "geo": "Dhaka",
            "counterparty": {"account_id": to, "bank": "B", "name": "N", "first_seen": None}}


@pytest.mark.asyncio
async def test_gap_then_stale():
    sid = "T-" + uuid.uuid4().hex[:6]
    async with client() as c:
        assert (await c.post("/decide", json=start(sid))).status_code == 200
        r3 = await c.post("/decide", json=transfer(sid, 3, 100, 12))   # seq 2 lost -> given up after 300 ms
        assert r3.status_code == 200 and r3.json()["balance_after"] == 9900
        r2 = await c.post("/decide", json=transfer(sid, 2, 100, 11))   # late copy
        assert r2.status_code == 409 and r2.json() == {"error": "STALE_SEQ"}


@pytest.mark.asyncio
async def test_rush_never_overspends():
    sid = "T-" + uuid.uuid4().hex[:6]
    async with client() as c:
        await c.post("/decide", json=start(sid, balance=10000))
        evs = [transfer(sid, s, 1000, 10 + s % 40) for s in range(2, 32)]
        evs = [dict(e, ts=f"2026-12-10T22:{10 + i // 60:02d}:{i % 60:02d}+06:00",
                    received_at=f"2026-12-10T22:{10 + i // 60:02d}:{i % 60:02d}+06:00")
               for i, e in enumerate(evs)]
        rs = await asyncio.gather(*(c.post("/decide", json=e) for e in reversed(evs)))
        bodies = [r.json() for r in rs]
        assert sum(b["decision"] == "APPROVE" for b in bodies) == 10
        assert sum(b["reason_codes"] == ["INSUFFICIENT_FUNDS"] for b in bodies) == 20
        assert min(b["balance_after"] for b in bodies) == 0


@pytest.mark.asyncio
async def test_internal_credit_and_frozen_unknowns():
    sid = "T-" + uuid.uuid4().hex[:6]
    async with client() as c:
        await c.post("/decide", json=start(sid, balance=5000))
        r = await c.post("/decide", json=transfer(sid, 2, 2000, 10, rail="INTERNAL", to="A-2"))
        assert r.json()["decision"] == "APPROVE" and r.json()["balance_after"] == 3000
        sal = {"session_id": sid, "seq": 3, "type": "SALARY_CREDIT", "ts": "2026-12-10T22:20:00+06:00",
               "received_at": "2026-12-10T22:20:00+06:00", "customer": dict(CUST, id="C-2"),
               "account_id": "A-2", "amount": 500, "source": "ACME"}
        r = await c.post("/decide", json=sal)
        assert r.json()["decision"] == "APPROVE" and r.json()["balance_after"] == 2500
        r = await c.post("/decide", json=dict(transfer("NOPE", 2, 1), session_id="NOPE"))
        assert r.status_code == 400 and r.json() == {"error": "UNKNOWN_SESSION"}


# ---- pipeline mechanics with a pre-compiled ruleset (no compiler involved) ----
from app.pipeline import apply  # noqa: E402
from app.session import Session  # noqa: E402


def compiled(rules):
    return {"version": "T", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": rules}


HOLD_BIG = {"id": "R-H", "priority": 10, "enabled": True,
            "when": {"fact": "event.amount", "op": "gte", "value": 1000},
            "then": {"decision": "HOLD", "reason": "SOCIAL_ENGINEERING_SCAM", "freeze": False}, "stop": False}
DECL_HUGE = {"id": "R-D", "priority": 5, "enabled": True,
             "when": {"fact": "event.amount", "op": "gte", "value": 4000},
             "then": {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": True}, "stop": True}


def verdict(sid, seq, ref, v, minute):
    ts = f"2026-12-10T22:{minute:02d}:00+06:00"
    return {"session_id": sid, "seq": seq, "type": "ANALYST_VERDICT", "ts": ts, "received_at": ts,
            "ref_seq": ref, "verdict": v}


@pytest.mark.asyncio
async def test_hold_capacity_verdicts_freeze_confirmed_fraud():
    s = Session("P", start("P", balance=10000, cap=1)["config"])
    s.ruleset = compiled([HOLD_BIG, DECL_HUGE])
    st, b = await apply(s, transfer("P", 2, 1500, 10))           # HOLD, capacity 1 used
    assert (b["decision"], b["reason_codes"], b["balance_after"]) == ("HOLD", ["SOCIAL_ENGINEERING_SCAM"], 8500)
    st, b = await apply(s, transfer("P", 3, 1200, 20))           # same hour, capacity gone
    assert (b["decision"], b["reason_codes"], b["matched_rules"], b["balance_after"]) == \
        ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["R-H"], 7300)
    await apply(s, verdict("P", 4, 2, "FRAUD", 25))               # releases 1500, marks X-9
    assert s.available("A-1") == 8800 and "X-9" in s.confirmed_fraud_payees
    await apply(s, verdict("P", 5, 2, "FRAUD", 26))               # repeated -> nothing
    assert s.available("A-1") == 8800
    st, b = await apply(s, transfer("P", 6, 5000, 30))           # DECLINE + freeze, stop
    assert b["decision"] == "DECLINE" and b["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert b["matched_rules"] == ["R-D"] and b["balance_after"] == 8800
    st, b = await apply(s, transfer("P", 7, 10, 31))
    assert (b["decision"], b["reason_codes"], b["matched_rules"], b["facts"]) == \
        ("DECLINE", ["ACCOUNT_FROZEN"], [], {})


@pytest.mark.asyncio
async def test_features_windows_and_facts():
    s = Session("F", start("F")["config"])
    s.ruleset = compiled([{"id": "R-F", "priority": 1, "enabled": True,
                           "when": {"all": [{"fact": "f.out_count_10m", "op": "gte", "value": 2},
                                            {"fact": "f.out_sum_30m_inc", "op": "gte", "value": 0},
                                            {"fact": "counterparty.mins_since_beneficiary_add", "op": "is_missing"},
                                            {"fact": "event.amount", "op": "gt", "value": 0}]},
                           "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False}, "stop": False}])
    await apply(s, transfer("F", 2, 100, 0))
    await apply(s, transfer("F", 3, 100, 5))
    st, b = await apply(s, transfer("F", 4, 100, 10))   # both earlier ones in [22:00, 22:10] inclusive
    assert b["facts"] == {"f.out_count_10m": 2, "f.out_sum_30m_inc": 300,
                          "counterparty.mins_since_beneficiary_add": None}
    assert b["decision"] == "HOLD"


def test_fact_name_repair():
    from app.factnames import repair
    c = {"rules": [{"id": "R", "when": {"all": [{"fact": "failed_logins_45m", "op": "gte", "value": 2},
                                                 {"not": {"fact": "mins_since_sim_swap", "op": "gt", "value": 60}},
                                                 {"fact": "is_new", "op": "eq", "value": True},
                                                 {"fact": "event.amount", "op": "gte", "value": 1},
                                                 {"fact": "risk_score", "op": "gte", "value": 80}]}}]}
    leaves = repair(c)["rules"][0]["when"]["all"]
    assert [leaves[0]["fact"], leaves[1]["not"]["fact"], leaves[2]["fact"], leaves[3]["fact"], leaves[4]["fact"]] == \
        ["f.failed_logins_45m", "f.mins_since_sim_swap", "counterparty.is_new", "event.amount", "risk_score"]


def test_reason_codes_only_from_winning_decision():
    """Organizer clarification 10 Dec: strictest decision wins; reasons only from rules with that decision."""
    from app._compat import evaluate_ruleset

    def rule(i, p, d, r, stop=False):
        return {"id": i, "priority": p, "enabled": True, "when": {"all": []},
                "then": {"decision": d, "reason": r, "freeze": False}, "stop": stop}
    res = evaluate_ruleset(compiled([rule("R1", 1, "HOLD", "ACCOUNT_TAKEOVER"), rule("R2", 2, "DECLINE", "MULE_ACTIVITY"),
                                     rule("R3", 3, "APPROVE", "NONE"), rule("R4", 4, "DECLINE", "CARD_TESTING")]),
                           lambda n: None)
    assert res["decision"] == "DECLINE"
    assert res["reason_codes"] == ["MULE_ACTIVITY", "CARD_TESTING"]
    assert res["matched_rules"] == ["R1", "R2", "R3", "R4"]


def test_fact_name_repair_wrong_namespace():
    from app.factnames import _fix
    assert _fix("event.counterparty.is_new") == "counterparty.is_new"
    assert _fix("event.counterparty.confirmed_fraud") == "counterparty.confirmed_fraud"
    assert _fix("event.confirmed_fraud") == "counterparty.confirmed_fraud"
    assert _fix("unknown.counterparty.is_new") == "counterparty.is_new"
    assert _fix("event.f.last_memo") == "f.last_memo"
    assert _fix("event.counterparty.first_seen") == "event.counterparty.first_seen"   # real event field kept
    assert _fix("event.memo") == "event.memo"
    assert _fix("unknown.risk_score") == "unknown.risk_score"                         # genuine unknown kept
    assert _fix("event.amount") == "event.amount"
