#!/usr/bin/env bash
# One-command setup (macOS/Linux). Needs uv: curl -LsSf https://astral.sh/uv/install.sh | sh
set -euo pipefail
uv venv --python "$(cat .python-version)" .venv
uv pip sync --python .venv/bin/python requirements.txt
[ -f .env ] || { cp .env.example .env; echo "Created .env - fill in GEMINI_API_KEY / GEMINI_MODEL"; }
.venv/bin/python scripts/doctor.py
