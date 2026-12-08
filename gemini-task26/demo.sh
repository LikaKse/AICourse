#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
echo "== offline tests =="
python3 -B -m unittest discover -s tests -t . -v
echo "== offline schema/safety demo =="
python3 -B scripts/offline_demo.py
echo "== git diff check =="
git -C .. diff --check
git -C .. status --short
