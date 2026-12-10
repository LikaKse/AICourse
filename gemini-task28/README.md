# Day28 M1 — offline RAG skeleton

Статус: **M1 OFFLINE SKELETON — 89 tests OK; M2 retrieval + token dry run
выполнен 2026-12-10 (run `m2_20261210T093957Z`).**
Модели Qwen, llama-cli, llama-server и облачные API не запускались.

Проект `gemini-task28` — автономный offline-каркас RAG поверх read-only
индекса Day21. M1 проверяет хранение контекста, бюджет токенов, строгий JSON,
цитаты, retry, метрики и сохранение результатов **без** запуска Qwen и
облачных API. M2 добавляет реальный E5-retrieval и настоящий `llama-tokenize`;
guarded-прогон 2026-12-10 завершён, артефакты лежат в `results/`.

## Что реализовано

- Read-only адаптер Day21 SQLite:
  - `mode=ro`, `PRAGMA query_only=ON`;
  - проверка active structural index и build_fingerprint;
  - полный текст чанков из `chunks.text`;
  - SHA-256 базы до/после чтения.
- Read-only загрузка control-датасета Day22 (10 вопросов) и trap-датасета
  Day24 (5 вопросов) с SHA-256.
- ContextManager:
  - целые чанки без обрезания текста;
  - top1/top3/top5;
  - отдельные доли instruction/question/evidence/output reserve;
  - учёт included/dropped;
  - явный `context_overflow`, если top1 не помещается.
- ChatML renderer Qwen2.5 и интерфейс `Tokenizer`.
  В M1 используется только `FakeTokenizer`; `llama-tokenize` не вызывается.
- Строгая JSON-схема и поствалидация:
  - ровно `answer`, `abstained`, `quotes`;
  - source labels `S1..Sn`;
  - дословные цитаты после нормализации пробелов;
  - каждая ссылка в answer должна иметь подтверждённую цитату.
- Retry: не более одной повторной попытки при ошибке схемы или цитирования.
  После второго провала — abstain. Gate rejection не вызывает LLM.
- `FakeBackend` и offline pipeline; активный CloudBackend не реализован.
- Метрики retrieval hit@1/hit@5, correct, citations, traps, retries,
  prompt tokens, lost-correct attribution.
- Сохранение результатов с защитой от перезаписи существующего `run_id`.
- Offline-тесты, включая read-only БД, SHA датасетов, отсутствие evaluation-
  полей в prompt, import isolation и отсутствие секретов.

## M2: retrieval + token dry run (выполнен 2026-12-10)

Добавлены:

- `retrieval_e5.py` — read-only retrieval через локальный E5-кэш Day21,
  `local_files_only=True`, top-20 → dedup → top1/top3/top5;
- `llama_tokenizer.py` — строгий `llama-tokenize -m -f --ids` с проверкой
  SHA-256 модели и tokenizer, кэшем и таймаутом;
- `token_dry_run.py` — реальные ChatML prompts для context 1024/2048,
  output reserve 192, safety margin 128, без обрезки чанков;
- `memory_guard.py` — запуск этапа с контролем swap/free pages/pressure и
  остановкой только process group;
- тесты M2 для dedup, token parser, tokenizer hash checks, summary и guard.

Реальный прогон **2026-12-10** прошёл в два этапа на одном `run_id`:

- E5 retrieval — 17 с, `stop_reason=null`; DB SHA до/после совпадает
  (`2e91857f…d656`), активный index и SHA датасетов совпадают с таблицами выше.
- Token dry run — 35 с, 146 вызовов `llama-tokenize`, 90 планов
  (15 вопросов × c=1024/2048 × top1/top3/top5).

Итоги token dry run (`results/m2_20261210T093957Z/report_m2.md`):

| context/top-k | fit | overflow | truncated | dropped tokens | prompt min/max |
|---|---:|---:|---:|---:|---:|
| 1024/top1 | 15/15 | 0 | 0 | 0 | 287/552 |
| 1024/top3 | 15/15 | 0 | 11 | 3 279 | 396/699 |
| 1024/top5 | 15/15 | 0 | 14 | 8 219 | 495/699 |
| 2048/top1 | 15/15 | 0 | 0 | 0 | 287/552 |
| 2048/top3 | 15/15 | 0 | 0 | 0 | 396/1 088 |
| 2048/top5 | 15/15 | 0 | 0 | 0 | 558/1 508 |

- `context_overflow` — ни одного вопроса; top1 всегда помещается.
- При c=1024 целые чанки не влезают начиная с top3 (11/15 truncated) и top5
  (14/15), при c=2048 — всё помещается.
- Без потери evidence/correct answer: `q03_task_errors` и `q04_fetched_at`
  теряют группы уже на top1 (top-k < нужного) и остаются потерянными на
  top1/top3; при 2048/top5 потерянных нет.
