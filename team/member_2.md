# Member 2 — Rules + Facts: Gemini compiler, evaluator, features, built-in facts

Read `CONTRACTS.md` first. Source of truth: `Night_Watch_Rule_Language.pdf` (RL) — you need all of it,
especially §1.3–§1.8 and the keyword table §2. Deadline: everything merged by 21:00.

## Mission in 60 seconds
The grader streams banking events to our API. The bank's fraud rules arrive as **spoken English** (in
SESSION_START `config.rules` and in RULES_UPDATE `rules`). We turn each rule's English into an exact
condition tree, evaluate it on every money-out event, and report the value of every fact/feature the live
rules read. "Facts & features" (18) + "Rule engine" (14) = 32 of 100 marks are yours.

## You own
`app/rules/keywords.py`, `app/rules/compiler.py`, `app/rules/validate_tree.py`, `app/rules/evaluate.py`,
`app/features.py`, `app/explain.py`. Don't edit Member 1's files; read `Session` only through the contract.
Work on branch `m2-rules`. You can start before the repo exists: write the modules locally with the
layout from CONTRACTS.md and push when Member 1 shares the repo (~18:45).

## You also own deployment + online services
Repo: `https://github.com/FMAmax/GIGO`. You control Render, the Gemini API key/quota, and the keep-alive
monitor. Do this FIRST (≈15 min), then hand Codex the grunt work and get back to the rules:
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
1. `evaluate.py` (≈30 min) 2. `features.py` (≈60 min) 3. `compiler.py` + `validate_tree.py` (≈60 min)
4. `explain.py` (5 min). Member 3 writes tests for all of these; ask them for cases.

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

## 2. Facts (`features.py`) — RL §1.5–§1.6 and §2. `compute_fact(name, event, session)`
### event.<path>
Dotted path into the current event; absent or null → MISSING; `""` is present; arrays not addressable.

### Built-ins (only where stated, else MISSING)
| Fact | Rule |
|---|---|
| `account.balance` | `session.available(event["account_id"])` before this event. Money-out only. |
| `txn.hour` | Dhaka hour 0–23 of `ts` (ts is already +06:00: take chars 11–13). Money-out only. |
| `txn.geo_is_home` | `event.geo == event.customer.home_geo` exactly. Money-out events that carry `geo` (TRANSFER, MFS_CASHOUT); else MISSING. |
| `txn.amount_pct_of_monthly_avg` | `amount * 100 // max(1, avg_monthly_out)`. Money-out only. |
| `counterparty.is_new` | `first_seen is None`. TRANSFER only. |
| `counterparty.first_seen_days` | `(Dhaka date of ts − first_seen date).days`; MISSING if first_seen null. TRANSFER only. |
| `counterparty.confirmed_fraud` | `counterparty.account_id in session.confirmed_fraud_payees` (true/false). TRANSFER only. |
| `counterparty.mins_since_beneficiary_add` | latest earlier BENEFICIARY_ADD of the same customer with `beneficiary.account_id == counterparty.account_id`; floor minutes; MISSING if never. TRANSFER only. |
Money-out = TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY.

### Features `f.*` — make it a data table, not 40 functions
General rules (RL §1.6): history = `session.history` (valid, non-duplicate events already processed, seq
order, any decision, includes events from before the RULES_UPDATE). A past event counts only if it has the
same value at the feature's **key** as the current event; if the current event has no value at the key →
MISSING; a past event with no value at the key never counts. Window W: past `ts` in `[t − W·60, t]`
(seconds; both ends included). "Minutes since" = `(t − past_ts) // 60`. Some features also count the
current event "if it qualifies" (`inc`). Distinct counts compare `(type(v), v)` so values of different types differ.
Spec per feature: `(types, key, filter, window_min, inc, agg)`; `agg` ∈ count | distinct(field) | sum |
max | last(field) | mins_since. Count/sum/distinct → 0 if none; max/last/mins_since → MISSING if none;
`last` → also MISSING if that latest event lacks the field. Sum/max skip events without amount.
Keys: account = `account_id`, customer = `customer.id`, card = `card_id`, device = `device_id`,
payee = `counterparty.account_id`. OUT4 = TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY.

