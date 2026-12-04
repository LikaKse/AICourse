#!/bin/sh
set -eu
cd "$(dirname "$0")"
RUN_ID="${1:-demo-$(date +%Y%m%dT%H%M%S)}"
export HF_HOME="$PWD/../gemini-task21/.cache/huggingface"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export PYTHONDONTWRITEBYTECODE=1

echo "== tests =="
../gemini-task21/.venv/bin/python -B -m unittest discover -s tests -t . -v

echo "== scenarios: $RUN_ID =="
../gemini-task21/.venv/bin/python -B scenario_runner.py \
  --scenario scenarios/scenario_mcp.json \
  --scenario scenarios/scenario_sqlite.json \
  --run-id "$RUN_ID"

echo "== immutability =="
cd ..
git diff --exit-code -- gemini-task21 gemini-task22 gemini-task23 gemini-task24 gemini-task15
shasum -a 256 gemini-task21/data/indexes.db
git status --short
