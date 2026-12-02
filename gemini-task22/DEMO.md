# Сценарий Дня 22

Offline-демонстрация RAG без Gemini. Используется `FakeLLM`, read-only индексы
Дня 21 и уже установленное окружение Дня 21.

## 1. Проверить исходное состояние

```bash
cd ~/work/AICourse/gemini-task22
shasum -a 256 ../gemini-task21/data/indexes.db
git -C ~/work/AICourse status --short
```

Ожидается: Day21 DB hash, рабочее дерево содержит только `gemini-task22/`.

## 2. Offline-тесты

```bash
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  -m unittest discover -s tests -t . -v
```

Ожидается: `27 tests`, `OK`.

## 3. Offline RAG

```bash
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
  ../gemini-task21/.venv/bin/python -B main.py \
  --mode both --family structural --run-id demo-offline
```

Показать:

- `planned_requests=20`, `used_requests=20`;
- no-rag correct `0/10`;
- rag correct `8/10`;
- retrieval hit rate `1.0`, hit@1 `0.8`, hit@5 `1.0`, MRR `0.85`;
- Q09 — `generation_miss`;
- Q10 — `manual_review`;
- `results/run_demo-offline/report.md`.

## 4. Посмотреть результаты

```bash
cat results/run_demo-offline/summary.json
sed -n '1,120p' results/run_demo-offline/report.md
```

В `answers.jsonl` сохраняются prompt и ответ, но expected answer и evaluation
criteria в prompt отсутствуют. В `config.json` — active index IDs, fingerprints,
SHA-256 Day21 DB, модель и параметры.

## 5. Проверить read-only

```bash
shasum -a 256 ../gemini-task21/data/indexes.db
git -C ~/work/AICourse status --short
```

SHA-256 Day21 DB не должен измениться. Индексы не пересобирались.

## 6. Pre-flight для live (не запускать без разрешения)

```bash
GEMINI_API_KEY=... ../gemini-task21/.venv/bin/python main.py \
  --mode both --family structural --estimate-only
```

Показать `planned_requests`, `approx_input_tokens`, `max_output_tokens`,
`estimated_cost_usd_max`, active indices. Реальный live-запуск:

```bash
... --live --allow-live --max-live-requests 40
```

`--live` без `--allow-live` и без отдельного подтверждения запрещён.
