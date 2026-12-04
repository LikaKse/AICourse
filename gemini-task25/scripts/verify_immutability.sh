#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
echo "HEAD $(git rev-parse --short HEAD)"
echo "Day21 DB:"
shasum -a 256 gemini-task21/data/indexes.db
echo "Day15/Day21-Day24 diff:"
git diff --exit-code -- gemini-task15 gemini-task21 gemini-task22 gemini-task23 gemini-task24
echo "Git status:"
git status --short
