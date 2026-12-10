"""Per-night bank state. Owner: Member 1. Other modules may READ, never write.

`balance[acct]` is the AVAILABLE balance: opening - approved debits - open holds + credits.
"""
from collections import defaultdict

MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}
MONEY_OUT = {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}
MONEY = MONEY_IN | MONEY_OUT


class Session:
    def __init__(self, session_id: str, config: dict):
        self.session_id = session_id
        self.config = config
        self.accounts = {a["account_id"]: a for a in config["accounts"]}
        self.balance = {a["account_id"]: a["balance"] for a in config["accounts"]}
        self.frozen: set = set()
        self.holds: dict = {}            # seq -> {"account_id", "amount", "receiver"} (open holds only)
        self.history: list = []          # valid processed events, seq order, excluding the current one
        self.by_seq: dict = {}           # seq -> processed event
        self.decision_by_seq: dict = {}  # seq -> final decision string
        self.confirmed_fraud_payees: set = set()
        rules = config.get("rules") or {}
        self.default = rules.get("default") or {"decision": "APPROVE", "reason": "NONE"}
        self.ruleset = None              # compiled ruleset, None until/unless compile succeeds
        self.hold_used = defaultdict(int)  # Dhaka hour key -> final HOLDs used

    def available(self, account_id: str):
        return self.balance.get(account_id)
