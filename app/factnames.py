"""Repair LLM fact-name slips in compiled rules before they go live. Owner: Member 1.

Seen live (19:55): Groq emitted "failed_logins_45m" instead of "f.failed_logins_45m" — a structurally valid tree
that silently reads a missing fact. Every repair is recorded at WARNING / in /version so it stays visible.
Names that still match nothing are left as-is (the Rule Language says they read as missing).
"""
from app import diag
from app.features import BUILTINS, SPECS

KNOWN = set(SPECS) | set(BUILTINS)


def _fix(name: str):
    if not isinstance(name, str) or name in KNOWN or name.startswith(("event.", "unknown.")):
        return name
    n = name.strip()
    candidates = [n, "f." + n, "f." + n.removeprefix("feature.").removeprefix("features.")]
    if n.startswith("txn.") is False and n.startswith("counterparty.") is False:
        candidates += ["txn." + n, "counterparty." + n, "account." + n]
    for c in candidates:
        if c in KNOWN:
            return c
    return name


def _walk(cond, repairs):
    if not isinstance(cond, dict):
        return
    for k in ("all", "any"):
        if isinstance(cond.get(k), list):
            for c in cond[k]:
                _walk(c, repairs)
    if isinstance(cond.get("not"), dict):
        _walk(cond["not"], repairs)
    if "fact" in cond:
        fixed = _fix(cond["fact"])
        if fixed != cond["fact"]:
            repairs.append(f"{cond['fact']}->{fixed}")
            cond["fact"] = fixed


def repair(compiled: dict) -> dict:
    for r in compiled.get("rules", []):
        repairs = []
        _walk(r.get("when"), repairs)
        if repairs:
            diag.record("compile_repair", "repaired", f"{r.get('id')}: {', '.join(repairs)}")
    return compiled
