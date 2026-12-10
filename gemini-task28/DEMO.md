# Day28 M1 — offline demo

Демонстрация работает **без моделей, E5, torch, llama-tokenize, llama-cli и
сетевых вызовов**. Она показывает read-only индекс Day21, датасеты Day22/Day24
и offline context plan.

```bash
cd ~/work/AICourse/gemini-task28
```

## 1. Offline-тесты

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
```

Ожидается:

```text
Ran 89 tests
OK
```

## 2. Короткая демонстрация

```bash
./demo.sh
```

Ожидается:

```text
Day 28 M1 offline demo passed; no model was started.
```

## 3. Read-only проверка Day21 и датасетов

```bash
python3 -B main.py --preflight
```

Ожидаемая форма:

```text
[preflight] db: .../gemini-task21/data/indexes.db
[preflight] db_sha256: 2e91857f...a60d656
[preflight] active: structural structural-20261201T145249+0000-4bfb4d25c4-dcc230
[preflight] fingerprint: 4bfb4d25...e171e2
[preflight] chunks/documents: 249/10
[preflight] control: 10 questions, sha256=...
[preflight] traps: 5 questions, sha256=...
```

База открывается только на чтение. Никаких `INSERT`, `UPDATE`, переиндексации
или изменения Day21 не выполняется.

## 4. Context plan без модели

```bash
python3 -B main.py --dry-run \
  --question-id q01_mcp_servers --top-k 1
```

Ожидаемая форма:

```text
[dry-run] question: q01_mcp_servers
[dry-run] context_size=2048 max_output=192 top_k=1
[dry-run] prompt_tokens=... evidence_budget=... included=1 dropped=... truncated=... overflow=False
[context] S1 rank=1 score=... chunk... gemini-task20/README.md:1-14
[dry-run] no model was started
```

`LexicalRetriever` в M1 — только детерминированная заглушка для demo; это не
E5 и не оценка качества retrieval.

## 5. Варианты top1/top3/top5

```bash
python3 -B main.py --dry-run --question-id q01_mcp_servers --top-k 3
python3 -B main.py --dry-run --question-id q01_mcp_servers --top-k 5
```

В выводе видно, какие чанки включены (`[context]`) и какие отброшены
(`[dropped]`). Чанки не обрезаются посередине.

## 6. Что намеренно не запускается

- E5Embedder, SentenceTransformer, torch, transformers.
- llama-tokenize, llama-cli, llama-server, Qwen.
- Gemini, DeepSeek, OpenAI и другие облачные API.
- Переиндексация Day21.
- Запись в Day21–Day27.

## 7. Ограничения

M1 проверяет контракты и offline-логику, а не качество RAG. Реальный retrieval,
фактический подсчёт токенов Qwen и генерация появятся в M2–M3.

## 8. M2 — реальный retrieval/token dry run (выполнен 2026-12-10)

M2-код: `retrieval_e5.py`, `llama_tokenizer.py`, `token_dry_run.py`,
`memory_guard.py`. Guarded-прогон выполнен 2026-12-10 на `run_id`
`m2_20261210T093957Z`: E5 retrieval 17 с, token dry run 35 с (146 вызовов
`llama-tokenize`, 90 планов). Guard не ослаблялся; прогон прошёл после
освобождения памяти (закрыт Chrome). Артефакты: `results/m2_20261210T093957Z/`
(`retrieval.json`, `token_accounting.json`, `summary.json`, `report_m2.md`).

Кратко: overflow 0/90; control hit@1 8/10, hit@5 10/10; при c=1024 top3/top5
урезаются (11 и 14 вопросов), при c=2048 всё помещается; evidence-группы
теряются у `q03_task_errors` и `q04_fetched_at` (кроме 2048/top5).

Команды guarded-запуска:

```bash
cd ~/work/AICourse/gemini-task28
DAY21_VENV=../gemini-task21/.venv/bin/python
RUN=m2_YYYYMMDDTHHMMSSZ

$DAY21_VENV -B memory_guard.py --timeout 900 -- \
  $DAY21_VENV -B retrieval_e5.py --run-id "$RUN"

python3 -B memory_guard.py --timeout 1800 -- \
  python3 -B token_dry_run.py --run-id "$RUN"
```

Qwen generation по-прежнему не запускается.
