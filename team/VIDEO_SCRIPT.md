# Explanation video — script (Member 1 records, 21:35–21:50, target 4–5 min)

Used only as a tie-breaker, so: clear, honest, show it working. Screen-record browser + terminal; talk over it.

## Before you hit record (2 min)
- Terminal in the repo, `.venv` active. Browser tabs: GitHub repo `FMAmax/GIGO` (README), live `/version`,
  board issue #4, the release-acceptance verify issue from Member 3.
- Live URL: `https://gigo-night-watch.onrender.com`. Fresh session ids are added automatically by the scripts.

## 0:00 – 0:30 · Who and what
"We're team GIGO. Night Watch is Byte City Bank's real-time fraud rule engine: one HTTPS service, `/health` and
`/decide`. It receives every event of a banking night, puts them back in order, keeps every balance exact,
turns the risk desk's spoken-English rules into exact rules with an LLM, and answers each event within 8 seconds."

## 0:30 – 1:30 · Architecture (show README diagram)
- Request → **validation** (all 400 codes; invalid events don't consume their seq)
- → **sequencer**: one night per session, strict seq order, early events parked, a missing seq is given up after
  the gap timeout and a late copy gets 409 STALE_SEQ; duplicates return the stored answer verbatim.
  "Processing one event at a time per night is also why a rush of 30 payments can never overspend."
- → **pipeline**: money in, frozen, funds, rule engine, analyst hold capacity per Dhaka hour, freeze, apply.
- → **features**: every keyword of the table as one data table; history includes events before a rules update.

## 1:30 – 2:45 · The AI part: English rules → exact rules (show `app/rules/`)
- Groq (primary) compiles each rule text into the exact condition tree, using the official keyword table and the
  desk's speaking conventions; Gemini is the fallback. id/priority/enabled/default come from JSON, never the model.
- Output is validated, cached by text, compiled eagerly the moment a rules update arrives, and any failure is a
  422 — never a crash.
- **Be honest — this is our strongest story:** "LLMs produce trees that are valid but wrong. We saw it live:
  a missing `f.` prefix, and a near-twin keyword. So we made degradation loud." Show live `/version`: provider
  ok/error counts, fallbacks, `compile_repair`. "A 200 produced by a fallback is still checked."

## 2:45 – 4:00 · Proof it works (live)
```powershell
python scripts/smoke_live.py https://gigo-night-watch.onrender.com          # Night 0, field-by-field
python tests/replay.py --base-url https://gigo-night-watch.onrender.com --fresh tests/nights/validation.json
```
(Use night files that exist in `tests/nights/`; keep it to 2 runs to protect the provider quota.)
- Show Member 3's release-acceptance issue: Night 0, validation, ledger/holds/freeze, out-of-order, duplicates,
  lost events, isolation, the 30-request rush (10 approved, 20 declined, balance 0).

## 4:00 – 4:40 · How we worked
- Three members, file ownership, GitHub issues for every dependency; every merge to `main` auto-opened a
  verification issue for our tester, with a live smoke run of the deployed commit attached.
- Deployed in the first hour; every check ran against the live URL, not just localhost.
- AI tools: Claude Code, Codex for engineering; Groq + Gemini at runtime. Every member can explain the code.

## 4:40 – 5:00 · Close
- Multi-rule combination follows the organizers' clarification: strictest decision wins, reasons only from rules with that decision.
- "Thanks — team GIGO."

After recording: upload, paste the link into the submission form (Member 1 submits by 21:55).
