# Deployment prompt for Member 2's agent (Codex / Claude Code)

Most deploy files are already in the repo (`render.yaml`, `.python-version`, pinned `requirements.txt`,
`scripts/doctor.py`, `scripts/smoke_live.py`, keep-alive workflow, `docs/DEPLOY.md`). The deploy itself
happens on **Member 2's own Render account**, so Member 2 does the dashboard clicks; the agent checks.
Paste below the line into your agent, from a clone of the repo on branch `deploy`.

---

I am Member 2 of team GIGO; I own deployment of https://github.com/FMAmax/GIGO on my Render account.
Read `AGENTS.md`, `team/member_2.md` and `docs/DEPLOY.md`. Then:
1. Run `./setup.ps1` (Windows) or `./setup.sh` and then `python scripts/doctor.py`. Fix anything red in MY
   environment only; do not edit `app/` or `tests/` or `requirements.in/txt` — list needed changes for Member 1.
2. Walk me through `docs/DEPLOY.md` steps 1–4 one at a time (I click in Render/UptimeRobot), waiting for me.
3. When I give you the URL: run `python scripts/doctor.py --url <url>` and `python scripts/smoke_live.py <url>`,
   show me the output, and explain every red line. (Until the engine is merged, smoke failures on money
   events are expected; /health, commit and env checks must be green.)
4. Commit nothing unless I ask; if a deploy file needs a fix, make it on branch `deploy` and open a PR to main.
