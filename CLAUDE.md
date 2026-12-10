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
python -m venv .venv && .venv\Scripts\activate      # Windows (source .venv/bin/activate elsewhere)
pip install -r requirements.txt
uvicorn app.main:app --port 8000 --workers 1
pytest
```
