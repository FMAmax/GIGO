# Codex prompt — Deployment (owned by Member 2; paste everything below the line into Codex)

Repository: `https://github.com/FMAmax/GIGO` (already filled in below). Run it in a clone of the repo,
on branch `deploy`. Don't put the Gemini key in the prompt. You'll type it into the Render dashboard yourself.

---

You are the deployment engineer for our hackathon team. Work only on branch `deploy` of the repository
https://github.com/FMAmax/GIGO (team GIGO). Teammates are writing the application code in parallel, so **do not create, edit, move or
delete anything under `app/` or `tests/`, and do not edit `requirements.txt`**. If you need something
from those, write it down under "Requests for Member 1" (Member 1 owns app code and requirements.txt; you report to Member 2, who owns deployment) in your final report.

## Context
- The app is a Python 3.12 FastAPI service. The entry point is `app/main.py` and the ASGI app object is
  `app` (`app.main:app`). It exposes `GET /health` → `{"status":"ok"}` (HTTP 200) and `POST /decide`.
- All state lives **in memory in one process**. It must run with exactly ONE worker:
  `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`. Never use gunicorn with several workers.
- It calls the Gemini API. It reads the env vars `GEMINI_API_KEY` (secret), `GEMINI_MODEL`, and optionally
  `GEMINI_MODEL_FALLBACK`. Tests set `NW_COMPILER=fixture`; production must NOT set it.
- Hosting: the **Render free web service**, deployed from GitHub branch `main`, over public HTTPS.
- Grading rules you must design for:
  - The grader waits up to 90 s for `/health` before the first night.
  - Every `/decide` call must be answered within **8 s**.
  - The service must stay up **without changes** from 22:00 BST on 10 Dec 2026 until 22:00 BST on 14 Dec 2026.
  - Any redeploy or commit after 22:00 on 10 Dec sets our score to zero.
  - A Render free instance sleeps after ~15 min without traffic, and a cold start can exceed 8 s. So it must
    be kept awake by an external pinger.

## Deliverables (files you own)
1. `render.yaml` (Render Blueprint):
   - one web service, `runtime: python`, `plan: free`, branch `main`, `region: singapore`
     (closest to Bangladesh)
   - `buildCommand: pip install -r requirements.txt`
   - `startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`
   - `healthCheckPath: /health`
   - `autoDeploy: true` (we switch it off manually at the freeze)
   - envVars: `PYTHON_VERSION=3.12.7`, `GEMINI_MODEL` with a placeholder value, `GEMINI_API_KEY` with
     `sync: false`, and `GEMINI_MODEL_FALLBACK` with `sync: false`
2. `.python-version` containing `3.12.7`.
3. `scripts/smoke_live.py`, a standalone script using only the stdlib or `httpx`:
   `python scripts/smoke_live.py https://<service>.onrender.com [path/to/night.json]`.
   It must:
   - call `GET /health` with retries for up to 90 s and print the latency
   - replay a night file in the Night 0 format: `{"waves":[{"kind":"ooo","order":[...]}], "deliveries":[{"event","wave","block"?,"status","body"}]}`
     - default path: `tests/nights/night0.json`; fall back to `problem_set/Night_Watch_Night_0.json`
     - first rewrite every `session_id` to `<id>-smoke-<random6>`
     - send `seq` deliveries one by one; send an `ooo` block concurrently, ordered by `waves[block].order`, 50 ms apart
   - compare the HTTP status and the fields `decision, reason_codes, matched_rules, actions, balance_after, facts` (ignore `explanation`)
   - print PASS/FAIL per delivery with latency, exit non-zero on any failure or on any response slower than 8 s
4. `scripts/keepalive.sh` (bash, curl in a loop every 240 s): a fallback a teammate can run on a laptop.
5. `.github/workflows/keepalive.yml`: a scheduled GitHub Action (`cron: "*/5 * * * *"`) that runs
   `curl -fsS --max-time 30 "$URL/health"`.
   - Read the URL from the repo variable `LIVE_URL`.
   - Mark it clearly as a backup only: GitHub cron can be delayed, so the primary pinger is UptimeRobot.
   - **Note:** this file is committed before the freeze and never changed afterwards.
6. `docs/DEPLOY.md`, an exact click-by-click runbook for a human:
   1. Create a Render account and connect GitHub.
   2. New → Blueprint (or Web Service) from this repo, picking up `render.yaml`.
   3. Set `GEMINI_API_KEY` and `GEMINI_MODEL` in the dashboard.
   4. Wait for the first deploy, then verify `https://<service>.onrender.com/health`.
   5. Create a free UptimeRobot (or cron-job.org) HTTP monitor on `/health` every 5 minutes, with email alerts.
   6. Set the GitHub repo variable `LIVE_URL`.
   7. Run `smoke_live.py`.
   8. Know how to read Render logs.
   9. Follow the **FREEZE CHECKLIST**:
      - final merge to `main` by 21:25
      - wait for the deploy to go live
      - run the smoke test
      - record the deployed commit hash (`git rev-parse HEAD` and the Render deploy page)
      - turn OFF Auto-Deploy in Render settings
      - submit the form before 21:55
      - make no pushes to any branch after 22:00
      - leave the monitor on until 14 Dec 22:00
   10. Include a "What can go wrong" table:
       - cold start → check the monitor
       - build fails because of the Python version
       - port binding must use `$PORT`
       - 502 errors during a deploy
       - Gemini quota or 429 errors → check the logs, set `GEMINI_MODEL_FALLBACK`, enable billing
       - accidental push after the freeze → do NOT redeploy; auto-deploy is already off
7. Append a `## Deployment` section to `README.md`, or create `README.md` with only that section if it
   doesn't exist. It covers:
   - the live URL placeholder
   - the start command and why it uses one worker
   - the env vars
   - the keep-alive setup
   - a link to `docs/DEPLOY.md`
   Don't touch any other README section.

## Verification before you report
- Validate `render.yaml` against Render's Blueprint spec (field names exactly as Render documents them).
- If `app/main.py` exists on `main`, run locally: `pip install -r requirements.txt`, start uvicorn with the
  exact production start command and `PORT=8000`, then run `python scripts/smoke_live.py http://127.0.0.1:8000`.
  At least `/health` must pass. If `app/main.py` doesn't exist yet, test `smoke_live.py` against a throwaway
  FastAPI health app in a temp directory **outside the repo**, and don't commit it.
- Run `bash -n scripts/keepalive.sh` and check the workflow YAML parses.
- Commit in small commits on `deploy`, push, and open a PR `deploy → main` titled "Deployment config".
  Do not merge it yourself.

## Final report (print at the end)
- files created
- the exact Render dashboard steps the human must do next
- the env vars to set
- the verification results with output
- "Requests for Member 1": anything needed from app code or `requirements.txt`, for example `uvicorn[standard]`,
  `httpx`, `google-genai` being listed
