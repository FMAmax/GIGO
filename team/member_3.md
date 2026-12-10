# Member 3 — All Testing: harness, scenario nights, rule corpus, load, live smoke

Read `CONTRACTS.md` first. Source of truth: `Night_Watch_Problem_Statement.pdf` (PS),
`Night_Watch_Rule_Language.pdf` (RL), `Night_Watch_Night_0.json`. You start **now**; you need no app code
to begin. There is no grader during the contest — **you are the grader.** Deadline: final live run 21:25.

## Mission in 60 seconds
The grader streams banking events (many small "nights", one `session_id` each) to `POST /decide` and
compares every field of our JSON answer with the one correct answer: HTTP status/error code, `decision`,
`reason_codes`, `matched_rules`, `actions`, `balance_after`, and each value inside `facts` (`explanation`
is not scored). Your job: make it impossible for us to ship a wrong answer we could have caught.

## You are also the TIMEKEEPER (post-mortem action 6)
**How you get pinged to verify, and how to answer: [`team/VERIFY_PINGS.md`](VERIFY_PINGS.md). Read it first.**
You own the clock. Call in the team chat: merge #1 19:30, merge #2 20:15, merge #3 21:00, **freeze 21:25**,
submit **21:55**. After the freeze nothing merges unless you allow it. From 19:30 run your harness against the
**live URL** after every merge (`scripts/smoke_live.py` and `scripts/doctor.py --url` already exist) and flag
any `/version` degradation counter: a 200 produced by a fallback is still a failure.

## You own
Everything under `tests/` (branch `m3-tests`): `tests/replay.py`, `tests/nights/*.json`,
`tests/rules_fixture.json`, `tests/rules_corpus.json`, `tests/test_*.py`, `tests/rush.py`.
Report failures to the owner (Member 1: ordering/ledger/pipeline/features & facts; Member 2: rule translation/evaluation, request validation, deployment) with the night file
and the diff. Don't fix their code yourself unless they ask.

