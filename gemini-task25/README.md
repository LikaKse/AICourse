# День 25. Mini-chat with RAG + memory

Offline CLI-чат: история диалога, task memory, QueryRewriter, RAG через
read-only Day21 SQLite, источники и цитаты Day24, два сценария по 15
пользовательских сообщений.

## Ключевые ограничения

- Day21–Day24 и Day15 не изменяются.
- Parent-процесс **не импортирует** Day24 и Day15.
- Day24 используется через subprocess `RagWorker`.
- Day15 используется через subprocess `MemoryWorker`.
- SQLite открывается только `mode=ro` + `PRAGMA query_only=ON`.
- Нет Gemini API, платных API, скачивания моделей и новых зависимостей.
- Все ошибки retrieval/validation/IPC/worker обрабатываются fail-closed.

## Архитектура

```text
cli.py / scenario_runner.py
        │
        ▼
ChatSession
  ├── DialogueHistory
  ├── TaskMemory (parent)
  │     └── MemoryWorker (subprocess, Day15)
  ├── RuleBasedQueryRewriter
  ├── RagWorkerClient (subprocess, Day24)
  └── ExtractiveChatLLM (offline)
```

Порядок одного сообщения:

1. Обновить task memory по явным сообщениям пользователя.
2. Переписать контекстный вопрос в standalone query.
3. `RagWorker.retrieve` → `retrieval_id` + evidence + gate.
4. При gate fail — abstention без LLM, `sources=[]`.
5. Построить prompt из task memory, истории и RAG context.
6. Получить JSON от offline ChatLLM.
7. `RagWorker.validate_answer` по `retrieval_id`.
8. Вывести ответ и обязательную секцию `Sources`.

## IPC-контракты

### RagWorker

```text
health
  → active_index, db_sha256, threshold

retrieve {question, family, raw_k, top_k}
  → retrieval_id, index_id, db_sha256, evidence[], gate

validate_answer {retrieval_id, question_id, answer, quotes[]}
  → sources[], quotes[], rejected_quotes[], claims[], validation

discard_retrieval {retrieval_id}
  → discarded

check_chunks {chunk_ids[]}
  → found[], missing[]
```

`retrieval_id`:

- создаётся внутри worker;
- одноразовый;
- TTL 900 секунд;
- до 128 активных retrieval;
- evidence хранится только внутри worker;
- Parent не может передать `evidence` в `validate_answer`;
- повторное использование/истечение/смена active index → fail-closed.

### MemoryWorker

```text
open {state_dir, task_id}
snapshot
set_goal {goal, recorded_at, source_message}
add_constraint {key, value, ...}
add_clarification {key, value, ...}
set_status {status, ...}
complete {recorded_at}
```

Физическое хранение — Day15 `MemoryService` / `MemoryStore` в
`gemini-task25/state/`. Day15 `state/` не используется.

## Task memory

Логическая схема:

```text
goal          → goal
constraints   → constraint.1, constraint.2, ...
clarifications→ clarification.1, ... {question, answer}
status        → planning | in_progress | blocked | done
```

История диалога и task memory не являются доказательствами: источники
берутся только из RAG evidence текущего `retrieval_id`.

## QueryRewriter

Классы:

- `standalone` — самостоятельный вопрос; `search_query = original`;
- `contextual` — есть тема в истории/task memory; query = topic + intent;
- `unresolved` — темы нет; `search_query = original`, без выдуманных терминов.

Технический термин сам по себе не делает вопрос standalone: например,
«А SQLite в проде так же?» — contextual.

## Сценарии

- `scenarios/scenario_mcp.json` — 15 user-сообщений, 5 control.
- `scenarios/scenario_sqlite.json` — 15 user-сообщений, 5 control.
- Полная история: 15 user + 15 assistant = 30 сообщений.
- Ожидаемые chunk IDs, source/title/section и content anchors проверяются
  перед прогоном.
- Сценарии не изменяются после измерения.

## Запуск

```bash
cd ~/work/AICourse/gemini-task25

# Тесты
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  -m unittest discover -s tests -t . -v

# Оба сценария
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  scenario_runner.py \
  --scenario scenarios/scenario_mcp.json \
  --scenario scenarios/scenario_sqlite.json \
  --run-id final-20261205

# Интерактивный чат
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  cli.py --debug
```

## Метрики

Для каждого сценария сохраняются:

- original/rewrite hit count из 5;
- delta, hit@1, hit@5, MRR;
- goal_retained_at_15;
- source_coverage;
- answered_source_coverage;
- abstentions, errors;
- unsupported_quote_count.

Результаты: `results/scenario_<id>_<run>.json` и
`results/scenario_summary_<run>.json`.

## Ограничения

- `ExtractiveChatLLM` — детерминированный offline mock, не оценка качества
  Gemini.
- 5 control на сценарий — малая выборка; метрики воспроизводимые, но не
  статистическая гарантия.
- Retrieval использует Day24 vector/gate; hybrid/BM25 не подключены.
- Часть неконтрольных реплик может abstain из-за gate; это отражается в
  `source_coverage`.
- Threshold Day24 не подбирается по сценариям.
