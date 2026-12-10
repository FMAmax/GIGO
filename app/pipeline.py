"""Turn one in-order, valid event into (status, body). Owner: Member 1.

Problem Statement §8 (responses), §10 (bank mechanics). Called by the sequencer strictly one event at a
time per session, in seq order, so balances can never be double-spent.
"""
import asyncio
import logging

from app import diag
from app._compat import MISSING, CompilationFailed, build_explanation, evaluate_ruleset, facts_read
from app.features import compute_fact
from app.session import MONEY_IN, MONEY_OUT, Session
from app.timeutil import hour_key

log = logging.getLogger("nightwatch.pipeline")
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
COMPILE_FAILED = (422, {"error": "COMPILATION_FAILED"})


def ack():
    return 200, dict(ACK, reason_codes=["NONE"], matched_rules=[], actions=[])


async def _await_compile(task):
    try:
        return await task
    except CompilationFailed as e:
        diag.record("compile", "failed", str(e))
        return None
    except asyncio.TimeoutError:
        diag.record("compile", "timeout", "")
        return None
    except Exception as e:  # noqa: BLE001 - any compiler crash is a 422, never a 500
        diag.record("compile", "crash", f"{type(e).__name__}: {e}")
        return None


async def apply(session: Session, event: dict, compile_task=None):
    typ = event["type"]
    try:
        if typ in ("SESSION_START", "RULES_UPDATE"):
            compiled = await _await_compile(compile_task) if compile_task is not None else None
            if compiled is None:
                return COMPILE_FAILED          # SESSION_START: night exists, no rules; UPDATE: keep previous
            session.ruleset = compiled
            return ack()
        if typ in MONEY_IN:
            return _money_in(session, event)
        if typ in MONEY_OUT:
            return _money_out(session, event)
        if typ == "ANALYST_VERDICT":
            _verdict(session, event)
        return ack()
    finally:
        session.history.append(event)
        session.by_seq[event["seq"]] = event


def _money_body(decision, reasons, matched, actions, balance_after, facts, explanation):
    return {"decision": decision, "reason_codes": reasons, "matched_rules": matched, "actions": actions,
            "balance_after": balance_after, "facts": facts, "explanation": explanation}


def _money_in(session, ev):
    acct, amt = ev["account_id"], ev["amount"]
    session.balance[acct] += amt                      # credited even into a frozen account
    session.decision_by_seq[ev["seq"]] = "APPROVE"
    bal = session.balance[acct]
    return 200, _money_body("APPROVE", ["NONE"], [], [], bal, {},
                            f"APPROVE: incoming {ev['type']} of {amt} Taka credited; no rules apply to money coming in.")


def _decline_system(session, ev, code, why):
    session.decision_by_seq[ev["seq"]] = "DECLINE"
    bal = session.balance[ev["account_id"]]
    return 200, _money_body("DECLINE", [code], [], [], bal, {}, f"DECLINE ({code}): {why}")


def _money_out(session, ev):
    acct, amt, seq = ev["account_id"], ev["amount"], ev["seq"]
    # step 2: frozen
    if acct in session.frozen:
        return _decline_system(session, ev, "ACCOUNT_FROZEN", f"account {acct} is frozen.")
    # step 3: funds
    if session.balance[acct] < amt:
        return _decline_system(session, ev, "INSUFFICIENT_FUNDS",
                               f"available balance {session.balance[acct]} is lower than {amt}.")
    # step 4: rule engine
    compiled = session.ruleset
    if compiled is None:
        d = session.default
        res = {"decision": d["decision"], "reason_codes": [d["reason"]], "matched_rules": [], "freeze": False}
        facts = {}
    else:
        cache = {}

        def get_fact(name):
            if name not in cache:
                cache[name] = compute_fact(name, ev, session)
            return cache[name]

        res = evaluate_ruleset(compiled, get_fact)
        facts = {}
        for name in facts_read(compiled):
            v = get_fact(name)
            facts[name] = None if v is MISSING else v
    decision, reasons, matched = res["decision"], list(res["reason_codes"]), list(res["matched_rules"])
    # step 5: hold capacity (per Dhaka clock hour of the event's ts)
    if decision == "HOLD":
        hk = hour_key(ev["ts"])
        cap = session.config["hold_capacity_per_hour"]
        if session.hold_used[hk] >= cap:
            decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
        else:
            session.hold_used[hk] += 1
    # step 6: freeze
    actions = []
    if decision == "DECLINE" and res.get("freeze"):
        actions = [{"type": "FREEZE", "account_id": acct}]
        session.frozen.add(acct)
    # step 7: apply money
    receiver = None
    if ev["type"] == "TRANSFER" and ev.get("rail") == "INTERNAL":
        receiver = (ev.get("counterparty") or {}).get("account_id")
    if decision == "APPROVE":
        session.balance[acct] -= amt
        if receiver in session.balance:
            session.balance[receiver] += amt
    elif decision == "HOLD":
        session.balance[acct] -= amt
        session.holds[seq] = {"account_id": acct, "amount": amt, "receiver": receiver}
    session.decision_by_seq[seq] = decision
    bal = session.balance[acct]
    expl = build_explanation(decision, matched, reasons, facts)
    return 200, _money_body(decision, reasons, matched, actions, bal, facts, expl)


def _verdict(session, ev):
    ref, verdict = ev["ref_seq"], ev["verdict"]
    hold = session.holds.pop(ref, None) if isinstance(ref, int) else None
    if hold is not None:
        if verdict == "FRAUD":
            session.balance[hold["account_id"]] += hold["amount"]          # released
        elif verdict == "LEGIT":
            if hold["receiver"] in session.balance:                         # captured (+ INTERNAL credit)
                session.balance[hold["receiver"]] += hold["amount"]
        else:                                                               # unknown verdict: keep hold open
            session.holds[ref] = hold
    if verdict == "FRAUD":
        target = session.by_seq.get(ref)
        if target is not None and target["type"] == "TRANSFER":
            payee = (target.get("counterparty") or {}).get("account_id")
            if payee is not None:
                session.confirmed_fraud_payees.add(payee)
