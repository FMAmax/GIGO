# Member 2 — Rules engine + request validation + deployment (your accounts)

Read `CONTRACTS.md` first. Source of truth: `Night_Watch_Rule_Language.pdf` (RL) — you need all of it,
especially §1.3–§1.8 and the keyword table §2. Deadline: everything merged by 21:00.

## Mission in 60 seconds
The grader streams banking events to our API. The bank's fraud rules arrive as **spoken English** (in
SESSION_START `config.rules` and in RULES_UPDATE `rules`). We turn each rule's English into an exact
condition tree and evaluate it on every money-out event (Rule engine, 14 marks). You also own request
validation (Validation, 7 marks) and the deployment, which runs on **your** Render/Gemini accounts. Member 1
now computes the fact/feature values (`app/features.py`); you consume them through `get_fact`.

## You own
`app/rules/keywords.py`, `app/rules/compiler.py`, `app/rules/validate_tree.py`, `app/rules/evaluate.py`,
`app/explain.py`, `app/validate.py` (request validation), and the deployment (`deploy` branch, via Codex). Don't edit Member 1's files; read `Session` only through the contract.
Work on branch `m2-rules`. You can start before the repo exists: write the modules locally with the
layout from CONTRACTS.md and push when Member 1 shares the repo (~18:45).

## You also own deployment + online services (on your accounts) — DO THIS FIRST
Full runbook: `docs/DEPLOY.md`. Agent prompt: `team/codex_deploy_prompt.md`. Config is already in the repo.

Repo: `https://github.com/FMAmax/GIGO`. The service is hosted on **your** Render account and uses **your**
Gemini API key, so your agent can do it directly. Do this FIRST (≈15 min), let your agent/Codex do the
clicking and config, then get back to the rules:
1. Open a Codex session on branch `deploy` and paste `team/codex_deploy_prompt.md`. It writes `render.yaml`,
   `.python-version`, `scripts/smoke_live.py`, keep-alive scripts, `docs/DEPLOY.md`, opens PR `deploy → main`.
   Ask Member 1 to merge it.
2. Render (free web service, region Singapore, from `main`, start command with `--workers 1`). Set env vars
   `GEMINI_API_KEY`, `GEMINI_MODEL` (and `GEMINI_MODEL_FALLBACK`) in the dashboard — never in git.
   The skeleton's `/health` is already on `main`, so you can deploy right away and confirm the URL works.
3. UptimeRobot (or cron-job.org) monitor on `https://<service>.onrender.com/health` every 5 min. Post the
   live URL in the team chat (Member 3 tests against it).
4. Gemini quota: enable billing on the key if at all possible, or prepare a second key/model as fallback.
5. **Freeze (21:25–21:55):** after Member 1's final merge, wait until Render shows that commit live, run
   `python scripts/smoke_live.py <url>`, tell Member 1 the deployed commit hash, then **turn OFF Auto-Deploy**
   in Render. No deploys after 22:00. Keep the monitor running until 14 Dec 22:00, and keep an eye on Render
   logs / Gemini quota during the 10–12 Dec evaluation window.

## Build order (do the deterministic parts first — they're testable without Gemini)
1. `evaluate.py` (≈30 min) 2. `validate.py` request validation (≈40 min) 3. `compiler.py` +
`validate_tree.py` (≈60 min) 4. `explain.py` (5 min). Member 3 writes tests for all of these; ask them for cases.

## 1. Evaluator (`evaluate.py`) — RL §1.3–§1.4
- `all`: every child true (empty → true). `any`: one child true (empty → false). `not`: negation.
- **Every leaf except `is_missing` is false if the fact is MISSING, None, or a type the op/value doesn't
  accept — including `neq` and `not_in`.** A surrounding `not` then flips it to true (intended).
- Types are strict: `type(fact) is type(value)` style. **Booleans are not numbers** (`True == 1` must be
  false). `eq/neq`: same JSON type, exact string compare (case-sensitive, no trim).
