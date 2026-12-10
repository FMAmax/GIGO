# GIGO — Night Watch

**Team GIGO** · Byte City AI Hackathon, RUET CSE Fest 2K27 · Mission 01 (online preliminary, 10 Dec 2026)

Night Watch is Byte City Bank's real-time fraud rule engine: a single HTTPS service that receives every event
of a simulated banking night, puts the night back in order, keeps every balance exact, turns the risk desk's
**spoken-English fraud rules** into exact rules with an LLM, and returns the one correct decision for each
event, synchronously.

| | |
|---|---|
| **Live base URL** | `https://gigo-night-watch.onrender.com` |
| **Endpoints** | `GET /health` → `{"status":"ok"}` · `POST /decide` → one event in, one decision out |
| **Deployed commit** | the release commit given in our submission form; the live service reports its own commit at `GET /version` |
| **Stack** | Python 3.13 · FastAPI · Uvicorn (1 worker) · Google Gemini API (`google-genai`) · Render |

---

## Quick start

Requires [uv](https://docs.astral.sh/uv/) (it installs the right Python by itself).

```powershell
./setup.ps1                     # Windows — or: ./setup.sh   (creates .venv from the exact pins, runs the doctor)
.venv\Scripts\activate
uvicorn app.main:app --port 8000 --workers 1
pytest                          # unit + end-to-end tests
python scripts/smoke_live.py http://127.0.0.1:8000      # replay Night 0 over HTTP, field-by-field diff
```

Environment variables (see `.env.example`; never committed):

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Gemini API key used to compile rule texts |
| `GEMINI_MODEL` | Gemini model id (primary) |
| `GEMINI_MODEL_FALLBACK` | optional second model, used when the primary fails |
| `NW_COMPILER=fixture` | tests only: compile from `tests/rules_fixture.json` with no network |

The environment is defined by files, not by commands people remember: `.python-version` pins the interpreter,
`requirements.txt` is an exact lock generated from `requirements.in`
(`uv pip compile requirements.in --python-version 3.13 --universal -o requirements.txt`).

---

## How it works

```
POST /decide
   │
   ▼
validate.py ──► 400 MALFORMED_JSON / MISSING_FIELD / INVALID_FIELD / UNKNOWN_TYPE / UNKNOWN_SESSION / UNKNOWN_ACCOUNT
   │            (invalid events change nothing and don't take their seq's turn)
   ▼
sequencer.py ── one Night per session_id ─ strict seq order ─ duplicates ─ gaps ─ STALE_SEQ / PAYLOAD_MISMATCH
   │
   ▼
pipeline.py ─── money in → frozen? → funds? → RULE ENGINE → hold capacity → freeze → apply money & store
   │                                          ▲
   │                    features.py (facts)  ─┤  rules/evaluate.py (conditions)
   │                                          │
   │                         rules/compiler.py (English → exact rule, Gemini, validated, cached)
   ▼
JSON response (decision, reason_codes, matched_rules, actions, balance_after, facts, explanation)
```

### 1. Ordering, duplicates and lost events (`app/sequencer.py`)
- Every night (`session_id`) has its own state and lock; nights run concurrently and never share data.
- Events are processed **strictly in `seq` order, one at a time per night**. That single rule is what keeps
  balances exact in a rush of ~30 simultaneous requests: a debit can never be approved twice.
- An event that arrives early is parked until its predecessors are processed. If a seq is still missing after
  `config.gap_timeout_ms`, it is given up and the night moves on; a late copy of it gets `409 STALE_SEQ`.
- A duplicate (same seq, same payload) gets the **stored response verbatim**, even if the rules have changed
  since; the same seq with a different payload gets `409 PAYLOAD_MISMATCH`.
- Rule compilation starts the moment a `SESSION_START` / `RULES_UPDATE` arrives, even while it is parked, so
  events queued behind it do not wait for the LLM twice.

### 2. The bank (`app/session.py`, `app/pipeline.py`)
- Available balance = opening − approved debits − open holds + credits.
- Pipeline for every new money event (Problem Statement §10.2): money in is always credited (even into a frozen
  account) → frozen account → insufficient funds → rule engine → analyst hold capacity per Dhaka clock hour →
  freeze → apply money and store the response.
- `HOLD` reserves funds; an analyst `FRAUD` verdict releases them, `LEGIT` captures them (and credits the
  receiving account on an `INTERNAL` transfer). A `FRAUD` verdict on a transfer marks its payee as a confirmed
  fraudster for the rest of the night.

### 3. Rules in spoken English (`app/rules/`)
- Each rule's text is compiled by Gemini into the exact condition tree of the Rule Language
  (`all` / `any` / `not` / leaf `{fact, op, value}`), using the official keyword table and the desk's
  published speaking conventions as the prompt. `id`, `priority`, `enabled`, `default` come from the JSON,
  never from the model.
- The model's output is **validated** (known operators, value types, outcome enums) and cached by rule text.
  JSON mode is used without a response schema; a compile that fails, times out or returns an invalid tree is
  retried once, then answered with `422 COMPILATION_FAILED` (the night keeps its previous rules).
- Evaluation follows the Rule Language exactly: strict types (booleans are not numbers), any leaf on a missing
  fact is false (including `neq` / `not_in`), `contains_any` is NFC-normalised and case-insensitive, rules run
  by `(priority, id)` and a matching stop rule ends evaluation.

### 4. Facts and features (`app/features.py`)
All built-in facts and every `f.*` feature of the keyword table, defined as one data table
(event types · key · filter · window · whether the current event counts · aggregate). History is every valid,
non-duplicate event already processed in the night, so a feature read for the first time after a
`RULES_UPDATE` still sees the whole night. Anything the table does not define is reported as missing (`null`).

### Combining several matching rules (organizer clarification, 10 Dec)
`matched_rules` = all matching rules in evaluation order; `decision` = the strictest (DECLINE > HOLD > APPROVE);
`reason_codes` = the reasons of the matched rules **whose decision is the winning one**, in evaluation order,
de-duplicated. Lives in one function, `evaluate_ruleset`. A duplicate delivery may differ only in `received_at`,
which is ignored when comparing payloads.

### Reliability
- One worker, all state in memory; `/health` answers instantly.
- Degradation is loud: every LLM retry, fallback, timeout or error is logged at WARNING and counted at
  `GET /version`, which also reports the deployed commit and which modules are live.
- `scripts/doctor.py --url <live>` checks the deployed service (health, commit, env vars, degradation);
  `scripts/smoke_live.py <live>` replays a night against it. Both are run after every merge.

---

## Repository map

```
app/main.py           HTTP layer: /health, /version, /decide
app/validate.py       request validation (400 errors)
app/sequencer.py      per-night ordering, gaps, duplicates, idempotency
app/session.py        per-night state: balances, holds, freezes, history
app/pipeline.py       decision pipeline, ledger, analyst verdicts
app/features.py       built-in facts and f.* features
app/rules/            compiler (Gemini), tree validation, evaluator
app/explain.py        human-readable explanation
app/diag.py           degradation counters for /version
scripts/              doctor.py, smoke_live.py
tests/                unit, end-to-end and scenario nights (tests/nights/)
docs/DEPLOY.md        deployment runbook (Render)
render.yaml           Render Blueprint
problem_set/          official problem statement, rule language, Night 0, rulebook
```

---

## Deployment

Render web service from `main` (Blueprint in `render.yaml`), Singapore region, start command
`uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` (one worker because state is in memory).
An external monitor pings `/health` every 5 minutes so the instance never sleeps. Full runbook, including the
freeze checklist: [`docs/DEPLOY.md`](docs/DEPLOY.md).

---

## Team GIGO

| Member | GitHub | Role |
|---|---|---|
| 1 | [@FMAmax](https://github.com/FMAmax) | Lead & integration: API, sequencer, ledger & pipeline, features |
| 2 | [@abidhasan9538](https://github.com/abidhasan9538) | Rule compiler & evaluator (Gemini), request validation, deployment |
| 3 | [@ZenoxXYZ](https://github.com/ZenoxXYZ) | Testing: replay harness, scenario nights, load tests, live verification |

## AI tools used (disclosed per the rulebook)

- **Claude Code** (Anthropic): planning, task briefs, and code generation/review, with every change read and
  tested by the team.
- **OpenAI Codex**: deployment configuration and scripts.
- **Google Gemini API**: at runtime, compiles the risk desk's English rule texts into exact rules.

Every member can explain the code in this repository.

## Credits

- Libraries: [FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/),
  [google-genai](https://github.com/googleapis/python-genai), [HTTPX](https://www.python-httpx.org/),
  [pytest](https://pytest.org/), [pytest-asyncio](https://github.com/pytest-dev/pytest-asyncio),
  [uv](https://github.com/astral-sh/uv).
- Process: the team workflow (problem → plan → execute → review, three-member roles) follows the
  [HADF hackathon starter](https://github.com/ZenoxXYZ/Generic-hackathon-starter-template) methodology docs.
  No code from it was used; all code was written during the event.
- Problem, rule language and Night 0 data: RUET CSE Fest 2K27 organisers (`problem_set/`).
