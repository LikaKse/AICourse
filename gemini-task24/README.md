# День 24. Цитаты, источники и анти-галлюцинации

Offline-проект поверх read-only индексов Дня 21. Day21–Day23 не изменяются.
SQLite открывается только в режиме `mode=ro` с `PRAGMA query_only=ON`.
Gemini и другие платные API не используются; модели не скачиваются.

## Архитектура

```text
вопрос
  → Task21Reader (mode=ro)
  → VectorRetriever (structural, top-20 → top-5)
  → RelevanceGate (cosine + anchors-v2)
      fail → отказ без вызова LLM
  → ExtractiveFakeLLM (строгий JSON)
  → SchemaValidator (модель не возвращает source/section/chunk_id)
  → SourceResolver (реальные метаданные чанка)
  → CitationVerifier (дословная цитата после ws-нормализации)
  → ClaimAudit (claims, supporting_quote_ids, auto proxy)
  → Metrics / manual semantic review
```

Модель возвращает только:

```json
{"answer": "...", "abstained": false,
 "quotes": [{"text": "...", "source_label": "S1"}]}
```

`source`, `section`, `chunk_id` добавляет harness из реального retrieval
context. Модель не может их придумать.

## Проверки

- **TrapAuditGuard** перед запуском сверяет `index_id`, DB SHA-256, family,
  chunk_count, document_count и `all_valid`. Устаревший audit блокирует
  trap-прогон; автоматической пересборки нет.
- **Trap audit** ищет `absence_patterns` по всем active structural chunks
  (249) и всем 10 документам, используя `casefold` для кириллицы.
- **Calibration audit** проверяет 8 positive supporting chunks/anchors и
  8 negative absence patterns по всему индексу.
- **Threshold** калибруется только на 16 отдельных вопросах. Это
  экспериментальная калибровка, **не статистическая гарантия**.
- **CitationVerifier** принимает только дословную подстроку после нормализации
  пробелов/переносов. Поля называются
  `normalized_match_start/end` — это координаты нормализованного текста,
  не raw-позиции чанка.
- **ClaimAudit** защищает версии, десятичные числа, даты, сокращения, пути,
  имена файлов и идентификаторы от разбиения. Неопределимый claim получает
  `not_reviewable`, а не искусственное утверждение.
- **Semantic review** хранится отдельно. `fully_supported_answer_rate` равен
  `null`, пока ручное ревью не завершено. Proxy-метрика хранится отдельно.

## Запуск

```bash
cd ~/work/AICourse/gemini-task24

# 1. Аудит ловушек (read-only)
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  scripts/audit_traps.py \
  --db ../gemini-task21/data/indexes.db \
  --trap-dataset datasets/trap_questions.json \
  --out datasets/trap_audit.json \
  --markdown datasets/trap_audit.md

# 2. Аудит калибровочного набора
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  scripts/audit_calibration.py \
  --db ../gemini-task21/data/indexes.db \
  --calibration datasets/calibration_questions.json \
  --out datasets/calibration_audit.json

# 3. Калибровка threshold (offline E5)
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  scripts/calibrate_threshold.py \
  --db ../gemini-task21/data/indexes.db \
  --calibration datasets/calibration_questions.json

# 4. Offline E2E
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  main.py --run-id offline-20261204

# 5. Тесты
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  -m unittest discover -s tests -t . -v
```

## Threshold

Текущий выбранный порог:

```text
cosine_threshold = 0.85
anchor_threshold = 0.1
min_supporting_chunks = 2
```

На калибровочных 16 вопросах: TP=8, TN=8, FP=0, FN=0, TPR=1.0, TNR=1.0,
balanced accuracy=1.0. Это результат на 8+8 примерах, а не статистическая
гарантия; control и trap-наборы для выбора порога не использовались.
Результаты, альтернативы и Pareto frontier сохранены в
`config/calibration_results.json`.

## Ограничения

- `ExtractiveFakeLLM` — детерминированный mock, а не оценка качества Gemini.
- 10 control и 5 trap — малые наборы; метрики не претендуют на статистическую
  значимость.
- Anchor coverage — вспомогательный фильтр, не доказательство ответа.
- Автоматический claim proxy не является семантической проверкой.
- Ручная semantic review в первом offline-прогоне может остаться `pending`;
  в этом случае `fully_supported_answer_rate` равен `null`.
