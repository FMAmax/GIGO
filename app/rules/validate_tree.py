"""Validate model output before it can become an active bank rule."""

REASONS = {"NONE", "ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM",
           "CARD_TESTING", "DORMANT_REACTIVATION"}


def check_condition(node, depth=1):
    if depth > 6 or not isinstance(node, dict):
        raise ValueError("invalid condition or nesting")
    for group in ("all", "any"):
        if set(node) == {group} and isinstance(node[group], list):
            for child in node[group]:
                check_condition(child, depth + 1)
            return
    if set(node) == {"not"}:
        check_condition(node["not"], depth + 1)
        return
    op = node.get("op")
    if op == "is_missing" and set(node) == {"fact", "op"}:
        node["value"] = None
    if set(node) != {"fact", "op", "value"} or not isinstance(node["fact"], str) or not node["fact"]:
        raise ValueError("invalid leaf")
    value = node["value"]
    if op in ("gt", "gte", "lt", "lte") and type(value) is int:
        return
    if op in ("in", "not_in") and isinstance(value, list):
        return
    if op == "contains_any" and isinstance(value, list) and all(isinstance(s, str) for s in value):
        return
    if op in ("eq", "neq", "is_missing"):
        return
    raise ValueError("invalid operator or value")


def parse_batch(payload, ids):
    # Gemini sometimes follows the Night 0 example and returns its array directly.
    if isinstance(payload, list):
        rules = payload
    elif isinstance(payload, dict):
        rules = payload.get("rules")
    else:
        raise ValueError("expected a rules object or array")
    if not isinstance(rules, list) or len(rules) != len(ids):
        raise ValueError("incomplete batch")
    result = {}
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("id"), str):
            raise ValueError("invalid rule entry")
        key = rule["id"]
        when, then, stop = rule["when"], rule["then"], rule["stop"]
        check_condition(when)
        freeze = then.get("freeze", False)
        if (then["decision"] not in {"APPROVE", "HOLD", "DECLINE"} or then["reason"] not in REASONS
                or type(stop) is not bool or type(freeze) is not bool
                or (freeze and then["decision"] != "DECLINE")):
            raise ValueError("invalid rule outcome")
        result[key] = {"when": when, "then": {**then, "freeze": freeze}, "stop": stop}
    if result.keys() != set(ids):
        raise ValueError("mismatched rule IDs")
    return result
