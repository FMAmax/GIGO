"""compute_fact(name, event, session): event fields, built-in facts and f.* features. Owner: Member 1.

Rule Language §1.5, §1.6 and the keyword table §2. Returns a value or MISSING.
History = session.history (valid, non-duplicate events processed before this one, in seq order).
"""
from app._compat import MISSING
from app.session import MONEY_OUT
from app.timeutil import dhaka_date, dhaka_hour, epoch

OUT4 = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
ACCOUNT, CUSTOMER, CARD, DEVICE, PAYEE = "account_id", "customer.id", "card_id", "device_id", "counterparty.account_id"


def get_path(ev: dict, path: str):
    cur = ev
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return MISSING
        cur = cur[part]
    return MISSING if cur is None else cur


def _same(a, b):
    return type(a) is type(b) and a == b


def _failed(e):
    return e.get("success") is False


def _succeeded(e):
    return e.get("success") is True


def _amount(e):
    a = e.get("amount")
    return a if type(a) is int else MISSING


# name -> (event types, key path, filter or None, window minutes or None, current counts?, aggregate)
# aggregate: ("count",) ("distinct", path) ("sum",) ("max",) ("last", path) ("mins_since",)
SPECS = {
    "f.agents_90m": (("MFS_CASHOUT",), ACCOUNT, None, 90, True, ("distinct", "agent_id")),
    "f.bills_20m": (("BILL_PAY",), ACCOUNT, None, 20, False, ("count",)),
    "f.card_30m": (("CARD_TXN",), CARD, None, 30, False, ("count",)),
    "f.card_cnt_5m": (("CARD_TXN",), CARD, None, 5, False, ("count",)),
    "f.card_count_10m": (("CARD_TXN",), CARD, None, 10, False, ("count",)),
    "f.card_max_120m": (("CARD_TXN",), CARD, None, 120, True, ("max",)),
    "f.card_max_30m": (("CARD_TXN",), CARD, None, 30, False, ("max",)),
    "f.card_txn_15m": (("CARD_TXN",), CARD, None, 15, False, ("count",)),
    "f.cash_count_60m": (("MFS_CASHOUT",), CUSTOMER, None, 60, False, ("count",)),
    "f.cash_max_45m": (("MFS_CASHOUT",), ACCOUNT, None, 45, False, ("max",)),
    "f.cashouts_10m": (("MFS_CASHOUT",), ACCOUNT, None, 10, False, ("count",)),
    "f.cp_senders_30m": (("TRANSFER",), PAYEE, None, 30, True, ("distinct", "account_id")),
    "f.cust_amt_60m": (("TRANSFER", "LOGIN"), CUSTOMER, None, 60, False, ("sum",)),
    "f.dev_big_60m": (("TRANSFER", "MFS_CASHOUT"), DEVICE,
                      lambda e: type(e.get("amount")) is int and e["amount"] >= 10000, 60, False, ("count",)),
    "f.dev_fail_30m": (("LOGIN",), DEVICE, _failed, 30, False, ("count",)),
    "f.dev_people_60m": (("LOGIN", "TRANSFER"), DEVICE, None, 60, False, ("distinct", "customer.id")),
    "f.devices_60m": (("LOGIN",), CUSTOMER, None, 60, False, ("distinct", "device_id")),
    "f.failed_25m": (("LOGIN",), CUSTOMER, _failed, 25, False, ("count",)),
    "f.last_memo": (("TRANSFER",), ACCOUNT, None, None, False, ("last", "memo")),
    "f.last_out_memo": (("TRANSFER", "MFS_CASHOUT"), ACCOUNT, None, None, False, ("last", "memo")),
    "f.last_reset_method": (("PASSWORD_RESET",), CUSTOMER, None, None, False, ("last", "method")),
    "f.mins_since_device_change": (("DEVICE_CHANGE",), CUSTOMER, None, None, False, ("mins_since",)),
    "f.mins_since_fail": (("LOGIN",), CUSTOMER, _failed, None, False, ("mins_since",)),
    "f.mins_since_login": (("LOGIN",), CUSTOMER, _succeeded, None, False, ("mins_since",)),
    "f.mins_since_out": (OUT4, ACCOUNT, None, None, False, ("mins_since",)),
    "f.mins_since_reset": (("PASSWORD_RESET",), CUSTOMER, None, None, False, ("mins_since",)),
    "f.mins_since_sim_swap": (("SIM_SWAP",), CUSTOMER, None, None, False, ("mins_since",)),
    "f.new_device": (("DEVICE_CHANGE",), CUSTOMER, None, None, False, ("last", "new_device_id")),
    "f.out_cnt_60m": (OUT4, ACCOUNT, None, 60, False, ("count",)),
    "f.out_new_sum_90m": (("TRANSFER",), ACCOUNT,
                          lambda e: get_path(e, "counterparty.first_seen") is MISSING, 90, False, ("sum",)),
    "f.out_sum_30m_inc": (OUT4, ACCOUNT, None, 30, True, ("sum",)),
    "f.payers_60m": (("TRANSFER",), PAYEE, None, 60, False, ("distinct", "account_id")),
    "f.senders_15m": (("TRANSFER",), PAYEE, None, 15, True, ("distinct", "account_id")),
    "f.senders_to_cp_60m": (("TRANSFER",), PAYEE, None, 60, True, ("distinct", "account_id")),
    "f.small_card_10m": (("CARD_TXN",), CARD,
                         lambda e: type(e.get("amount")) is int and e["amount"] <= 100, 10, False, ("count",)),
    "f.tr_max_60m": (("TRANSFER",), ACCOUNT, None, 60, False, ("max",)),
}
for _n in (20, 30, 45, 60):
    SPECS[f"f.failed_logins_{_n}m"] = (("LOGIN",), CUSTOMER, _failed, _n, False, ("count",))
