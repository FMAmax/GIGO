"""TEMPORARY stand-ins for Member 2's modules so main runs end-to-end before they land.

Owner: Member 1. Each piece is used ONLY while the real module is missing (see app/_compat.py).
Delete this file once Member 2's validate.py, rules/compiler.py, rules/evaluate.py, explain.py are merged.
"""
import json
import os
import pathlib
import unicodedata

from app import diag
from app.session import MONEY

ROOT = pathlib.Path(__file__).resolve().parent.parent
MISSING = object()

# ---------------------------------------------------------------- evaluator (stand-in for rules/evaluate.py)
SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def _is_int(x):
    return type(x) is int


def _leaf(fact, op, value):
    if op == "is_missing":
        return fact is MISSING or fact is None
    if fact is MISSING or fact is None:
        return False
    if op in ("eq", "neq"):
        if type(fact) is not type(value):
            return False
        return (fact == value) if op == "eq" else (fact != value)
    if op in ("gt", "gte", "lt", "lte"):
        if not (_is_int(fact) and _is_int(value)):
            return False
        return {"gt": fact > value, "gte": fact >= value, "lt": fact < value, "lte": fact <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list):
            return False
        hit = any(type(v) is type(fact) and v == fact for v in value)
        return hit if op == "in" else not hit
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        f = unicodedata.normalize("NFC", fact).lower()
        return any(isinstance(v, str) and unicodedata.normalize("NFC", v).lower() in f for v in value)
    return False


def eval_condition(cond, get_fact):
    if "all" in cond:
        return all(eval_condition(c, get_fact) for c in cond["all"])
    if "any" in cond:
        return any(eval_condition(c, get_fact) for c in cond["any"])
    if "not" in cond:
        return not eval_condition(cond["not"], get_fact)
    return _leaf(get_fact(cond["fact"]), cond["op"], cond.get("value"))


def _ordered(compiled):
    return sorted((r for r in compiled["rules"] if r.get("enabled", True)), key=lambda r: (r["priority"], r["id"]))


def evaluate_ruleset(compiled, get_fact):
    matched = []
    for r in _ordered(compiled):
        if eval_condition(r["when"], get_fact):
            matched.append(r)
            if r.get("stop"):
                break
    if not matched:
        d = compiled["default"]
        return {"decision": d["decision"], "reason_codes": [d["reason"]], "matched_rules": [], "freeze": False}
    decision = max((r["then"]["decision"] for r in matched), key=lambda d: SEVERITY[d])
    # Organizer clarification (10 Dec): reasons come only from matched rules whose decision is the winning one.
    reasons = []
    for r in matched:
        if r["then"]["decision"] == decision and r["then"]["reason"] not in reasons:
            reasons.append(r["then"]["reason"])
    if len(reasons) > 1 and "NONE" in reasons:
        reasons.remove("NONE")
    freeze = any(r["then"]["decision"] == "DECLINE" and r["then"].get("freeze") for r in matched)
    return {"decision": decision, "reason_codes": reasons, "matched_rules": [r["id"] for r in matched], "freeze": freeze}


def _walk(cond, out):
    if "all" in cond or "any" in cond:
        for c in cond.get("all", cond.get("any", [])):
            _walk(c, out)
    elif "not" in cond:
        _walk(cond["not"], out)
    elif "fact" in cond and not cond["fact"].startswith("event.") and cond["fact"] not in out:
        out.append(cond["fact"])


def facts_read(compiled):
    out = []
    for r in _ordered(compiled):
        _walk(r["when"], out)
    return out


# ---------------------------------------------------------------- compiler (stand-in: fixture lookup only)
class CompilationFailed(Exception):
    pass


_N0_ATO02 = {"when": {"all": [
    {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
    {"fact": "counterparty.is_new", "op": "eq", "value": True},
    {"any": [{"fact": "event.amount", "op": "gte", "value": 50000},
             {"fact": "f.out_count_10m", "op": "gte", "value": 1}]}]},
    "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True}, "stop": True}
_N0_ATO03 = {"when": {"all": [
    {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
    {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]},
    "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False}, "stop": False}


def _fixture():
    fx = {}
    n0 = ROOT / "tests" / "nights" / "night0.json"
    if n0.exists():
        for d in json.loads(n0.read_text(encoding="utf-8"))["deliveries"]:
            ev = d["event"]
            rs = ev.get("rules") or (ev.get("config") or {}).get("rules")
            for r in (rs or {}).get("rules", []):
                fx[r["text"]] = _N0_ATO02 if r["id"] == "R-ATO-02" else _N0_ATO03
    f = ROOT / "tests" / "rules_fixture.json"
    if f.exists():
        fx.update(json.loads(f.read_text(encoding="utf-8")))
    return fx


async def compile_ruleset(ruleset):
    fx = _fixture()
    out = []
    for r in ruleset["rules"]:
        if r["text"] not in fx:
            diag.record("compile", "error", f"stub compiler has no fixture for rule {r['id']}")
            raise CompilationFailed(r["id"])
        t = fx[r["text"]]
        out.append({"id": r["id"], "priority": r["priority"], "enabled": r["enabled"],
                    "when": t["when"], "then": t["then"], "stop": t["stop"]})
    diag.record("compile", "ok", "stub-fixture")
    return {"version": ruleset.get("version"), "default": ruleset["default"], "rules": out}


# ---------------------------------------------------------------- validator (minimal stand-in for validate.py)
TYPES = {"ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE", "LOGIN", "MFS_CASHOUT",
         "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT", "SESSION_END", "SESSION_START",
         "SIM_SWAP", "TRANSFER"}


def validate(raw_body, sessions):
    try:
        ev = json.loads(raw_body)
    except (ValueError, UnicodeDecodeError):
        return None, (400, {"error": "MALFORMED_JSON"})
    if not isinstance(ev, dict):
        return None, (400, {"error": "MALFORMED_JSON"})
    for k in ("session_id", "seq", "type", "ts", "received_at"):
        if ev.get(k) is None:
            return None, (400, {"error": "MISSING_FIELD"})
    if ev["type"] not in TYPES:
        return None, (400, {"error": "UNKNOWN_TYPE"})
    if ev["type"] != "SESSION_START" and ev["session_id"] not in sessions:
        return None, (400, {"error": "UNKNOWN_SESSION"})
    if ev["type"] in MONEY:
        s = sessions[ev["session_id"]]
        if ev.get("account_id") not in s.accounts:
            return None, (400, {"error": "UNKNOWN_ACCOUNT"})
    return ev, None


# ---------------------------------------------------------------- explanation
def build_explanation(decision, matched_rules, reason_codes, facts):
    rules = ", ".join(matched_rules) if matched_rules else "no rule"
    fx = ", ".join(f"{k}={json.dumps(v)}" for k, v in (facts or {}).items())
    return f"{decision} by {rules} ({', '.join(reason_codes)})" + (f"; facts: {fx}." if fx else ".")


_ = os  # keep import for future env checks