- Retrieval по control-набору (top-20, не зависит от context/top-k):
  hit@1 = 8/10, hit@5 = 10/10; hit@1 не проходят те же `q03_task_errors` и
  `q04_fetched_at`.

Memory guard не ослаблялся. Первые два запуска 2026-12-10 были остановлены
(`Pages free` ниже 8192 страниц) из-за того, что macOS держит память в кэше, а
`llama-tokenize` мапит 491 MB GGUF при каждом вызове. Прогон прошёл после
освобождения памяти (закрыт Chrome): перед стартом `Pages free` 991 173, в
процессе не опускался ниже ~862 000, swap 77.5 MB, pressure level 1.

Команды guarded-запуска:

```bash
DAY21_VENV=../gemini-task21/.venv/bin/python
RUN=m2_YYYYMMDDTHHMMSSZ

# 1. E5 retrieval (read-only, без Qwen)
$DAY21_VENV -B memory_guard.py --timeout 900 -- \
  $DAY21_VENV -B retrieval_e5.py --run-id "$RUN"

# 2. Token dry run (llama-tokenize, без llama-cli)
python3 -B memory_guard.py --timeout 1800 -- \
  python3 -B token_dry_run.py --run-id "$RUN"
```

Результаты пишутся только в `gemini-task28/results/<run_id>/`.

## Что намеренно не реализовано в M1

- E5Embedder, SentenceTransformer, torch/transformers в M1 (используются только
  в отдельном guarded M2-прогоне).
- `llama-tokenize` в M1 (используется только в отдельном M2 token dry run).
- `llama-cli`, `llama-server`, Qwen generation — в M1 и M2 не запускались.
- Gemini/DeepSeek/OpenAI и любые сетевые вызовы.
- Активный CloudBackend.
- Реальный E5-retrieval в M1; для demo/test есть только детерминированный
  `LexicalRetriever`, который не является оценкой качества retrieval.
- Claim audit и финальная матрица экспериментов — следующие этапы.

## Дано Day21 (read-only)

| Параметр | Значение |
|---|---|
| БД | `../gemini-task21/data/indexes.db` |
| SHA-256 БД | `2e91857f8e24f8404f35f350b5fc10ec99e1d5b57155d7864129d37e9a60d656` |
| Active structural index_id | `structural-20261201T145249+0000-4bfb4d25c4-dcc230` |
| Build fingerprint | `4bfb4d25c4004564b9eaff5d939d124a0616de55e024a06fc01e1e0e0ea171e2` |
| Чанков / документов | 249 / 10 |
| Модель эмбеддингов | `intfloat/multilingual-e5-small`, revision `614241f6…`, dim 384 |

Полный текст чанка берётся из `chunks.text` / `v_chunks.text`.
`gemini-task21/search.py` не используется: он обрезает текст до 500 символов.
Day21 `storage.py`, `pipeline.py` и CLI не импортируются.

## Дано Day22/Day24

| Источник | Путь | SHA-256 |
|---|---|---|
| Control 10 | `../gemini-task22/dataset.json` | `6ed2da16f19f77809d38b85fbfd02576fd5644bd136df9be2bb6b7bd6d16b6e6` |
| Traps 5 | `../gemini-task24/datasets/trap_questions.json` | `11f3dde8168da736d06036a73c1605dab6301117fa89f89decd33f1d6884db3d` |

Файлы только читаются; вопросы не добавляются и не изменяются.

## Структура

```text
gemini-task28/
├── README.md
├── DEMO.md
├── demo.sh
├── requirements.txt
├── settings.py              пути, лимиты, pinned index
├── models.py                dataclasses
├── task21_reader.py         SQLite mode=ro
├── datasets.py              read-only Day22/Day24
├── token_accounting.py      ChatML + FakeTokenizer + бюджет
├── prompts.py               RAG prompt, без evaluation-полей
├── context_manager.py       whole-chunk selection
├── schema.py                strict JSON schema
├── citations.py             exact quote verification
├── backends.py              FakeBackend + disabled cloud stub
├── retrieval.py             Static/Lexical retriever (M1)
├── retrieval_e5.py          M2 E5 retrieval worker
├── llama_tokenizer.py       M2 llama-tokenize wrapper
├── token_dry_run.py         M2 token accounting
├── memory_guard.py          M2 memory guard
├── pipeline.py              gate → context → LLM → validation → retry
├── metrics.py               retrieval/citation/trap/lost-correct
├── experiment.py            сохранение результатов без перезаписи
├── main.py                  preflight и dry-run
└── tests/                   89 offline unittest
```

## Команды

