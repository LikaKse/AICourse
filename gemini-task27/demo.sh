#!/bin/sh
# Offline demo: runs the unit suite and shows CLI help.  No model is started.
set -eu
cd "$(dirname "$0")"

PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
PYTHONDONTWRITEBYTECODE=1 python3 -B main.py --help >/dev/null
printf '%s\n' "Day 27 offline demo passed; no model was started."
