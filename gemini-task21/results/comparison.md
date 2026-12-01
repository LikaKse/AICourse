# Сравнение стратегий chunking

Сгенерировано: `2026-12-01T15:49:54+00:00`

## Корпус

- документов: **10**
- слов: **13256**
- символов: **109651**
- непустых строк: **1898**
- непустых строк Python-кода: **708**
- word-эквивалентных страниц: **26.51**
- format-aware страниц: **35.59**

## Размеры чанков

| Метрика | Fixed | Structural |
|---|---:|---:|
| count | 142 | 249 |
| min | 126 | 8 |
| max | 1000 | 999 |
| mean | 958.11 | 618.02 |
| median | 1000.0 | 689.0 |
| p10 | 1000.0 | 157.4 |
| p25 | 1000.0 | 355.0 |
| p75 | 1000.0 | 876.0 |
| p90 | 1000.0 | 966.0 |
| p95 | 1000.0 | 985.2 |
| stdev | 167.04 | 294.35 |

## Структурные метрики

| Метрика | Fixed | Structural |
|---|---:|---:|
| boundary_events | 158 | 83 |
| unique_spans_broken | 115 | 25 |
| overlap_rescued | 60 | 0 |
| context_loss | 1 | 1 |
| forced_splits | 20 | 20 |
| forced_with_context | 19 | 19 |
| forced_without_context | 1 | 1 |
| avoidable_violations | 0 | 0 |
| fragments_without_anchor | 94 | 62 |
| code_without_signature | 46 | 21 |
| char_coverage | 1.0 | 0.997173 |
| overlap_ratio | 0.240764 | 0.407404 |
| heading_not_in_text | 79 | 161 |
| no_heading_context | 41 | 0 |
| context_header_coverage | 0.0 | 1.0 |

## Распределение размеров

| Bucket | Fixed | Structural |
|---|---:|---:|
| 0-200 | 1 | 33 |
| 200-400 | 6 | 36 |
| 400-600 | 0 | 37 |
| 600-800 | 2 | 49 |
| 800-1000 | 1 | 94 |
| 1000-1200 | 132 | 0 |
| 1200+ | 0 | 0 |

## Вывод

По фактическим метрикам лучше сохраняет контекст: **structural**.
Значения выше рассчитаны по текущему корпусу и не являются заранее заданными.

`boundary_events` считает границы, `unique_spans_broken` — уникальные блоки;
`overlap_rescued` — блоки, разорванные границей, но целиком сохранённые хотя бы в одном чанке;
`context_loss` — блоки без полного вхождения и без якоря/заголовка.
`better_context` возвращает `tie`, если ключи качества равны;
порядок сравнения: `avoidable_violations`, `context_loss`, `unique_spans_broken`.
Structural `overlap_ratio` может быть > 0 из-за повторённых заголовков/разделителей
таблиц и intro списков; это не overlap окон, как у fixed.
