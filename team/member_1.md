# Member 1 — Lead / Integration: API, validation, sequencer, ledger, pipeline

Read `CONTRACTS.md` first. Source of truth: `Night_Watch_Problem_Statement.pdf` (PS) and
`Night_Watch_Rule_Language.pdf` (RL). Deadline: submit by 21:55, **no commits or redeploys after 22:00.**

## Mission in 60 seconds
The grader streams simulated banking nights (one `session_id` each) to `POST /decide`. We must put the
events back in `seq` order, keep balances/holds/freezes, run the live English rules (compiled by Member 2),
and return the one exact JSON answer within 8 s. Several nights run at once. Grading is field-by-field.

## Your first 15 minutes (unblocks everyone)
1. ✅ Done: repo `FMAmax/GIGO` (private), skeleton, branches, collaborators invited.
2. Push a skeleton: `app/main.py` with `GET /health -> {"status":"ok"}` and a stub `POST /decide`,
   `requirements.txt`, empty package files from the layout in `CONTRACTS.md`, `CONTRACTS.md` itself,
   `.gitignore` (`.venv`, `.env`, `__pycache__`).
3. Deployment and all online services (Render, Gemini key, keep-alive monitor) belong to **Member 2**.
   Your part: merge Member 2's `deploy → main` PR, keep `requirements.txt` in step with what the deploy needs.
4. Post one message on the organizers' Facebook / email asking: *"When several rules match and none
   stops, how are decision and reason_codes combined?"* (our assumption is in CONTRACTS.md).

Do NOT copy code from the HADF template repo (pre-written code is banned). Only its process docs.

## You own
`app/main.py`, `app/validate.py`, `app/sequencer.py`, `app/session.py`, `app/pipeline.py`,
`app/timeutil.py`, `requirements.txt`, `README.md`, all merges into `main`, the submission form.

## 1. Validation (`validate.py`) — 400s change no state and do NOT take the seq's turn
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

## 2. Sequencer (`sequencer.py`) — out-of-order 12 marks + idempotency 9 marks
State per session: `next_seq`, `parked: {seq: (event, future)}`, `stored: {seq: (status, body, payload)}`,
`given_up: set`, one `asyncio.Lock`, and a gap timer.
- SESSION_START is sent alone; the grader waits for its ACK. It creates the Session, `next_seq = 2`.
- On arrival of a valid event with seq `s`:
  - `s` in `stored` → same payload: return the stored (status, body) **verbatim** (even if rules changed
    since); different payload → `409 PAYLOAD_MISMATCH`. Compare payloads as parsed JSON (dict equality).
  - `s` in `given_up` (or `s < next_seq` and not stored) → `409 STALE_SEQ`.
  - `s` already parked → same payload: await the same future; different → 409 PAYLOAD_MISMATCH.
  - `s == next_seq` → process it, then drain consecutive parked seqs.
  - `s > next_seq` → park it with a future and make sure a gap timer is running for `next_seq`.
- Gap timer: `config.gap_timeout_ms` (1500 ms). When it fires and `next_seq` still hasn't arrived: add it to
  `given_up`, `next_seq += 1`, drain; if there is still a parked event beyond a new hole, start a new timer.
  A late copy of a given-up event arrives ≥4 s later → STALE_SEQ.
- Processing must be strictly one event at a time per session, in seq order (this alone makes the
  30-request rush correct — never approve a debit twice). Different sessions run concurrently.
- **Eager compile:** when a SESSION_START / RULES_UPDATE arrives (even if parked), immediately start
  `asyncio.create_task(compile_ruleset(...))` and keep the task; when its turn comes, `await` it. Events
  behind it then don't wait for Gemini twice.
- A 422 (COMPILATION_FAILED) takes its turn and is stored; duplicates get the same 422.
  Failed SESSION_START → night exists, no rules (every rule-engine event gets the default).
  Failed RULES_UPDATE → previous ruleset stays.
