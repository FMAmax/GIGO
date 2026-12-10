# Night Watch — Shared Contracts (frozen at 18:45, change only via Member 1)

Everyone codes against these. If you need to change one, tell Member 1 first — never silently.

## Repo layout (who owns what)

```
GIGO/
  app/
    main.py            M1  FastAPI app: GET /health, POST /decide
    validate.py        M2  request validation -> 400 errors
    sequencer.py       M1  per-session ordering, gaps, duplicates, STALE_SEQ
    session.py         M1  Session state (ledger, holds, freezes, history, stored responses)
    pipeline.py        M1  money pipeline steps 1-7, verdicts, non-money ACK
    timeutil.py        M1  parse_ts(str) -> epoch seconds (int), dhaka_hour, dhaka_date
    rules/
      keywords.py      M2  keyword table: list of every known fact/feature keyword
      compiler.py      M2  English ruleset -> compiled ruleset (Gemini) + fixture mode
      validate_tree.py M2  sanity-check compiled trees
      evaluate.py      M2  eval_condition, evaluate_ruleset, facts_read
    features.py        M1  compute_fact(): built-in facts + f.* features
    explain.py         M2  build_explanation()
  tests/               M3  everything under tests/ and tests/nights/
  scripts/             M2 via Codex (deploy) smoke_live.py etc.
  render.yaml, .python-version     M2 via Codex (deploy)
  requirements.txt     M1  (others ask M1 to add a dependency)
  README.md            M1  (M2/Codex appends a "Deployment" section)
```

Dependencies: `fastapi`, `uvicorn[standard]`, `google-genai`, `httpx`, `pytest`, `pytest-asyncio`.
Run: `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1` (ONE worker: state is in memory).

## Data shapes

- **event**: the raw request JSON as a Python `dict`, already validated by `validate.py`. Nobody mutates it.
- **MISSING**: `from app.rules.evaluate import MISSING` — a sentinel object meaning "fact is missing".
  `None` (JSON null) is also treated as missing by every operator except that facts output prints `null`.

### Compiled ruleset (exactly the Rule Language §1.1 format, plus the JSON fields)

```json
{
  "version": "R-2",
  "default": {"decision": "APPROVE", "reason": "NONE"},
  "rules": [
    {"id": "R-ATO-03", "priority": 20, "enabled": true,
     "when": {"all": [
        {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]},
     "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": false},
     "stop": false}
  ]
}
```
Condition = `{"fact","op","value"}` | `{"all":[...]}` | `{"any":[...]}` | `{"not": cond}`.
Ops: `eq neq gt gte lt lte in not_in contains_any is_missing`.

## Function contracts

```python
# app/rules/compiler.py  (M2)
class CompilationFailed(Exception): ...
async def compile_ruleset(ruleset: dict) -> dict
    # ruleset = the JSON from config.rules / RULES_UPDATE.rules
    # returns compiled ruleset (above). Raises CompilationFailed. Must finish < 6.5 s.
    # Env NW_COMPILER=fixture -> look up each rule text in tests/rules_fixture.json (no network).

# app/rules/evaluate.py  (M2)
MISSING = object()
def eval_condition(cond: dict, get_fact: Callable[[str], Any]) -> bool
def evaluate_ruleset(compiled: dict, get_fact) -> dict
    # -> {"decision": str, "reason_codes": [str], "matched_rules": [str], "freeze": bool}
    # freeze = True iff any MATCHED rule with decision DECLINE has then.freeze true
def facts_read(compiled: dict) -> list[str]
    # every non-"event.*" fact keyword read by ENABLED rules, de-duplicated, first-seen order

# app/features.py  (M1)
def compute_fact(name: str, event: dict, session: "Session") -> Any   # value or MISSING
    # handles "event.<path>", built-ins (account.*, txn.*, counterparty.*), and "f.*".
    # Anything not in the keyword table -> MISSING.

# app/explain.py  (M2)
def build_explanation(decision, matched_rules, reason_codes, facts) -> str

# app/validate.py  (M2)
def validate(raw_body: bytes, sessions: dict) -> tuple[dict | None, tuple[int, dict] | None]
    # (event, None) if valid, else (None, (400, {"error": CODE}))

# app/session.py  (M1) — what other modules may READ (never write)
class Session:
    session_id: str
    config: dict
    history: list[dict]          # valid, non-duplicate events already processed, seq order,
                                 # NOT including the current event
    confirmed_fraud_payees: set[str]
    def available(self, account_id: str) -> int   # available balance right now (before current event)

# app/pipeline.py  (M1)
async def apply(session: Session, event: dict) -> tuple[int, dict]   # (http_status, body)
```

## Response bodies (Problem Statement §8)

- Non-money event: `{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}`
- Money event: `decision, reason_codes, matched_rules, actions, balance_after, facts, explanation`
- Error: status 400/409/422 with `{"error":"<CODE>"}`

## Multi-rule combination (organizer clarification, 10 Dec — no longer an assumption)

`matched_rules` = all matched ids in evaluation order; `decision` = strictest matched (DECLINE > HOLD > APPROVE);
`reason_codes` = reasons of matched rules whose decision equals the winning decision, in order, de-duplicated.
No rule matched → `default.decision`, `[default.reason]`, `matched_rules: []`. Lives in `evaluate_ruleset()` only.
Duplicates: same session_id + seq + payload, except `received_at` may differ.

## Git

- Branches: `m1-core`, `m2-rules`, `m3-tests`, `deploy` (deploy = Member 2). Only touch files you own.
- Member 1 merges into `main` at 19:30, 20:15, 21:00, 21:25. Render deploys from `main`; Member 2 owns the Render service, env vars and the freeze.
- Commit often (the rulebook requires regular commits).
