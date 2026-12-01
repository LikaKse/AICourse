# Сценарий видео Дня 21

Ориентировочно 5–6 минут. Все эмбеддинги локальные; Gemini/OpenAI не используются.

> `demo.sh` и `main.py --demo` выполняют `--index all --rebuild`, поэтому в
> режиме финальной проверки они не запускаются. Для существующих индексов
> используются только read-only команды из раздела 0.

## 0. Read-only проверка существующих индексов

```bash
.venv/bin/python main.py --verify
.venv/bin/python main.py --corpus-info
.venv/bin/python main.py --search "Как устроена долговременная память?" --family both --top-k 3 --offline
```

Фактический результат `--verify`:

```text
fixed:      ok=true, chunks=142, errors=[]
structural: ok=true, chunks=249, errors=[]
orphans:    все 0
journal_mode: wal
```

Active index IDs:

```text
fixed:      fixed-20261201T145151+0000-ce93549983-e3acc5
structural: structural-20261201T145249+0000-4bfb4d25c4-dcc230
retired:    fixed-20261201T144957+0000-ce93549983-e855c3
```

## Подготовка

```bash
cd ~/work/AICourse/gemini-task21
export HF_HOME="$PWD/.cache/huggingface"
.venv/bin/python --version
.venv/bin/pip list --format=freeze | grep -E '^(torch|numpy|transformers|sentence-transformers|pypdf)=='
```

## 1. Аудит и корпус

```bash
.venv/bin/python main.py --audit-corpus
.venv/bin/python main.py --corpus-info
```

Показать:

- все 10 документов имеют статус `clean`;
- `report.md` прошёл аудит;
- 13 256 слов, 109 651 символ, 1 898 непустых строк;
- 708 непустых строк Python-кода — это строки, не слова;
- 26.51 word-эквивалентных страниц.

## 2. Smoke-test модели

```bash
.venv/bin/python scripts/smoke_env.py --embed-sample
```

Показать:

- Python 3.12.6, x86_64;
- версии torch/numpy/transformers/sbert;
- реальный CPU embedding;
- shape `(2, 384)`, нормы 1.0;
- `token_count == attention_mask.sum()`;
- cosine manual path и SentenceTransformer ≈ 1.0.

## 3. Индексация

```bash
.venv/bin/python main.py --index all --rebuild
```

Показать:

- два `index_id`;
- fixed и structural строятся независимо;
- fixed: 1000 символов, overlap 200;
- structural: заголовки/секции/код;
- token budget 508;
- индекс записывается в SQLite только после проверки.

## 4. Проверка

```bash
.venv/bin/python main.py --verify
sqlite3 data/indexes.db "select c.strategy, count(*) from chunks c join active_indexes a on a.index_id=c.index_id group by c.strategy;"
sqlite3 data/indexes.db "select index_family, index_id, status from index_runs order by created_at;"
sqlite3 data/indexes.db "select index_family, index_id from active_indexes;"
```

Показать:

- `journal_mode=wal`;
- `foreign_keys=1`, `busy_timeout=5000`;
- active fixed/structural имеют `ready`;
- нет orphan-записей;
- `token_count <= 508`;
- BLOB `embedding` имеет размер 384 × 4;
- фактически: fixed 142 chunks (active), structural 249 chunks;
- в истории остаётся retired fixed с 142 chunks.

Фактические размеры и метрики:

| Метрика | Fixed | Structural |
|---|---:|---:|
| chunks | 142 | 249 |
| max token | 423 | 431 |
| `context_loss` | 1 | 1 |
| `avoidable_violations` | 0 | 0 |
| `unique_spans_broken` | 115 | 25 |
| `char_coverage` | 1.0 | 0.997173 |
| `overlap_ratio` | 0.240764 | 0.407404 |

`better_context = structural`; tie-breaker — `unique_spans_broken`.
Structural `overlap_ratio` может включать повторённые заголовки/разделители
таблиц и intro списков, а не только overlap окон.

## 5. Сравнение

```bash
.venv/bin/python main.py --compare
```

Показать `results/comparison.md`:

- количество чанков;
- размеры;
- `boundary_events`, `unique_spans_broken`;
- `overlap_rescued`;
- `context_loss`, `forced_splits`, `avoidable_violations`;
- `char_coverage` и `overlap_ratio`;
- вывод по фактическим метрикам.

## 6. Поиск

```bash
.venv/bin/python main.py --search "Как устроена долговременная память?" --family both --top-k 3 --offline
```

Фактический top-3:

```text
fixed:
  0.839170 gemini-task12/README.md:5-16   [День 12. Персонализация ассистента]
  0.819698 gemini-task12/README.md:99-117 [Архитектура]
  0.815577 gemini-task12/README.md:490-506 [Выводы]

structural:
  0.832987 gemini-task12/README.md:7-14   [Актуальная архитектура]
  0.818111 gemini-task12/README.md:489-495 [Выводы]
  0.817870 gemini-task12/README.md:489-495 [Выводы]
```

В structural два соседних чанка с одинаковыми строками 489–495 — это
token-split, а не разные документы.

## 7. Тесты

```bash
.venv/bin/python -m unittest discover -s tests -t . -v
```

Показать offline-тесты. Реальный smoke-test запускается отдельно и не
маскируется как skipped.
