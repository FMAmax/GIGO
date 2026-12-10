"""Repair LLM fact-name slips in compiled rules before they go live. Owner: Member 1.

Seen live:
- 19:55  "failed_logins_45m" instead of "f.failed_logins_45m" (missing prefix)
- 21:00  counterparty.is_new / counterparty.confirmed_fraud absent from facts (written under a wrong
         namespace, e.g. "event.counterparty.is_new", which reads missing and is never echoed in facts)
Repairs only when the slip maps to EXACTLY ONE keyword of the table; genuine event fields (Rule Language §2
event list) and genuine unknown concepts are left alone. Every repair is logged at WARNING / in /version, and
every compiled rule's fact list is recorded so a wrong translation can be diagnosed from /version.
"""
from app import diag
from app.features import BUILTINS, SPECS

try:
    from app.rules.keywords import EVENT_FIELDS
except ImportError:  # pragma: no cover
    EVENT_FIELDS = frozenset()

KNOWN = set(SPECS) | set(BUILTINS)
_BY_LAST = {}
for _k in KNOWN:
    _BY_LAST.setdefault(_k.rsplit(".", 1)[-1], set()).add(_k)


def _fix(name):
    if not isinstance(name, str) or name in KNOWN or name in EVENT_FIELDS:
        return name
    n = name.strip()
    if n in KNOWN or n in EVENT_FIELDS:
        return n
    bare = n
    for pre in ("event.", "unknown.", "facts.", "fact.", "feature.", "features."):
        if bare.startswith(pre):
            bare = bare[len(pre):]
    for c in (bare, "f." + bare, "txn." + bare, "counterparty." + bare, "account." + bare):
        if c in KNOWN:
            return c
    if n.startswith("event.") and EVENT_FIELDS:
        # an event.* path that is not a real event field: match by its last segment, only if unique
        cands = _BY_LAST.get(bare.rsplit(".", 1)[-1], set())
        if len(cands) == 1:
            return next(iter(cands))
    return name


def _walk(cond, repairs, facts):
    if not isinstance(cond, dict):
        return
    for k in ("all", "any"):
        if isinstance(cond.get(k), list):
            for c in cond[k]:
                _walk(c, repairs, facts)
    if isinstance(cond.get("not"), dict):
        _walk(cond["not"], repairs, facts)
    if "fact" in cond:
        fixed = _fix(cond["fact"])
        if fixed != cond["fact"]:
            repairs.append(f"{cond['fact']}->{fixed}")
            cond["fact"] = fixed
        facts.append(cond["fact"])


def repair(compiled: dict) -> dict:
    for r in compiled.get("rules", []):
        repairs, facts = [], []
        _walk(r.get("when"), repairs, facts)
        if repairs:
            diag.record("compile_repair", "repaired", f"{r.get('id')}: {', '.join(repairs)}")
        diag.record(f"rule_facts:{r.get('id')}", "ok", ",".join(facts))
    return compiled