for _n in (10, 15, 20, 25, 30):
    SPECS[f"f.out_count_{_n}m"] = (OUT4, ACCOUNT, None, _n, False, ("count",))
for _n in (15, 30, 60, 90):
    SPECS[f"f.out_sum_{_n}m"] = (OUT4, ACCOUNT, None, _n, False, ("sum",))


def _feature(spec, ev, session):
    types, key, flt, window, inc, agg = spec
    kval = get_path(ev, key)
    if kval is MISSING:
        return MISSING
    t = epoch(ev["ts"])
    lo = None if window is None else t - window * 60
    cands = []
    for h in session.history:
        if h["type"] not in types:
            continue
        hk = get_path(h, key)
        if hk is MISSING or not _same(hk, kval):
            continue
        if flt is not None and not flt(h):
            continue
        if lo is not None and not (lo <= epoch(h["ts"]) <= t):
            continue
        cands.append(h)
    if inc and ev["type"] in types and (flt is None or flt(ev)):
        cands.append(ev)

    kind = agg[0]
    if kind == "count":
        return len(cands)
    if kind == "distinct":
        vals = {(type(v).__name__, v) for v in (get_path(c, agg[1]) for c in cands)
                if v is not MISSING and not isinstance(v, (dict, list))}
        return len(vals)
    if kind == "sum":
        return sum(a for a in (_amount(c) for c in cands) if a is not MISSING)
    if kind == "max":
        amts = [a for a in (_amount(c) for c in cands) if a is not MISSING]
        return max(amts) if amts else MISSING
    if not cands:
        return MISSING
    latest = cands[-1]
    if kind == "last":
        return get_path(latest, agg[1])
    if kind == "mins_since":
        return (t - epoch(latest["ts"])) // 60
    return MISSING


def _builtin(name, ev, session):
    typ = ev["type"]
    if name in ("account.balance", "txn.hour", "txn.amount_pct_of_monthly_avg", "txn.geo_is_home"):
        if typ not in MONEY_OUT:
            return MISSING
        if name == "account.balance":
            v = session.available(ev.get("account_id"))
            return MISSING if v is None else v
        if name == "txn.hour":
            return dhaka_hour(ev["ts"])
        if name == "txn.amount_pct_of_monthly_avg":
            amt, avg = get_path(ev, "amount"), get_path(ev, "customer.avg_monthly_out")
            if type(amt) is not int or type(avg) is not int:
                return MISSING
            return amt * 100 // max(1, avg)
        geo, home = get_path(ev, "geo"), get_path(ev, "customer.home_geo")
        if geo is MISSING or home is MISSING:
            return MISSING
        return geo == home
    # counterparty.* : TRANSFER only
    if typ != "TRANSFER":
        return MISSING
    cp = ev.get("counterparty") or {}
    if name == "counterparty.is_new":
        if "first_seen" not in cp:
            return MISSING
        return cp["first_seen"] is None
    if name == "counterparty.first_seen_days":
        fs = cp.get("first_seen")
        if fs is None:
            return MISSING
        return (dhaka_date(ev["ts"]) - dhaka_date(fs)).days
    if name == "counterparty.confirmed_fraud":
        acct = cp.get("account_id")
        return MISSING if acct is None else (acct in session.confirmed_fraud_payees)
    if name == "counterparty.mins_since_beneficiary_add":
        acct, cust = cp.get("account_id"), get_path(ev, "customer.id")
        if acct is None or cust is MISSING:
            return MISSING
        t = epoch(ev["ts"])
        for h in reversed(session.history):
            if (h["type"] == "BENEFICIARY_ADD" and _same(get_path(h, "customer.id"), cust)
                    and _same(get_path(h, "beneficiary.account_id"), acct)):
                return (t - epoch(h["ts"])) // 60
        return MISSING
    return MISSING


BUILTINS = {"account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
            "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
            "counterparty.mins_since_beneficiary_add"}


def compute_fact(name: str, event: dict, session):
    if name.startswith("event."):
        return get_path(event, name[len("event."):])
    if name in BUILTINS:
        return _builtin(name, event, session)
    spec = SPECS.get(name)
    if spec is None:
        return MISSING          # not in the keyword table -> missing (RL §1.6 item 5)
    return _feature(spec, event, session)
