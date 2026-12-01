# День 21. Индексация документов

Локальный пайплайн индексации: аудит корпуса → загрузка → структурный разбор →
две стратегии chunking → локальные эмбеддинги E5 → SQLite с версионированием
сборок → сравнение и поиск.

**Gemini, OpenAI и другие платные API не используются.** Эмбеддинги считаются
локально моделью `intfloat/multilingual-e5-small` на CPU.

## Архитектура

```text
corpus/manifest.json
  │
  ▼
loaders + normalize + structure
  │  Markdown / Python / TXT / PDF
  ▼
┌─────────────────────┐      ┌──────────────────────┐
│ FixedChunker        │      │ StructuralChunker    │
│ 1000 chars, 200 ov. │      │ headings/blocks/AST  │
└─────────┬───────────┘      └──────────┬───────────┘
          └──────────────┬──────────────┘
                         ▼
               TokenBudget (508 / 512)
               split + повторная проверка
                         ▼
          AutoTokenizer + AutoModel + mean pooling
                         ▼
                 SQLite indexes.db
          index_family / build_fingerprint / index_id
                 active_indexes
```

`SentenceTransformer.encode()` не используется для production-записи: в
sentence-transformers 5.7.0 у него нет `truncation`, а стандартный
`Transformer.preprocess` по умолчанию обрезает по `max_length`. Production-путь
сам считает `input_ids`, проверяет длину и делает mean pooling вручную.

## Корпус

Корпус собран из файлов репозитория и заморожен в `corpus/` с manifest.
Перед копированием выполняется аудит `scripts/audit_corpus.py`:
`clean` / `review_required` / `blocked`; копируются только `clean`.

Фактический состав и объём:

| Метрика | Значение |
|---|---:|
| Документов | 10 |
| Markdown / Python / TXT | 6 / 3 / 1 |
| Слов | 13 256 |
| Символов | 109 651 |
| Непустых строк | 1 898 |
| Непустых строк Python-кода | 708 |
| Word-эквивалентных страниц (`words / 500`) | 26.51 |
| Code-эквивалентных страниц (`lines / 50`) | 14.16 |
| Format-aware страниц | 35.59 |

708 — это **непустые строки Python-кода**, не слова. Основной критерий объёма —
13 256 / 500 = 26.51 страницы; он выше минимума 20.

Аудит: `results/corpus_audit.json`. `gemini-task12/results/personalization/report.md`
прошёл аудит как `clean`; замена не потребовалась.

## Модель

| Параметр | Значение |
|---|---|
| Модель | `intfloat/multilingual-e5-small` |
| Revision | `614241f622f53c4eeff9890bdc4f31cfecc418b3` |
| Размерность | 384 |
| Max sequence | 512 |
| Рабочий бюджет | 508 токенов |
| Pooling | mean pooling по `attention_mask` |
| Нормализация | L2 |

`embedding_text = "passage: " + context_header + "\n\n" + text`.
Токенизация: `add_special_tokens=True`, `truncation=False`, `max_length=None`.
Перед forward проверяется `token_count <= 508` и
`token_count == attention_mask.sum()`. При переполнении работает единый
`TokenBudgetSplitter`; при невозможности корректно разделить индексация
останавливается, неполный эмбеддинг в SQLite не попадает.

## SQLite

Один файл `data/indexes.db`, две независимые семьи:

- `index_family`: `fixed` / `structural`;
- `build_fingerprint`: SHA-256 конфигурации, корпуса, модели, tokenizer и версии
  алгоритмов;
- `index_id`: уникальный физический ID сборки;
- `active_indexes`: не более одной активной сборки на family.

Пересборка fixed не меняет active structural. Старые сборки получают
`status='retired'` и удаляются только через `--prune`. Новая сборка становится
активной только после проверки embeddings, метаданных, `foreign_key_check` и
`integrity_check`.

WAL включается один раз в `initialize()` и проверяется фактический
`journal_mode`; `foreign_keys=ON` и `busy_timeout=5000` ставятся на каждом
соединении. `documents` защищены `ON DELETE RESTRICT`; дочерние данные сборки —
`ON DELETE CASCADE`.

## Установка

```bash
cd ~/work/AICourse/gemini-task21
../venv/bin/python -m venv .venv
.venv/bin/pip install --dry-run --only-binary=:all: -r requirements.txt
.venv/bin/pip install --only-binary=:all: -r requirements.txt
.venv/bin/pip freeze > requirements.lock
```

