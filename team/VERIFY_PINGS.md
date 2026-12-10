# How you get pinged to verify — guide for Member 3 (@ZenoxXYZ)

You are the team's **verifier and timekeeper**. You don't need to watch chat or guess when something is ready:
GitHub tells you. This page explains what pings you, what you get, and exactly how to answer.

## 1. Turn notifications on (2 minutes, do it now)
- On https://github.com/FMAmax/GIGO click **Watch → Participating and @mentions** (or **All Activity**).
- Make sure GitHub notifications reach you fast: https://github.com/settings/notifications → **Web and Mobile**
  on, and **Email** on for "Participating". The **GitHub mobile app** gives push notifications.
- Optional, in a terminal: list your queue any time with
  `gh issue list -R FMAmax/GIGO --assignee @me --label needs-verify`

## 2. What pings you
```
someone merges to main
        │
        ▼
  CI (pytest) runs on GitHub ──── red ──► "🔴 CI red on main" issue → Member 1 (not you)
        │ green
        ▼
  verify-ping workflow
        │  if LIVE_URL is set: waits (≤ 12 min) until Render serves THIS commit,
        │  then runs the live doctor + Night 0 replay against the live URL
        ▼
  "🔎 Verify main @ <commit> — <message>" issue
  assigned to you · labels needs-verify + m3 · @mentions you  ──►  you get notified
```
- One issue per merge to `main` that changes code. Commits that only change `.md` files don't ping you.
- Before Member 2 sets the `LIVE_URL` repo variable, the issue says "LIVE_URL not set" and no live check ran.

## 3. What's inside each verify issue
| Section | What it tells you |
|---|---|
| **Commit** + "Commits included" | What landed, and who changed it |
| **Files changed** | Which area to focus on: `app/sequencer.py`, `app/pipeline.py`, `app/features.py` → Member 1; `app/rules/*`, `app/validate.py`, `app/explain.py`, `render.yaml` → Member 2 |
| **Live: serving `<commit>` ✅ / ⚠️** | Whether the deployed service actually runs this commit. ⚠️ = deploy slow or failed → @mention Member 2 |
| **Live smoke (Night 0)** | Bot's PASS/FAIL per delivery against the live URL |
| **Live doctor** | Live `/health`, deployed commit, env vars present, degradation counters |
| **/version** | Which modules are real vs `"stub"`, and any `gemini_*` / `compile` errors |
| **Your checklist** | What you still have to do by hand (below) |

The bot's smoke only covers Night 0. **Your scenario nights are the real verification.**

## 4. How to answer a verify issue (every time)
1. `git pull` on `main` (or just test the live URL — that's what counts).
2. Run your suite against the **live URL**:
   ```powershell
   python tests/replay.py --base-url $env:LIVE_URL --fresh tests/nights/*.json
   python tests/rush.py --base-url $env:LIVE_URL
   ```
   (until your harness exists: `python scripts/smoke_live.py <live-url>` and `python scripts/doctor.py --url <live-url>`)
3. Look at `/version`: after merge #2 every `module_*` must be `ok` (not `stub`), and there must be no
   `gemini_*` / `compile` errors. **A 200 produced by a fallback or stub is still a failure.**
4. Close it out:
   - **All green** → add label `verified`, comment one line (`nights: 15/15, rush ok, Night 0 ok`), close.
   - **Something wrong** → add label `failed-verify`, keep it **open**, comment with the failing night file,
     the seq, expected vs got, and **@mention the owner** (`@FMAmax` or `@abidhasan9538`, by the files table
     above). The owner fixes it and merges, which sends you a new verify issue. Close the old one when the new
     one is green.
5. Several verify issues piled up? Verify only the **newest** one (it includes everything before it), then close
   the older ones with "superseded by #N".

## 5. Asking someone else for something
Don't wait in chat. Open an issue, assign it to them, label `m1`/`m2` (+ `blocker` if you're stuck), and set
the milestone it's needed by. Example: "deploy is 10 min behind main" → issue to @abidhasan9538, `blocker`.

## 6. You are the timekeeper
Post these in team chat at the times below. The coordinator updates the pinned board, issue #4.
| Time | Call |
|---|---|
| 19:30 | merge #1 |
| 20:15 | merge #2 (Member 2's modules must be in) |
| 21:00 | merge #3 (fixes from your failed-verify issues) |
| **21:25** | **FREEZE**: nothing merges unless you say so. Verify the final commit on live |
| 21:30–21:50 | record the video (you drive the screen) |
| **21:55** | submit: base URL, repo link, the commit hash from your last `verified` issue, video |

The last `verified` issue before 21:55 is our proof that the submitted commit works on the live URL.
