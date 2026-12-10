#!/bin/sh
# Day29 M2 demo: tests, matrix, preflight and static model verification.
# No model is loaded and no llama binary is started.
set -eu
cd "$(dirname "$0")"

PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --matrix
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --preflight --report

if [ -f models/qwen2.5-0.5b/qwen2.5-0.5b-instruct-q8_0.gguf ] && \
   [ -f models/smollm2-360m/SmolLM2-360M-Instruct-Q4_K_M.gguf ]; then
  PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --verify
else
  printf '%s\n' "models not present; static verification skipped (see README M2)"
fi

printf '%s\n' "Day29 M2 preparation demo passed; no model was started."