Основные версии: Python 3.12.6, torch 2.2.2, numpy 1.26.4,
transformers 4.57.6, sentence-transformers 5.7.0, tokenizers 0.22.1,
huggingface-hub 0.36.0, scipy 1.13.1, scikit-learn 1.5.2, pypdf 6.21.4.

Первый запуск скачивает модель (~470 MB) в `HF_HOME`/cache. Платных запросов нет.

## Команды

```bash
# аудит исходников до копирования
.venv/bin/python main.py --audit-corpus

# состав и объём корпуса
.venv/bin/python main.py --corpus-info

# smoke-test реального CPU embedding
HF_HOME="$PWD/.cache/huggingface" .venv/bin/python scripts/smoke_env.py --embed-sample

# индексация
HF_HOME="$PWD/.cache/huggingface" .venv/bin/python main.py --index all --rebuild

# проверка
.venv/bin/python main.py --verify

# сравнение
.venv/bin/python main.py --compare

# поиск
.venv/bin/python main.py --search "Как устроена долговременная память?" --family both --top-k 3

# prune
.venv/bin/python main.py --prune fixed
.venv/bin/python main.py --prune all
.venv/bin/python main.py --prune-documents
```

## Тесты

```bash
.venv/bin/python -m unittest discover -s tests -t . -v
```

Offline-тесты не скачивают модель. Они проверяют аудит, chunking, token budget,
embedding validation, SQLite/PRAGMA, active index, fingerprint, независимость
family, metadata JOIN, orphan detection, overlap-aware statistics, pipeline и CLI.

Реальный smoke-test модели разрешён и не использует платный API; его пропуск не
считается успешным результатом.

## Результаты

Фактические результаты текущего состояния:

| Семья | Active index_id | Чанков | Max token | Статус |
|---|---|---:|---:|---|
| fixed | `fixed-20261201T145151+0000-ce93549983-e3acc5` | 142 | 423 | ready |
| structural | `structural-20261201T145249+0000-4bfb4d25c4-dcc230` | 249 | 431 | ready |

В истории остаётся retired fixed-сборка
`fixed-20261201T144957+0000-ce93549983-e855c3` (142 чанка). Она не удалялась;
`--prune` не запускался.

Сравнение `results/comparison.json`:

| Метрика | Fixed | Structural |
|---|---:|---:|
| `context_loss` | 1 | 1 |
| `avoidable_violations` | 0 | 0 |
| `unique_spans_broken` | 115 | 25 |
| `char_coverage` | 1.0 | 0.997173 |
| `overlap_ratio` | 0.240764 | 0.407404 |

`better_context = "structural"`. Значение `tie` не выставлено, потому что
ключ качества `(avoidable_violations, context_loss, unique_spans_broken)` не
равен: первые две метрики совпадают, но `unique_spans_broken` — 115 против 25.
Tie-breaker по `unique_spans_broken` выбирает structural. `better_coverage = "fixed"`.

`structural` `overlap_ratio` может быть больше нуля из-за повторённых
заголовков/разделителей таблиц и intro списков. Это не overlap окон, как у
fixed; метрика считает фактически повторённые символы.

`main.py --verify` для текущей БД:

```text
fixed:      ok=true, chunks=142, errors=[]
structural: ok=true, chunks=249, errors=[]
orphans:    все 0
journal_mode: wal
```

Поиск по запросу «Как устроена долговременная память?»:

| Family | Score | Источник | Строки |
|---|---:|---|---|
| fixed | 0.839170 | `gemini-task12/README.md` | 5–16 |
| fixed | 0.819698 | `gemini-task12/README.md` | 99–117 |
| structural | 0.832987 | `gemini-task12/README.md` | 7–14 |
| structural | 0.818111 | `gemini-task12/README.md` | 489–495 |

В structural top-3 есть два соседних чанка с одинаковыми строками 489–495
(0.818111 и 0.817870); это следствие token-split, а не разные документы.

Артефакты: `results/comparison.json`, `results/comparison.md`,
`results/index_manifest.json`, `results/corpus_audit.json`.
Значения в JSON рассчитаны по фактическому корпусу и не являются заранее
заданными.

## Ограничения

- PDF-загрузчик реализован через `pypdf`; PDF в корпусе нет, OCR сканированных
  PDF не поддерживается.
- Эвристики предложений/заголовков не идеальны; ограничения зафиксированы в
  `comparison.md`.
- FAISS не используется: для ~сотен чанков достаточно точного cosine по numpy.
- SQLite-база и кэш модели не коммитятся.
- Коммит не создавался.
