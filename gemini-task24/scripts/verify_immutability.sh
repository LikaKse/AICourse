#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
echo "HEAD $(git rev-parse --short HEAD)"
echo "DB SHA-256:"
shasum -a 256 gemini-task21/data/indexes.db
echo "Day21-Day23 diff:"
git diff --exit-code -- gemini-task21 gemini-task22 gemini-task23
echo "Git status:"
git status --short