- `gt gte lt lte`: fact and value must be int (not bool). Ints may exceed 32 bits (Python is fine).
- `in / not_in`: value is a list; fact equals one / none of the elements; an element of a different type
  never equals; empty list: `in` false, `not_in` true (but still false if the fact is missing!).
- `contains_any`: fact must be a str; `unicodedata.normalize("NFC", s).lower()` on both sides; substring;
  empty list → false; an empty-string element matches any present string.
- `is_missing`: true iff fact is MISSING or None.
- `evaluate_ruleset`: enabled rules sorted by `(priority, id)` (id in ascending codepoint order = plain
  Python string sort). Walk in order; a matching rule is appended to `matched`; if it has `stop: true`, stop.
  Combination (our documented assumption, keep it in this one function): decision = most severe of the
  matched (DECLINE > HOLD > APPROVE); reason_codes = matched reasons in order, de-duplicated, drop "NONE"
  unless nothing else; no match → `default`. `freeze` = any matched DECLINE rule with `then.freeze`.
- `facts_read(compiled)`: every fact name in enabled rules that does not start with `event.`, de-duped.
  Unknown names may stay (they print null; not graded).

## 2. Request validation (`app/validate.py`) — Validation 7 marks
Contract: `validate(raw_body: bytes, sessions: dict) -> (event, None)` or `(None, (status, {"error": CODE}))`.
`sessions` maps session_id → Session (has `.config['accounts']`). Member 1 calls it before the sequencer.
400s change no state and do NOT take the seq's turn.
Check before anything is stored or parked. Each invalid test event has exactly one problem.
- `MALFORMED_JSON`: body not JSON, or not a JSON object.
- `MISSING_FIELD`: a required field absent **or null**. Envelope: `session_id, seq, type, ts, received_at`.
  Per type (PS §7.3): every listed field; nested blocks too (customer: id, segment, age_band,
  account_age_days, last_active_days, avg_monthly_out, home_geo; counterparty: account_id, bank, name,
  and the **key** first_seen (its value may be null); merchant: id, category, country; beneficiary:
  account_id, bank, name; config: night_start, night_end, hold_capacity_per_hour, gap_timeout_ms,
  accounts, rules). `memo` is optional and may be null.
- `INVALID_FIELD`: wrong JSON type (bools are NOT ints: `True` must fail an int check — use
  `type(x) is int`), amount ≤ 0 or not an int, unknown enum (rail NPSB/BEFTN/RTGS/INTERNAL, entry_mode
  ONLINE/POS, verdict FRAUD/LEGIT, segment, age_band), timestamp not exactly `YYYY-MM-DDTHH:MM:SS+06:00`
  (regex + real date check), `success` not bool, `first_seen` not `YYYY-MM-DD` or null, seq not a positive int.
- `UNKNOWN_TYPE`: type not one of the 15 types.
- `UNKNOWN_SESSION`: any non-SESSION_START event whose session_id has had no SESSION_START.
- `UNKNOWN_ACCOUNT`: a money event's `account_id`, or an INTERNAL transfer's `counterparty.account_id`,
  not in `config.accounts`.
Unknown extra fields: ignore.

## 3. Compiler (`compiler.py`) — Gemini, strict JSON, validated, cached
**Post-mortem rules:** do NOT pass `response_schema` (last round Gemini returned HTTP 400 on every call in
production because of it). Use `response_mime_type="application/json"` and validate yourself. Call
`app.diag.record("gemini_primary" | "gemini_fallback" | "compile", "ok" | "error" | "timeout" | "invalid", detail)`
on every attempt, so a dead provider shows up at `/version` and as a WARNING log. Prove it works on the
**deployed** service with `scripts/doctor.py --url`, not just on your laptop.

- `pip install google-genai`. Key from env `GEMINI_API_KEY`; model from env `GEMINI_MODEL`
  (try a current Flash model; list available ones with `client.models.list()`).
  ```python
  from google import genai
  from google.genai import types
  client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
  resp = await asyncio.wait_for(client.aio.models.generate_content(
      model=MODEL, contents=prompt,
      config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json")),
      timeout=5.5)
  ```
