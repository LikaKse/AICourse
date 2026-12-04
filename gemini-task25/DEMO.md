# Демонстрация Дня 25

Offline, без Gemini, без скачивания моделей, без изменений Day21–24 и Day15.

## 1. Проверить исходное состояние

```bash
cd ~/work/AICourse
git status --short
shasum -a 256 gemini-task21/data/indexes.db
```

## 2. Тесты

```bash
cd gemini-task25
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  -m unittest discover -s tests -t . -v
```

## 3. Два сценария

```bash
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  scenario_runner.py \
  --scenario scenarios/scenario_mcp.json \
  --scenario scenarios/scenario_sqlite.json \
  --run-id final-20261205
```

Показать:

- 15 user + 15 assistant = 30 сообщений истории;
- 5 control на сценарий;
- original hit count vs rewrite hit count;
- goal_retained_at_15;
- source_coverage и answered_source_coverage;
- abstentions/errors.

## 4. Интерактивный чат

```bash
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  cli.py --debug
```

Пример:

```text
Вы: Начнём с filesystem MCP 2.4.0.
Вы: А какие ещё ограничения есть у него?
```

Проверить:

- `Rewrite: original -> standalone query`;
- `Sources:` присутствует всегда;
- при недостатке evidence — `sources=[]` и отказ;
- task memory: goal/constraints/status.

## 5. Артефакты

```bash
ls results
python3 -m json.tool results/scenario_mcp_final-20261205.json
python3 -m json.tool results/scenario_sqlite_final-20261205.json
python3 -m json.tool results/scenario_summary_final-20261205.json
```

## 6. Проверка неизменности

```bash
cd ~/work/AICourse
git diff --exit-code -- gemini-task21 gemini-task22 gemini-task23 gemini-task24 gemini-task15
git status --short
shasum -a 256 gemini-task21/data/indexes.db
```

SHA-256 БД должен остаться прежним. В `git status` — только
`?? gemini-task25/`.
