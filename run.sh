#!/usr/bin/env bash
# One command from a fresh clone: environment, tests, the eval, the triage page, the dashboard. No API key needed:
# LLM replies are read from results/llm_cache.json. Set LIVE=1 to call the API for missing replies.
# Needs uv (https://docs.astral.sh/uv/); it fetches Python 3.12 if you do not have it.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONWARNINGS=ignore::DeprecationWarning
[ -d .venv ] || uv venv -q -p 3.12 .venv
uv pip install -q -p .venv/bin/python -r requirements.txt
.venv/bin/python -m pytest -q tests
.venv/bin/python eval.py tune holdout                                  # LLM: DeepSeek V4 Flash
PROVIDER=anthropic MODEL=claude-sonnet-5-5 .venv/bin/python eval.py tune holdout  # LLM: Claude Sonnet 5.5
.venv/bin/python report.py
.venv/bin/python dashboard.py --demo holdout-03                         # docs/dashboard.html
