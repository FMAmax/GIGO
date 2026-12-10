"""Validate Night Watch requests before they reach session state or sequencing."""
import json

from app.timeutil import is_date, is_ts

ENVELOPE = "session_id seq type ts received_at"
MONEY = "customer account_id amount "
FIELDS = {
    "ANALYST_VERDICT": "ref_seq verdict", "BENEFICIARY_ADD": "customer beneficiary",
    "BILL_PAY": MONEY + "biller_category", "CARD_TXN": MONEY + "card_id merchant entry_mode",
    "DEVICE_CHANGE": "customer old_device_id new_device_id", "LOGIN": "customer device_id geo success",
    "MFS_CASHOUT": MONEY + "agent_id geo", "PASSWORD_RESET": "customer device_id method",
    "REMITTANCE_IN": MONEY + "source_country", "RULES_UPDATE": "rules",
    "SALARY_CREDIT": MONEY + "source", "SESSION_END": "", "SESSION_START": "config",
    "SIM_SWAP": "customer", "TRANSFER": MONEY + "rail device_id geo counterparty",
}
BLOCKS = {
    "customer": "id segment age_band account_age_days last_active_days avg_monthly_out home_geo",
    "merchant": "id category country", "counterparty": "account_id bank name first_seen",
    "beneficiary": "account_id bank name",
    "config": "night_start night_end hold_capacity_per_hour gap_timeout_ms accounts rules",
    "rules": "version default rules", "default": "decision reason",
}
ENUMS = {
    "segment": {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"},
    "age_band": {"18-25", "26-35", "36-45", "46-59", "60+"}, "entry_mode": {"ONLINE", "POS"},
    "rail": {"NPSB", "BEFTN", "RTGS", "INTERNAL"}, "verdict": {"FRAUD", "LEGIT"},
}
INTS = {"seq", "amount", "ref_seq", "account_age_days", "last_active_days", "avg_monthly_out",
        "hold_capacity_per_hour", "gap_timeout_ms", "balance", "priority"}


class InvalidRequest(ValueError):
    pass


def check_fields(obj, fields, *, inside_rules=False):
    if not isinstance(obj, dict):
        raise InvalidRequest("INVALID_FIELD")
    for key in fields.split():
        if key not in obj or (obj[key] is None and key != "first_seen"):
            raise InvalidRequest("MISSING_FIELD")
        value = obj[key]
        if key == "accounts" or (inside_rules and key == "rules"):
            if not isinstance(value, list):
                raise InvalidRequest("INVALID_FIELD")
            item_fields = "account_id customer_id balance" if key == "accounts" else "id enabled priority text"
            for item in value:
                check_fields(item, item_fields)
            continue
        if key in BLOCKS:
            check_fields(value, BLOCKS[key], inside_rules=key == "rules")
            continue
        if key in INTS:
            valid = type(value) is int and (key not in {"seq", "amount", "ref_seq"} or value > 0)
        elif key in {"enabled", "success"}:
            valid = type(value) is bool
        elif key in {"ts", "received_at", "night_start", "night_end"}:
            valid = is_ts(value)
        elif key == "first_seen":
            valid = value is None or is_date(value)
        else:
            valid = isinstance(value, str) and (key not in ENUMS or value in ENUMS[key])
        if not valid:
            raise InvalidRequest("INVALID_FIELD")


def reject_constant(value):
    raise ValueError("invalid JSON constant")


def validate(raw_body, sessions):
    try:
        event = json.loads(raw_body, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return None, (400, {"error": "MALFORMED_JSON"})
    if not isinstance(event, dict):
        return None, (400, {"error": "MALFORMED_JSON"})
    try:
        check_fields(event, ENVELOPE)
        kind = event["type"]
        if kind not in FIELDS:
            raise InvalidRequest("UNKNOWN_TYPE")
        check_fields(event, FIELDS[kind])
        if kind in {"TRANSFER", "MFS_CASHOUT"} and event.get("memo") is not None and not isinstance(event["memo"], str):
            raise InvalidRequest("INVALID_FIELD")
        if kind != "SESSION_START" and event["session_id"] not in sessions:
            raise InvalidRequest("UNKNOWN_SESSION")
        if "account_id" in FIELDS[kind].split():
            accounts = {a["account_id"] for a in sessions[event["session_id"]].config["accounts"]}
            if event["account_id"] not in accounts:
                raise InvalidRequest("UNKNOWN_ACCOUNT")
            if kind == "TRANSFER" and event["rail"] == "INTERNAL" and event["counterparty"]["account_id"] not in accounts:
                raise InvalidRequest("UNKNOWN_ACCOUNT")
    except InvalidRequest as exc:
        return None, (400, {"error": str(exc)})
    return event, None
