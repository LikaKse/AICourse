#!/usr/bin/env bash
# Воспроизводимая демонстрация Дня 21.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"
export HF_HOME="$PWD/.cache/huggingface"

echo "=== Python и зависимости ==="
.venv/bin/python --version
.venv/bin/pip list --format=freeze | grep -E '^(torch|numpy|transformers|sentence-transformers|pypdf)==' || true

echo
echo "=== Аудит корпуса ==="
.venv/bin/python main.py --audit-corpus

echo
echo "=== Состав корпуса ==="
.venv/bin/python main.py --corpus-info

echo
echo "=== Smoke-test E5 ==="
.venv/bin/python scripts/smoke_env.py --embed-sample

echo
echo "=== Индексация two families ==="
.venv/bin/python main.py --index all --rebuild

echo
echo "=== Verify ==="
.venv/bin/python main.py --verify

echo
echo "=== Compare ==="
.venv/bin/python main.py --compare

echo
echo "=== Search ==="
.venv/bin/python main.py --search "Как устроена долговременная память?" --family both --top-k 3

echo
echo "=== Offline tests ==="
.venv/bin/python -m unittest discover -s tests -t . -v