```bash
cd gemini-task28

# offline-тесты
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v

# короткая демонстрация
./demo.sh

# read-only проверка БД и датасетов
python3 -B main.py --preflight

# план контекста без модели
python3 -B main.py --dry-run --question-id q01_mcp_servers --top-k 1
```

## Context budget

Для prompt используется Qwen2.5 ChatML:

```text
<|im_start|>system
You are Qwen, created by Alibaba Cloud. You are a helpful assistant.<|im_end|>
<|im_start|>user
RAG policy + context + question<|im_end|>
<|im_start|>assistant
```

`TokenBudget` отдельно хранит:

- `instruction_tokens` — RAG policy;
- `question_tokens` — вопрос;
- `fixed_prompt_tokens` — ChatML + policy + вопрос без evidence;
- `output_reserve` — `max_output_tokens + safety_margin`;
- `evidence_budget` — остаток на чанки.

M1 `FakeTokenizer` считает whitespace-фрагменты. Это **не** токенизатор Qwen;
в M2 его заменит строгий вызов `llama-tokenize` с проверкой фактического
prompt tokens.

## ContextManager

- Чанки добавляются по рангу целиком.
- Первый не влезающий чанк и все последующие отбрасываются.
- Метки `S1..Sn` присваиваются только включённым чанкам.
- `context_overflow=True`, если top1 не помещается; LLM не вызывается.
- `truncated=True`, если есть отброшенные чанки.
- `dropped` хранит исходные rank/chunk_id.

## JSON и цитаты

Модель возвращает только:

```json
{"answer":"... [S1] ...","abstained":false,
 "quotes":[{"text":"дословная цитата","source_label":"S1"}]}
```

Проверки:

- точный набор ключей, без markdown/fenced JSON;
- `answer` непустой; `abstained` bool; `quotes` список;
- source label `S1..Sn`;
- цитата — точная подстрока после нормализации пробелов, 20–1000 символов;
- каждая метка в answer имеет verified quote;
- неизвестные labels, дубликаты и paraphrase отклоняются;
- abstained-ответ не должен содержать quotes/labels и должен быть отказом.

## Retry, gate и abstain

- Максимум 1 retry на вопрос.
- Retry только после schema/citation ошибки.
- В retry prompt добавляется код ошибки; evaluation-поля не добавляются.
- После второго провала — abstain, `stage="validation"`.
- Gate rejection (`stage="gate"`) и context overflow (`stage="context_overflow"`)
  не вызывают backend.
- `FakeBackend` используется для offline pipeline; `CloudBackendDisabled`
  всегда выбрасывает `BackendNotConfigured`.

## Метрики

`metrics.py` считает:

- retrieval hit@1/hit@5 и rank_complete;
- correct / manual_review / incorrect / abstained по control;
- source/quote coverage и citation validity;
- trap: correct_abstention, hallucination, fabricated/unsupported_inference;
- retries и retries per 10;
- prompt tokens;
- lost-correct attribution:
  - `context_drop`, если отброшенный чанк содержал нужный факт;
  - `model_behavior`, если факт не был в отброшенных чанках.

## Результаты

`experiment.py` пишет только в переданный `results_dir`:

```text
run_<id>/
├── config.json
├── results.jsonl
├── summary.json
└── report.md
```

Существующий `run_id` не перезаписывается (`RunExists`).

## Тесты

```text
Ran 89 tests
OK
```

Проверяются, в частности:

- read-only SQLite, `query_only=1`, SHA БД до/после;
- active structural index и fingerprint;
- полный текст чанков > 500 символов;
- SHA control/trap datasets;
- отсутствие expected_answer/required_facts/forbidden в prompt;
- top1/top3/top5, overflow и dropped chunks;
- strict JSON и exact quotes;
- retry ровно один раз;
- gate rejection без вызова LLM;
- lost-correct attribution;
- import isolation и отсутствие секретов.

## Ограничения M1

- M1 не запускает реальный E5/cosine retrieval: `LexicalRetriever` — только offline demo.
- M2-прогон выполнен (retrieval + token dry run); генерации и оценки ответов
  Qwen в M2 по-прежнему нет.
- Нет реальной генерации и JSON-schema grammar; это M3.
- Нет claim audit и финальной матрицы; это M4.
- Качество ответов Qwen2.5-0.5B в M1 не оценивается.

## Следующие этапы

- **M2:** E5 retrieval + `llama-tokenize` — выполнено 2026-12-10, артефакты в
  `results/m2_20261210T093957Z/`.
- **M3:** Qwen CLI + `--json-schema-file`, проверка predicted vs actual tokens.
- **M4:** матрица top1/top3/top5 и c=1024/2048, gate on/off, отчёт.
- **M5:** финализация и демонстрация.

M1 не запускает M2 автоматически.
