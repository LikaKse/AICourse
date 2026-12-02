# День 22. Первый RAG-запрос

Offline-пайплайн:

```text
вопрос
  ├── no-rag: system + вопрос → LLM
  └── rag:    вопрос → read-only retrieval Day21 → context → LLM
```

Эксперимент: 10 вопросов, два режима, один LLM-интерфейс и одинаковые
параметры генерации. В этом отчёте используется **FakeLLM**; реальные запросы
к Gemini не выполнялись.

## Архитектура

```text
main.py
  ├── experiment.py
  │     ├── no-rag
  │     └── rag → retrieval.py → task21_adapter.py
  ├── prompts.py
  ├── rag_pipeline.py
  ├── llm_client.py
  ├── evaluation.py
  └── dataset.json
```

### Read-only доступ к Day21

`task21_adapter.py`:

- не импортирует `gemini-task21/main.py`, `storage.py`, `pipeline.py`;
- импортирует только `E5Embedder` из `embeddings.py`;
- открывает SQLite как `file:...?mode=ro`;
- выполняет `PRAGMA query_only=ON`;
- не вызывает `IndexStore.initialize()` и не выполняет DDL/DML.

Используются active-индексы:

| Family | Active index_id | Chunks |
|---|---|---:|
| fixed | `fixed-20261201T145151+0000-ce93549983-e3acc5` | 142 |
| structural | `structural-20261201T145249+0000-4bfb4d25c4-dcc230` | 249 |

Для основного эксперимента выбран **structural**: он сохраняет разделы и
`context_header`. Fixed — отдельная ablation-серия; `both` не смешивает
top-k разных стратегий.

### Retrieval

`retrieval.py`:

- читает полный `chunk.text`, а не `search.py` с обрезкой до 500 символов;
- использует embeddings из active index;
- query embedding — `E5Embedder.embed_query()` с `query: `;
- cosine через dot product;
- дедупликация по `(source, char_start, char_end)`;
- `top_k=5` после raw top-10.

Retrieval hit требует:

1. точный `expected_source`;
2. evidence anchors/факты в retrieved context;
3. evidence может быть распределён по нескольким chunks;
4. простого source-hit или совпадения одного общего слова недостаточно.

`document_hit` сохраняется только как диагностика и не считается успехом.

### Prompt hygiene

В prompt попадают только:

- system instruction;
- вопрос;
- для RAG — retrieved chunks с `source`, `section`, `chunk_id`, `lines`.

`expected_answer`, `required_facts`, `evidence_anchors` и evaluation criteria
не передаются модели. Это проверяется тестом.

## Dataset

`dataset.json` содержит 10 вопросов, все с `retrieval_scope="index"`:

| ID | Категория | Источник |
|---|---|---|
| q01_mcp_servers | architecture | `gemini-task20/README.md` |
| q02_tool_routing | MCP | `gemini-task20/README.md` |
| q03_task_errors | MCP/errors | `gemini-task17/README.md` |
| q04_fetched_at | storage | `gemini-task18/storage.py` |
| q05_memory_layers | memory | `gemini-task12/README.md` |
| q06_profile_b | personalization | `gemini-task12/results/personalization/report.md` |
| q07_intent | Python code | `gemini-task20/flow_agent.py` |
| q08_content_text | Python/MCP code | `gemini-task17/mcp_client.py` |
| q09_demo_observations | storage/demo | `gemini-task18/DEMO.md` |
| q10_model_payload | Python/MCP code | `gemini-task17/mcp_client.py` |

Q10 — `MCPCallResult.to_model_payload()`; meta-вопрос про индексацию убран,
потому что active index не содержит документа об индексации/chunking.

## Offline-результаты

Запуск:

```bash
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
  ../gemini-task21/.venv/bin/python -B main.py \
  --mode both --family structural --run-id offline-20261202b
```

Результат:

```text
questions: 10
planned requests: 20
used requests: 20
no-rag correct: 0/10
rag correct: 8/10
manual_review: 1
generation_miss: 11 (10 no-rag + 1 rag)
retrieval_miss: 0
llm_error: 0
retrieval hit rate: 1.0
document hit rate: 1.0
hit@1: 0.8
hit@3: 0.8
hit@5: 1.0
MRR: 0.85
```

Retrieval ranks: 1, 1, 4, 4, 1, 1, 1, 1, 1, 1.
Q03 и Q04 требуют evidence из нескольких chunks, поэтому rank_complete = 4.

RAG:
- correct: Q01–Q08;
- Q09 — намеренно неверный FakeLLM-ответ → `generation_miss`;
- Q10 — частичный FakeLLM-ответ → `manual_review`.

No-rag: все 10 FakeLLM-ответов — `generation_miss`, потому что FakeLLM не
обладает знаниями проекта.

Артефакты: `results/run_offline-20261202b/`

```text
config.json
dataset.json
retrieval.jsonl
answers.jsonl
evaluation.json
summary.json
report.md
```

`config.json` содержит active index IDs, fingerprints, SHA-256 Day21 DB,
параметры модели, planned/used requests. Повторный запуск с тем же `--run-id`
запрещён; результаты не перезаписываются.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  -m unittest discover -s tests -t . -v
```

Результат: **27 tests, OK**.

Тесты проверяют:

- no-rag не вызывает retriever;
- rag использует retrieval и сохраняет source;
- evidence по source + anchors, включая multi-chunk;
- prompt не содержит expected answer/criteria;
- `retrieval_miss` vs `generation_miss` vs `manual_review` vs `llm_error`;
- числа и forbidden facts;
- no overwrite результатов;
- live guard без API;
- read-only Day21 DB: SHA-256 до/после;
- отсутствие импорта `storage`/`pipeline`/CLI Day21;
- dataset 10 вопросов и существование источников;
- отсутствие секретов.

## Live-режим

Live не запускался. По умолчанию используется `FakeLLM`. Для live:

```bash
export GEMINI_API_KEY=...
../gemini-task21/.venv/bin/python main.py \
  --mode both --family structural --live --allow-live --max-live-requests 40
```

Перед live нужно отдельно показать:

- model/params;
- `planned_requests`: 20 для structural, 30 для `both` family;
- hard limit 40;
- локальную оценку input/output tokens и стоимости;
- получить разрешение пользователя.

`--live` без `--allow-live`, без ключа, или при `planned > max_live_requests`
завершается до запроса.

## Ограничения

- В active index нет документов об индексации/chunking; Q10 заменён на
  `MCPCallResult.to_model_payload`. Для восстановления категории нужен
  supplemental index или пересборка Day21, что не выполнялось.
- Offline FakeLLM — не измерение качества Gemini; это проверка пайплайна,
  метрик и классификации.
- Structural `overlap_ratio` в Day21 может учитывать повторённые
  заголовки/разделители, но здесь retrieval использует полные chunks и
  evidence anchors.
- Используется venv Дня 21, чтобы не дублировать тяжёлые зависимости и не
  скачивать модель. Новый `.venv` не создавался.
- Коммит не создавался.
