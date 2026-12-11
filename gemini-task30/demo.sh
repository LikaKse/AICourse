#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
PY=".venv/bin/python"

if [[ ! -x "$PY" ]]; then
  python3 -m venv .venv
fi

mkdir -p runtime

echo "[demo] unit tests"
"$PY" -m unittest discover -s tests -t .

echo "[demo] real local model, OFFLINE, 20 queries"
"$PY" client.py --demo --offline --csv routing_results.csv

echo "[demo] mock routing demo (ONLINE fallback, not real cloud)"
"$PY" client.py --demo --mock --csv routing_results_mock.csv

echo "[demo] done"
