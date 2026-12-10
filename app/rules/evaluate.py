"""Evaluate compiled Night Watch conditions and combine matching rules."""
import unicodedata

MISSING = object()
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
