# Instructions for coding agents (Claude Code, Codex, Gemini CLI, …)

This repo is a 4-hour hackathon build (RUET CSE Fest "Byte City", Mission 01 "Night Watch",
10 Dec 2026, 18:00–22:00 BST). Three people work in parallel, each with their own agent.

## Step 1 — find out which member you work for
Ask your human: **"Which member are you: 1, 2 or 3?"** if they haven't said. Then read, in this order:
1. `team/member_<N>.md` — your human's scope, files they own, exact semantics, checkpoints.
2. `CONTRACTS.md` — shared interfaces and file ownership. Code against these exactly.
3. The official spec in `problem_set/`: `Night_Watch_Problem_Statement.pdf`,
   `Night_Watch_Rule_Language.pdf`, `Night_Watch_Night_0.json`, `Byte-City-Rulebook.pdf`.

| Member | GitHub | Role | Branch |
|---|---|---|---|
| 1 | FMAmax | Lead / integration: API, sequencer, ledger, pipeline, **features & built-in facts**, README, submission | `m1-core` |
| 2 | abidhasan9538 | Rules engine (Gemini compiler, evaluator, explanation), **request validation**, and **deployment on his own Render/Gemini accounts** (keep-alive, freeze) | `m2-rules`, `deploy` |
| 3 | ZenoxXYZ | All testing: replay harness, scenario nights, rule corpus, rush test, live checks | `m3-tests` |
| Deploy | Codex session run by **Member 2** (`team/codex_deploy_prompt.md`) | Render config, smoke script, keep-alive, DEPLOY.md | `deploy` |

## Lessons from our last round (GridWise post-mortem) — non-negotiable
Last time the product was correct but we deployed 9 minutes before the deadline, the primary LLM returned
HTTP 400 on every request in production (hidden by a fallback), and nothing was ever tested on the deployed URL.
1. **Deployed from minute one.** `main` auto-deploys to Render (Member 2's account, `docs/DEPLOY.md`).
   Whatever is on `main` is live. **Done = green against the LIVE URL**, not localhost:
   `python scripts/doctor.py --url <live>` and `python scripts/smoke_live.py <live>`.
2. **The environment is a file.** Python from `.python-version` (3.13); exact pins in `requirements.txt`
   (generated from `requirements.in`: `uv pip compile requirements.in --python-version 3.13 --universal -o requirements.txt`).
   Set up only with `./setup.ps1` / `./setup.sh`. Only Member 1 changes dependencies.
3. **Degradation is loud.** Every retry, fallback, timeout or provider error calls
   `app.diag.record(component, outcome, detail)` → WARNING log + counters at `GET /version`.
   A run where the primary never succeeded is a failure, even if every answer was 200.
4. **Gemini: no `response_schema`** (its `additionalProperties` handling caused last round's 400).
   Use `response_mime_type="application/json"`, then validate the JSON ourselves.
5. **Integrate early.** An end-to-end path (validate → sequencer → pipeline → rules) exists on `main` by 19:30,
   even with stubs, and Member 3's harness runs against the live URL from then on. Unit tests alone don't count.
6. **Timekeeper = Member 3.** Calls the merges (19:30, 20:15, 21:00), the freeze (21:25) and submission (21:55).
   After the freeze nothing merges except what the timekeeper allows.
7. **Free tier sleeps.** UptimeRobot monitor on `/health` every 5 min is mandatory (Starter plan if possible).

## Coordination protocol (GitHub is the source of truth)
- **Coordination board:** pinned issue #4 — milestones and blockers, updated by Member 1 (coordinator).
- **Need something from another member?** Open an issue assigned to them with label `m1`/`m2`/`m3`
  (+ `blocker` if you are stuck) and the milestone it's needed by. Don't wait in chat.
- **Every merge to `main`** (code, not docs-only) that passes CI → the `verify-ping` workflow opens a `needs-verify` issue
  assigned to Member 3 (ZenoxXYZ). Once repo variable `LIVE_URL` is set it first waits for Render to serve that
  exact commit and attaches the live Night 0 smoke + doctor output. Member 3 closes it `verified`, or labels it
  `failed-verify` and @mentions the owner.
- **CI red on `main`** → a `blocker` issue is opened for Member 1 automatically.
- Merge to `main` via PR from your branch (CODEOWNERS requests the right reviewer) or ask Member 1.
- Your open work: `gh issue list -R FMAmax/GIGO --assignee @me`

## Hard rules
- **Only edit files your member owns** (see `CONTRACTS.md`). Need a change elsewhere? Tell your human to
  ask the owner. Never change a contract silently.
- Work on your member's branch; Member 1 merges into `main` at 19:30, 20:15, 21:00, 21:25.
  Commit small and often (the rulebook requires regular commits).
- **All code must be written during the event.** Do not paste in code from other projects or templates.
- The spec PDFs win over everything, including these notes. Enforce rule texts exactly; never add fraud
  checks of your own.
- Never commit secrets (`GEMINI_API_KEY` goes in env vars / Render dashboard only). `.env` is gitignored.
- One uvicorn worker only — all state is in memory.
- **Nothing may be pushed or deployed after 22:00 on 10 Dec 2026** (it zeroes our score).

## Run locally
```
./setup.ps1          # Windows (needs uv) - or ./setup.sh; creates .venv from the pins, runs doctor
.venv\Scripts\activate
uvicorn app.main:app --port 8000 --workers 1
pytest
python scripts/doctor.py --url <live-url>      # after every merge/deploy
python scripts/smoke_live.py <live-url>
```