- Every response must leave within 8 s. Keep a total compile timeout of ~6.5 s.
- Memory: drop a session ~30 min after its last event (keep stored responses until then).

## 3. Ledger & pipeline (`session.py`, `pipeline.py`) — ledger 10, Taka 12, concurrency 12
Money-in: SALARY_CREDIT, REMITTANCE_IN. Money-out: TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY.
Available balance = opening − approved debits − open holds + credits.
Pipeline for every valid, new money event (PS §10.2), first step that answers ends it, except 5–7 always follow 4:
1. Money in → credit (even if frozen); `APPROVE`, `["NONE"]`, `matched_rules: []`, `actions: []`, no facts.
2. Account frozen → `DECLINE ["ACCOUNT_FROZEN"]`, `[]`, `[]`.
3. Available < amount → `DECLINE ["INSUFFICIENT_FUNDS"]`, `[]`, `[]`.
4. Rule engine: `res = evaluate_ruleset(compiled, get_fact)` with
   `get_fact = lambda name: compute_fact(name, event, session)` (Member 2). If no compiled rules (failed
   SESSION_START) → default decision/reason.
5. HOLD and this Dhaka clock hour's capacity used up → decision `APPROVE`, reason_codes
   `["HOLD_CAPACITY_EXCEEDED"]`, matched_rules unchanged. Capacity = `hold_capacity_per_hour` final HOLDs per
   hour (by the event's `ts` hour, e.g. 23:00–23:59). A HOLD turned into APPROVE doesn't use capacity.
   Capacity never comes back in that hour.
6. Final DECLINE and `res["freeze"]` → `actions: [{"type":"FREEZE","account_id": <account_id>}]`, freeze
   account for the rest of the night. Otherwise `actions: []`.
7. Apply money: APPROVE debits; HOLD reserves; DECLINE nothing. Approved INTERNAL transfer credits the
   receiving A- account immediately. Set `balance_after` = available of account_id after this event.
   `facts` = `{name: value-or-null for name in facts_read(compiled)}` (only for events that reached step 4;
   others send `{}` or omit). `explanation` = `build_explanation(...)` on every money event.
Store the response under its seq. Append the event to `session.history` AFTER processing it (history must
not include the current event while computing facts), whatever the decision, for ALL valid events
(including non-money, RULES_UPDATE, verdicts).

Non-money events: plain ACK. ANALYST_VERDICT (PS §10.4), also ACK:
- If our stored decision for `ref_seq` was HOLD and the hold is still open: FRAUD → release the reserved
  amount; LEGIT → capture it (final debit) and, for INTERNAL, credit the receiver. Otherwise no money effect.
- FRAUD verdict on a TRANSFER (whatever we decided) → add its `counterparty.account_id` to
  `session.confirmed_fraud_payees`.

## 4. README (rulebook requirement)
Setup, run, tech stack, architecture, how rules are compiled (Gemini), AI tools used (Claude Code, Codex,
Gemini), libraries, credit to the HADF template's process docs, the combination assumption, deployed URL.

## Checkpoints
| Time | You |
|---|---|
| 18:45 | repo + skeleton + /health pushed (done); question posted to organizers |
| 19:30 | validation + sequencer done with a fake engine; merge #1 |
| 20:15 | pipeline + ledger + verdicts done; merge #2 with Member 2; Night 0 runs end-to-end |
| 20:45 | Night 0 replay from Member 3 passes 100 % |
| 21:00 | merge #3: fixes from Member 3's failing scenarios |
| 21:25 | merge #4 FINAL; Member 2 confirms Render deployed it + live smoke passes; note commit hash |
| 21:30–21:50 | video (Member 3 records, you narrate), README final |
| ≤21:55 | submit form: base URL, repo link, commit hash, video. Make the repo public / share with organizers. Confirm Member 2 turned off Render auto-deploy. |

## Done when
Member 3's harness passes Night 0 and every scenario night against the **live URL**, and a 30-request rush on
one account never overspends.
