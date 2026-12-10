# Deploy runbook — owner: Member 2 (Render, Groq and Gemini)

Deploy FIRST, then build. Every merge to `main` auto-deploys in ~2 min, so whatever is on `main` at the
deadline is already live (post-mortem action 1).

## Now (≤ 15 min)
1. Render → New → **Blueprint** → connect GitHub → repo `FMAmax/GIGO` → it reads `render.yaml`.
   (Member 2 must have accepted the collaborator invite; grant Render access to the repo.)
2. Set `GROQ_API_KEY` and `GEMINI_API_KEY` in the dashboard. The Blueprint sets `NW_PRIMARY=groq`, `GROQ_MODEL=openai/gpt-oss-20b`, and `GEMINI_MODEL=gemini-3.5-flash-lite`.
3. Plan: `free` sleeps after 15 min idle (cold start can exceed the 8 s limit). Prefer **Starter** if anyone
   can pay ~$7; otherwise step 4 is mandatory.
4. UptimeRobot (free) → HTTP monitor → `https://<service>.onrender.com/health` every 5 min, email alerts.
   Backup: set GitHub repo variable `LIVE_URL` so `.github/workflows/keepalive.yml` also pings.
5. Verify the deployed environment, not just localhost:
   `python scripts/doctor.py --url https://<service>.onrender.com` → must say ALL GREEN
   Review warnings even if the script prints ALL GREEN. Verify both keys are present in live `/version` and confirm the deployed commit equals `origin/main`.
6. Post the URL in the team chat. Member 3 runs `python scripts/smoke_live.py <url>` against it.

## After every merge to main (19:30, 20:15, 21:00, 21:25)
Wait for Render "Live" → `doctor.py --url` → `smoke_live.py <url>`. Red = tell Member 1 immediately.

## FREEZE (owner of the clock: Member 3)
- 21:25 final merge → wait for Live → doctor + smoke green → note commit hash (`/version` shows it).
- Turn **OFF Auto-Deploy** in Render settings. Submit by 21:55. No pushes/deploys after 22:00 (score → 0).
- Keep the monitor on until 14 Dec 22:00. Check Render logs + `/version` counters during 10–12 Dec.

## What can go wrong
| Symptom | Fix |
|---|---|
| Build fails on Python | `PYTHON_VERSION` in render.yaml must match `.python-version` (3.13) |
| 502 / no response | start command must bind `--host 0.0.0.0 --port $PORT`; check Render logs |
| `/version` counters show provider errors | key/model wrong or quota (429). Fix env var; Render restarts automatically |
| Slow first request | instance was asleep → monitor not running |
| Someone pushed after the freeze | auto-deploy is already OFF → do nothing |