| keyword | types | key | filter | W | inc | agg |
|---|---|---|---|---|---|---|
| f.agents_90m | MFS_CASHOUT | account | – | 90 | yes | distinct agent_id |
| f.bills_20m | BILL_PAY | account | – | 20 | no | count |
| f.card_30m / f.card_cnt_5m / f.card_count_10m / f.card_txn_15m | CARD_TXN | card | – | 30/5/10/15 | no | count |
| f.card_max_120m | CARD_TXN | card | – | 120 | yes | max amount |
| f.card_max_30m | CARD_TXN | card | – | 30 | no | max amount |
| f.cash_count_60m | MFS_CASHOUT | customer | – | 60 | no | count |
| f.cash_max_45m | MFS_CASHOUT | account | – | 45 | no | max amount |
| f.cashouts_10m | MFS_CASHOUT | account | – | 10 | no | count |
| f.cp_senders_30m | TRANSFER | payee | – | 30 | yes | distinct account_id |
| f.cust_amt_60m | TRANSFER, LOGIN | customer | – | 60 | no | sum amount |
| f.dev_big_60m | TRANSFER, MFS_CASHOUT | device | amount ≥ 10000 | 60 | no | count |
| f.dev_fail_30m | LOGIN | device | success is False | 30 | no | count |
| f.dev_people_60m | LOGIN, TRANSFER | device | – | 60 | no | distinct customer.id |
| f.devices_60m | LOGIN | customer | – | 60 | no | distinct device_id |
| f.failed_25m, f.failed_logins_{20,30,45,60}m | LOGIN | customer | success is False | N | no | count |
| f.last_memo | TRANSFER | account | – | ∞ | no | last memo |
| f.last_out_memo | TRANSFER, MFS_CASHOUT | account | – | ∞ | no | last memo |
| f.last_reset_method | PASSWORD_RESET | customer | – | ∞ | no | last method |
| f.mins_since_device_change | DEVICE_CHANGE | customer | – | ∞ | no | mins_since |
| f.mins_since_fail | LOGIN | customer | success is False | ∞ | no | mins_since |
| f.mins_since_login | LOGIN | customer | success is True | ∞ | no | mins_since |
| f.mins_since_out | OUT4 | account | – | ∞ | no | mins_since |
| f.mins_since_reset | PASSWORD_RESET | customer | – | ∞ | no | mins_since |
| f.mins_since_sim_swap | SIM_SWAP | customer | – | ∞ | no | mins_since |
| f.new_device | DEVICE_CHANGE | customer | – | ∞ | no | last new_device_id |
| f.out_cnt_60m, f.out_count_{10,15,20,25,30}m | OUT4 | account | – | N | no | count |
| f.out_new_sum_90m | TRANSFER | account | first_seen missing/null | 90 | no | sum amount |
| f.out_sum_30m_inc | OUT4 | account | – | 30 | yes | sum amount |
| f.out_sum_{15,30,60,90}m | OUT4 | account | – | N | no | sum amount |
| f.payers_60m | TRANSFER | payee | – | 60 | no | distinct account_id |
| f.senders_15m | TRANSFER | payee | – | 15 | yes | distinct account_id |
| f.senders_to_cp_60m | TRANSFER | payee | – | 60 | yes | distinct account_id |
| f.small_card_10m | CARD_TXN | card | amount ≤ 100 | 10 | no | count |
| f.tr_max_60m | TRANSFER | account | – | 60 | no | max amount |
**Double-check every row against RL §2 before merging** — this table is a transcription. Any `f.` name
not in RL §2 (e.g. `f.out_count_45m`, a "risk score") → MISSING. Never compute it.
Note: MFS cash-outs have no `device_id`, so they never count for device-keyed features.

## 3. Compiler (`compiler.py`) — Gemini, strict JSON, validated, cached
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

## Night 0 check (do this by hand early)
Seq 6 TRANSFER at 23:20: SIM swap 23:05 → `f.mins_since_sim_swap` 15; failed logins 22:40 and 23:03 are in
[22:35, 23:20] → `f.failed_logins_45m` 2; `counterparty.is_new` true; `f.out_count_10m` 0 → R-ATO-02 fails
(15000 < 50000, 0 < 1), R-ATO-03 matches → HOLD, ACCOUNT_TAKEOVER, facts exactly those 4 keys.

## Checkpoints
| Time | You |
|---|---|
| 19:15 | evaluator done + Member 3's operator tests green |
| 20:00 | features + built-ins done; Night 0 facts right in fixture mode |
| 20:15 | Gemini compiler compiles Night 0 R-1/R-2 to exactly the RL §1.7 trees, < 4 s; merge #2 |
| 20:45 | paraphrase corpus from Member 3 compiles identically; tune prompt |
| 21:00 | final merge; after that only bug fixes Member 1 asks for |
| 21:25–21:55 | deployment freeze (see "You also own deployment") |