- **One call per ruleset** containing only the rules whose text isn't cached; cache `text -> {when, then,
  stop}` forever (hidden nights may reuse texts). `id/priority/enabled/version/default` come from the JSON,
  never from the model.
- System prompt = paste **RL §1.3, §1.4, §1.5, §1.6, §1.7 and the whole keyword table §2 verbatim** (extract
  the text from the PDF once and keep it in `app/rules/rule_language.txt`), then these instructions:
  - Output `{"rules":[{"id":..., "when": <condition>, "then": {"decision","reason","freeze"}, "stop": bool}]}`.
  - Use only keywords from the table; map each phrase to exactly one keyword; add **nothing** the text
    doesn't say (no `event.type` leaf unless the text names the event type as its own condition).
  - Few-shot: the two R-2 rules of Night 0 and their compiled form (RL §1.7 page 8). Note "a transfer to a
    payee they have never paid before" → just `counterparty.is_new eq true`.
  - Numbers stay ints exactly as written; quoted strings exact (case, spaces, Bangla); "the number 1" /
    "the string \"7000\"" mean that JSON type; plain-word enums → the exact enum ("sent by RTGS" →
    `event.rail eq "RTGS"`, "elderly customers" → segment `"ELDERLY"`, "aged 60 or more" → age_band `"60+"`).
  - Boundaries: "X or more"/"at least X" gte; "X or less"/"no more than X" lte; "more than X" gt; "less
    than X" lt. "is not equal to" → neq; "it is not the case that …" → not over the whole group;
    "is missing or null" → is_missing; "is one of / is none of" → in / not_in; "contains any of these,
    ignoring case" → contains_any; empty list/group said explicitly → empty array/group.
  - Outcome: approve/hold/decline; reason words → enum (NONE = "with no fraud reason"); "freeze the account"
    → freeze true (else false); "don't check any further rules" → stop true; "keep checking the rest" → false.
  - Something the table doesn't define → still emit a leaf with fact `"unknown.<snake_name>"` (reads missing).
- `validate_tree.py`: ops in the allowed set; numeric ops have int (non-bool) values; in/not_in/contains_any
  have lists (contains_any of strings); decision/reason enums valid; freeze only true on DECLINE; stop is
  bool; depth ≤ 6. Invalid → retry once with the error appended; still invalid / timeout / API error →
  raise `CompilationFailed` (→ 422). Total budget **≤ 6.5 s** including the retry.
- **Fixture mode** `NW_COMPILER=fixture`: look each text up in `tests/rules_fixture.json`
  (`{text: {when, then, stop}}`, written by Member 3) — lets the pipeline be tested with no network.
- **Quota risk:** the free Gemini tier has per-minute and per-day limits, and grading runs for 48 h with many
  nights. Caching + one call per ruleset is mandatory. Strongly suggest the team enables billing on the key
  (pennies) or keeps a second key + second model as fallback (`GEMINI_MODEL_FALLBACK`).

## 4. Explanation (`explain.py`) — required on money events, not scored
Mirror Night 0: `"HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, ..."`.

## Night 0 check (do this by hand early; facts come from Member 1's features)
Seq 6 TRANSFER at 23:20: SIM swap 23:05 → `f.mins_since_sim_swap` 15; failed logins 22:40 and 23:03 are in
[22:35, 23:20] → `f.failed_logins_45m` 2; `counterparty.is_new` true; `f.out_count_10m` 0 → R-ATO-02 fails
(15000 < 50000, 0 < 1), R-ATO-03 matches → HOLD, ACCOUNT_TAKEOVER, facts exactly those 4 keys.

## Checkpoints
| Time | You |
|---|---|
| 19:15 | evaluator done + Member 3's operator tests green |
| 19:45 | request validation done + Member 3's validation night green |
| 20:15 | Gemini compiler compiles Night 0 R-1/R-2 to exactly the RL §1.7 trees, < 4 s; merge #2 |
| 20:45 | paraphrase corpus from Member 3 compiles identically; tune prompt |
| 21:00 | final merge; after that only bug fixes Member 1 asks for |
| 21:25–21:55 | deployment freeze (see "You also own deployment") |
