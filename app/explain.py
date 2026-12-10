"""Report the decision and facts used for a money event."""
import json


def build_explanation(decision, matched_rules, reason_codes, facts):
    rules = ", ".join(matched_rules) if matched_rules else "no rule"
    fx = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in (facts or {}).items())
    return f"{decision} by {rules} ({', '.join(reason_codes)})" + (f"; facts: {fx}." if fx else ".")
