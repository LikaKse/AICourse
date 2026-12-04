# Демонстрация Дня 24

Offline, без Gemini, без скачивания моделей и без пересборки индекса.

## 1. Проверить read-only DB и Git

```bash
cd ~/work/AICourse
git status --short
shasum -a 256 gemini-task21/data/indexes.db
```

## 2. Trap audit

```bash
cd gemini-task24
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  scripts/audit_traps.py \
  --db ../gemini-task21/data/indexes.db \
  --trap-dataset datasets/trap_questions.json \
  --out datasets/trap_audit.json \
  --markdown datasets/trap_audit.md
```

Показать:

- `chunk_count=249`, `document_count=10`;
- `all_valid=true`;
- у каждой ловушки `answer_matches=0`;
- near-miss evidence с `chunk_id/source/section/snippet`.

## 3. Calibration audit

```bash
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  scripts/audit_calibration.py \
  --db ../gemini-task21/data/indexes.db \
  --calibration datasets/calibration_questions.json \
  --out datasets/calibration_audit.json
```

Показать 8 answerable + 8 unanswerable и `all_valid=true`.

## 4. Threshold calibration

```bash
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  scripts/calibrate_threshold.py \
  --db ../gemini-task21/data/indexes.db \
  --calibration datasets/calibration_questions.json
```

Показать selected threshold, TP/TN/FP/FN, TPR/TNR/BA и предупреждение:
16 примеров — экспериментальная калибровка, не статистическая гарантия.

## 5. Offline E2E

```bash
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  main.py --run-id offline-20261204
```

Показать:

- 10 control + 5 trap;
- `source_coverage`, `quote_coverage`, `exact_quote_match_rate`;
- `abstention_count`, `hallucination_count`, `hallucination_rate`;
- `semantic_status=pending` и `fully_supported_answer_rate=null`, если ручное ревью
  не заполнено.

## 6. Артефакты

```bash
ls results/run_offline-20261204
python3 -m json.tool results/run_offline-20261204/metrics_control.json
python3 -m json.tool results/run_offline-20261204/metrics_traps.json
sed -n '1,220p' results/run_offline-20261204/report.md
```

## 7. Тесты

```bash
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  -m unittest discover -s tests -t . -v
```

## 8. Проверить неизменность

```bash
cd ~/work/AICourse
git diff --exit-code -- gemini-task21 gemini-task22 gemini-task23
git status --short
shasum -a 256 gemini-task21/data/indexes.db
```

SHA-256 не должен измениться. В `git status` должны быть только новые файлы
`gemini-task24/`.