## 1. Replay harness `tests/replay.py` (first, by 19:00)
`python tests/replay.py --base-url http://127.0.0.1:8000 tests/nights/night0.json [--fresh]`
- Night file format = Night 0's: `{"night", "waves":[{"kind":"ooo","order":[4,3]}], "deliveries":[{"event",
  "wave", "block"?, "status", "body"}]}`. Copy `Night_Watch_Night_0.json` to `tests/nights/night0.json`.
- Sending: `wave: "seq"` deliveries one at a time, waiting for each response. An `ooo` block: send its
  deliveries **concurrently** in the order given by `waves[block].order`, ≤100 ms apart (use `httpx.AsyncClient`).
  Extra kinds you add for your own nights: `"dup"` (send again later), `"late"` (sleep ≥4 s, then send),
  `"drop"` (never send — just leave it out of the file).
- `--fresh`: rewrite every `session_id` to `<id>-<random>` so repeated runs against the live URL never
  collide with stored sessions.
- Compare: status; for errors the `error` code; for 200 every graded field; `facts` key by key (expected
  keys must match, null included); ignore `explanation` but assert it's a non-empty string on money events.
  Print a per-delivery PASS/FAIL table, latency per request (flag > 2 s; 8 s is a fail), and a summary.
- Also run it from pytest: `tests/test_nights.py` parametrised over `tests/nights/*.json` against a local
  uvicorn (start it in a fixture with `NW_COMPILER=fixture`).

## 2. Rule fixtures (so the pipeline is testable without Gemini) — by 19:15
`tests/rules_fixture.json`: `{ "<exact rule text>": {"when": ..., "then": {"decision","reason","freeze"}, "stop": bool} }`.
Start with Night 0's three texts (R-1 R-ATO-02, R-2 R-ATO-02, R-2 R-ATO-03 — compiled forms in RL §1.7).
Every rule text you invent for scenario nights goes in here with its exact tree. Member 2's compiler reads
this file when `NW_COMPILER=fixture`. Write texts in the desk's style (RL §1.7): digits, quoted strings,
"X or more", "either … or …", outcome words "decline it as …, freeze the account, and don't check any
further rules".

## 3. Rule-translation corpus `tests/rules_corpus.json` (for Member 2's prompt) — by 20:15
~20 compiled trees × 2–3 different wordings each (outcome first/last, one or two sentences, lists, `not`,
`is missing or null`, "the number 1", "the string \"7000\"", Bangla memo words in quotes, "elderly
customers", "sent by RTGS", "contains any of these, ignoring case", empty lists said explicitly, nested
"either … or …" inside "all of these"). Cover many different keywords from RL §2, including one that the
table does NOT define (e.g. "a risk score of 80 or more", "outgoing payments in the 45 minutes before" —
there is no 45-minute window) which must compile to a leaf that reads missing.
`tests/test_compiler_corpus.py` (marked `@pytest.mark.live`): compile each wording with real Gemini and
assert the tree equals the expected one (order of `all`/`any` children may differ — compare as sets or
canonicalise), and time each call (< 4 s target).

## 4. Scenario nights `tests/nights/*.json` — the core of your work (19:00 → 21:00)
Small nights (5–15 events), each aimed at one mechanic, expected bodies computed **by hand from the
spec** (write the reasoning as a `"_why"` field on the delivery — the harness ignores it). Priority order:

| # | Night | What it proves (marks) |
|---|---|---|
| 1 | `ledger_basic` | salary/remittance credit APPROVE ["NONE"] + balance_after; INSUFFICIENT_FUNDS; APPROVE debits; DECLINE changes nothing (Ledger 10) |
| 2 | `hold_verdicts` | HOLD reserves; FRAUD verdict releases; LEGIT captures; verdict on non-HOLD / already-resolved / future seq does nothing; all verdicts answer ACK (Ledger, Taka) |
| 3 | `internal_transfer` | approved INTERNAL credits receiver now; held INTERNAL credits receiver only on LEGIT; UNKNOWN_ACCOUNT for a bad INTERNAL payee |
| 4 | `freeze` | DECLINE rule with freeze → `actions:[{"type":"FREEZE","account_id":...}]`; later money-out → ACCOUNT_FROZEN with `matched_rules:[]`; incoming credit still lands |
| 5 | `hold_capacity` | capacity 1: 2nd HOLD in the same Dhaka hour → APPROVE ["HOLD_CAPACITY_EXCEEDED"], matched_rules unchanged, money debited; next hour has capacity again |
| 6 | `ooo_waves` | seqs sent in reverse inside a wave are answered as if in order (Out-of-order 12) |
| 7 | `lost_and_late` | seq k never arrives → k+1 answered after ~1.5 s; late copy of k ≥4 s later → 409 STALE_SEQ |
| 8 | `duplicates` | same seq + same payload → identical body (even after a RULES_UPDATE changed the rules); same seq + different payload → 409 PAYLOAD_MISMATCH; duplicate SESSION_START (Idempotency 9) |
| 9 | `validation` | one event per code: MALFORMED_JSON (send raw text), MISSING_FIELD (field absent / null), INVALID_FIELD (amount 0, amount "5", amount true, bad rail, bad timestamp), UNKNOWN_TYPE, UNKNOWN_SESSION, UNKNOWN_ACCOUNT — then the valid event for that seq still works (400s don't take the turn) (Validation 7) |
| 10 | `rules_update_history` | a RULES_UPDATE adds a rule reading a feature no earlier rule read; it must count events from before the update (RL §1.6 item 2) |
| 11 | `multi_match_stop` | two non-stop rules match → both in matched_rules; a stop rule stops later rules; disabled rule skipped; priority ties broken by id |
| 12 | `operators` | `neq`/`not_in` on a missing fact are false; `not` around them true; "equals the number 1" vs a boolean never matches; contains_any is case-insensitive + NFC; empty `in` false / `not_in` true; `is_missing` on null memo |
| 13 | `feature_windows` | an event exactly W minutes before counts (both ends included); `_inc` features count the current event; `facts` lists exactly the facts enabled rules read, never `event.*`, null when missing |
| 14 | `confirmed_fraud` | FRAUD verdict on a TRANSFER marks its payee; a later transfer to that payee has `counterparty.confirmed_fraud: true` |
| 15 | `isolation` | two sessions with the same account ids, run concurrently, stay independent (Isolation 6) |

Rules for these nights: use your own fixture texts (section 2). Run every night in fixture mode, then once
with real Gemini before 21:00.

## 5. Concurrency rush `tests/rush.py` — by 20:30
One session, one account with balance 10 000, then ~30 concurrent TRANSFERs of 1 000 each with consecutive
seqs fired at once (shuffled). Expect: exactly 10 APPROVE, 20 INSUFFICIENT_FUNDS, final balance 0, no
negative balance, all answered < 8 s. Also run 5 different nights concurrently (Concurrency 12).

## 6. Live checks (the deployed Render URL; Member 2 owns deployment)
At 20:15, 21:00 and after the final deploy (~21:25): `python tests/replay.py --base-url https://<render-url>
--fresh tests/nights/*.json` + `rush.py` against live. Report the pass rate to Member 1 in the team chat.
Last check after 21:25: GET /health is 200 and the keep-alive monitor is green.

## 7. Video (21:30–21:50)
Record a 3–5 minute screen video: architecture, how English rules become trees (Gemini + validation +
cache), ordering/idempotency, ledger, and the harness passing. Member 1 narrates; you drive the screen.

## Hand-computing tips (where people get it wrong)
- Available balance = opening − approved debits − open holds + credits. `balance_after` is the account's
  available balance after the event.
- Features use only events already processed in that night, in seq order; lost/invalid/duplicate events are
  not in history; the current event counts only for features marked "also counts if it qualifies".
- Minutes since = whole minutes, rounded down. Windows are `[t − W, t]` inclusive.
- Facts appear only on money-out events that reached the rule engine (not on frozen/insufficient-funds
  declines, not on incoming money).
- Our multi-match assumption: decision = most severe matched; reason_codes = matched reasons in order,
  de-duplicated. Mark nights that depend on it with `"_assumption": true` so we can flip them fast.
