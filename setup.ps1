# One-command setup (Windows). Needs uv: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
$ErrorActionPreference = "Stop"
uv venv --python (Get-Content .python-version) .venv
uv pip sync --python .venv\Scripts\python.exe requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env - fill in GEMINI_API_KEY / GEMINI_MODEL" }
.venv\Scripts\python.exe scripts\doctor.py
