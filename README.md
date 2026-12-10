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
| **Stack** | Python 3.13 · FastAPI · Uvicorn (1 worker) · LLM rule compiler: **Groq** (`openai/gpt-oss-20b`, primary) → **Google Gemini** (`gemini-3.5-flash-lite`, fallback) over HTTPS · Render |
| **Release** | `3eb957e60960b84fbd39ebdaeb59dc4ff6a20c73` — independently accepted on the live URL (see *Verification*) |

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
| `NW_PRIMARY` | which provider compiles first: `groq` (production) or `gemini`; the other is the fallback |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq key and model (`openai/gpt-oss-20b`) |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini key and model (`gemini-3.5-flash-lite`) |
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
   │                         rules/compiler.py (English → exact rule: Groq → Gemini, validated, cached, repaired)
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
- Each rule's text is compiled by an LLM into the exact condition tree of the Rule Language
  (`all` / `any` / `not` / leaf `{fact, op, value}`). **Groq** (`openai/gpt-oss-20b`) is primary; **Gemini**
  (`gemini-3.5-flash-lite`) is the fallback when Groq errors, rate-limits (429) or times out — all within one
  6.5 s budget. The prompt carries the official keyword table, the desk's speaking conventions and the Night 0
  worked example. `id`, `priority`, `enabled`, `default` come from the JSON, never from the model.
- The model's output is **validated** (known operators, value types, outcome enums, rule ids), cached by rule
  text, and compiled eagerly the moment a ruleset arrives. JSON mode, no response schema. If both providers fail
  the event gets `422 COMPILATION_FAILED` and the night keeps its previous rules (or the default).
- **Post-compile repair** (`app/factnames.py`): LLMs sometimes return a tree that is valid but names a fact
  slightly wrong (a missing `f.` prefix, or a built-in written as `event.counterparty.is_new`). Such names are
  mapped to the single matching keyword of the table; real event fields and genuinely undefined concepts are
  left alone. Every repair is counted at `/version`, together with the facts each compiled rule reads.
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
- Degradation is loud: every provider error, fallback, timeout or repair is logged at WARNING and counted at
  `GET /version`, which also reports the deployed commit, the primary provider and which modules are live.
- `scripts/doctor.py --url <live>` checks the deployed service (health, commit, env vars, degradation);
  `scripts/smoke_live.py <live>` replays a night against it. Both are run after every merge.

---

## Verification

- **47 automated tests** (`pytest`, fixture mode — no network): unit tests plus 16 hand-built scenario nights
  replayed over HTTP, covering validation, ledger, holds and verdicts, freeze, hold capacity, out-of-order waves,
  lost and late events, duplicates, isolation, operators, feature windows, multi-rule matching and the
  30-request concurrency rush. Expected answers were derived from the specification, not from our code.
- **Release acceptance on the live URL** for `3eb957e` (Member 3, independent): **16/16 nights, 115/115
  deliveries**, rush 32/32 (10 approved, 20 insufficient funds, final balance 0), five overlapping nights,
  slowest response 1.6 s against the 8 s limit; `/version` checked before and after to pin the deployment.
- Not verified: behaviour on the organizers' hidden nights beyond these cases; the full two-provider
  exact-tree corpus with real keys was only partially run.

```powershell
pytest                                                    # all tests, fixture mode
python tests/replay.py --base-url <url> --fresh tests/nights/*.json
python scripts/smoke_live.py <url>                        # Night 0 against any URL
```

---

## Repository map

```
app/main.py           HTTP layer: /health, /version, /decide
app/validate.py       request validation (400 errors)
app/sequencer.py      per-night ordering, gaps, duplicates, idempotency
app/session.py        per-night state: balances, holds, freezes, history
app/pipeline.py       decision pipeline, ledger, analyst verdicts
app/features.py       built-in facts and f.* features
app/rules/            compiler (Groq → Gemini), keyword table, tree validation, evaluator
app/factnames.py      post-compile fact-name repair
app/explain.py        human-readable explanation
app/diag.py           degradation counters for /version
scripts/              doctor.py (env + providers + live checks), smoke_live.py, compare_providers.py
tests/                unit, end-to-end and scenario nights (tests/nights/)
docs/DEPLOY.md        deployment runbook (Render)
render.yaml           Render Blueprint
problem_set/          official problem statement, rule language, Night 0, rulebook
```

---

## Deployment

Render web service from `main` (Blueprint in `render.yaml`; auto-deploy switched **off** at the release freeze so
the accepted commit stays live), Singapore region, start command
`uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` (one worker because state is in memory).
An external monitor pings `/health` every 5 minutes so the instance never sleeps. Full runbook, including the
freeze checklist: [`docs/DEPLOY.md`](docs/DEPLOY.md).

---

## Team GIGO

| Member | GitHub | Role |
|---|---|---|
| 1 | [@FMAmax](https://github.com/FMAmax) | Lead & integration: API, sequencer, ledger & pipeline, features |
| 2 | [@abidhasan9538](https://github.com/abidhasan9538) | Rule compiler (Groq → Gemini) & evaluator, request validation, deployment |
| 3 | [@ZenoxXYZ](https://github.com/ZenoxXYZ) | Testing: replay harness, scenario nights, load tests, live verification |

## AI tools used (disclosed per the rulebook)

- **Claude Code** (Anthropic): planning, task briefs, and code generation/review, with every change read and
  tested by the team.
- **OpenAI Codex**: deployment configuration and scripts.
- **Groq API** (`openai/gpt-oss-20b`) and **Google Gemini API** (`gemini-3.5-flash-lite`): at runtime,
  compile the risk desk's English rule texts into exact rules (Groq primary, Gemini fallback).

Every member can explain the code in this repository.

## Credits

- Libraries: [FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/),
  [google-genai](https://github.com/googleapis/python-genai), [HTTPX](https://www.python-httpx.org/),
  [Groq](https://groq.com/) and [Gemini](https://ai.google.dev/) APIs,
  [pytest](https://pytest.org/), [pytest-asyncio](https://github.com/pytest-dev/pytest-asyncio),
  [uv](https://github.com/astral-sh/uv).
- Process: the team workflow (problem → plan → execute → review, three-member roles) follows the
  [HADF hackathon starter](https://github.com/ZenoxXYZ/Generic-hackathon-starter-template) methodology docs.
  No code from it was used; all code was written during the event.
- Problem, rule language and Night 0 data: RUET CSE Fest 2K27 organisers (`problem_set/`).
