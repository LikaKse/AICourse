#!/bin/sh
# Day28 M1 offline demo: tests, read-only preflight and a context plan.
# No model, embedding model, external tokenizer or network call is started.
set -eu
cd "$(dirname "$0")"

PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
PYTHONDONTWRITEBYTECODE=1 python3 -B main.py --preflight >/dev/null
PYTHONDONTWRITEBYTECODE=1 python3 -B main.py --dry-run \
  --question-id q01_mcp_servers --top-k 1 >/dev/null

printf '%s\n' "Day 28 M1 offline demo passed; no model was started."
