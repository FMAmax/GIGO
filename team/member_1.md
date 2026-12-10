# Member 1 — Lead / Integration: API, sequencer, ledger, pipeline, features & facts

Read `CONTRACTS.md` first. Source of truth: `Night_Watch_Problem_Statement.pdf` (PS) and
`Night_Watch_Rule_Language.pdf` (RL). Deadline: submit by 21:55, **no commits or redeploys after 22:00.**

## Mission in 60 seconds
The grader streams simulated banking nights (one `session_id` each) to `POST /decide`. We must put the
events back in `seq` order, keep balances/holds/freezes, run the live English rules (compiled by Member 2),
and return the one exact JSON answer within 8 s. Several nights run at once. Grading is field-by-field.

## Post-mortem rules that hit you (see AGENTS.md)
- You own `requirements.in`; regenerate the pinned `requirements.txt` with uv, never hand-edit pins.
- By **19:30** `main` must run end-to-end (validate -> sequencer -> pipeline -> rules), stubs allowed, and be live.
- Your Definition of Done is Member 3's harness green **against the live URL**.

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
`app/main.py`, `app/sequencer.py`, `app/session.py`, `app/pipeline.py`, `app/features.py`,
`app/timeutil.py`, `requirements.txt`, `README.md`, all merges into `main`, the submission form.

Validation is Member 2's `app/validate.py`: call `validate(raw_body, sessions) -> (event, None) | (None, (status, body))`
first; 400s change no state and never take a seq's turn.

## 1. Sequencer (`sequencer.py`) — out-of-order 12 marks + idempotency 9 marks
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

## 2. Ledger & pipeline (`session.py`, `pipeline.py`) — ledger 10, Taka 12, concurrency 12
Money-in: SALARY_CREDIT, REMITTANCE_IN. Money-out: TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY.
Available balance = opening − approved debits − open holds + credits.
Pipeline for every valid, new money event (PS §10.2), first step that answers ends it, except 5–7 always follow 4:
1. Money in → credit (even if frozen); `APPROVE`, `["NONE"]`, `matched_rules: []`, `actions: []`, no facts.
2. Account frozen → `DECLINE ["ACCOUNT_FROZEN"]`, `[]`, `[]`.
3. Available < amount → `DECLINE ["INSUFFICIENT_FUNDS"]`, `[]`, `[]`.
4. Rule engine: `res = evaluate_ruleset(compiled, get_fact)` with
   `get_fact = lambda name: compute_fact(name, event, session)` (yours, section 3). If no compiled rules (failed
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

## 3. Facts & features (`features.py`) — facts 18 marks (you write the values; Member 2's rules read them) — RL §1.5–§1.6 and §2. `compute_fact(name, event, session)`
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

## 4. README (rulebook requirement)
Setup, run, tech stack, architecture, how rules are compiled (Gemini), AI tools used (Claude Code, Codex,
Gemini), libraries, credit to the HADF template's process docs, the combination assumption, deployed URL.

## Checkpoints
| Time | You |
|---|---|
| 18:45 | repo + skeleton + /health pushed (done); question posted to organizers |
| 19:30 | sequencer done (use a stub validator until Member 2's `validate.py` lands); merge #1 |
| 20:00 | features + built-ins done; Night 0 seq 6 facts right in fixture mode |
| 20:15 | pipeline + ledger + verdicts done; merge #2 with Member 2; Night 0 runs end-to-end |
| 20:45 | Night 0 replay from Member 3 passes 100 % |
| 21:00 | merge #3: fixes from Member 3's failing scenarios |
| 21:25 | merge #4 FINAL; Member 2 confirms Render deployed it + live smoke passes; note commit hash |
| 21:30–21:50 | video (Member 3 records, you narrate), README final |
| ≤21:55 | submit form: base URL, repo link, commit hash, video. Make the repo public / share with organizers. Confirm Member 2 turned off Render auto-deploy. |

## Done when
Member 3's harness passes Night 0 and every scenario night against the **live URL**, and a 30-request rush on
one account never overspends.
