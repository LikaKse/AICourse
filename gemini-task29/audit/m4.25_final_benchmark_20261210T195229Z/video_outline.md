# План демонстрационного видео (3–5 минут)

**Язык:** русский. **Длительность:** ~4:30. **Статус:** план; видео не записано.
Все цифры — из M4.20; новый прогон не нужен.

## 0:00–0:25 — Введение

- Цель Day29: сравнить локальные малые модели для RAG-ответов.
- Что измеряли: factual correctness, usable, RAM, tok/s, TTFT, truncation,
  citation failure.
- Оговорка: 94 planned runs, 26 context_overflow не являются запусками.

## 0:25–1:05 — Данные и методика

- 3 модели: Qwen 0.5B Q4, Qwen 0.5B Q8, SmolLM2 360M Q4.
- Контексты 1024/2048; prompts P1/P2; 10 вопросов.
- 94/94 completed, 0 failed; артефакты полные.
- Peak RSS — RSS процесса, не вся RAM; tok/s и TTFT — из metrics.

## 1:05–2:00 — Сравнение моделей

Показать таблицу:

| Model | Factual | Usable | Peak RSS | tok/s | TTFT |
|---|---:|---:|---:|---:|---:|
| Qwen Q4 | 30.6% | 1 | 599 MiB | 27.7 | 6962 ms |
| Qwen Q8 | 25.0% | 0 | 747 MiB | 30.6 | 6136 ms |
| Smol Q4 | 45.5% | 0 | 395 MiB | 28.4 | 9819 ms |

Акцент: Q8 быстрее, но +148 MiB и ниже factual; Smol лёгкий, но 90.9%
truncation и 0 usable.

## 2:00–2:45 — Prompt и контекст

- P1 → P2: factual 24.0% → 40.9% (+16.9 п.п.); у Qwen Q4 +38.9 п.п.
- P2: truncation ниже (44% → 36.4%), copy выше (34% → 47.7%), usable 1.
- 1024 vs 2048: factual 41.0% vs 25.5%; trunc 20.5% vs 54.5%; TTFT 4319 vs
  9438 ms. Оговорка: сравнение confounded.

## 2:45–3:40 — Лучшая конфигурация

**Qwen2.5-0.5B Q4_K_M, 1024, P2:**

- factual 5/8 (62.5%), usable 1/8;
- truncation 0/8;
- 592.6 MiB, 32.18 tok/s, 4519 ms TTFT;
- но единственная usable-ячейка — evidence/question echo C06_q06; это
  вероятный false positive v1.

Показать три колонки:
- технически лучшая: Qwen Q4 1024 P1 (3371 ms, 34.8 tok/s, 594 MiB), но
  factual 12.5%;
- лучшая по качеству: Qwen Q4 1024 P2;
- для <400 MiB: Smol Q4 1024 (368 MiB), но качество неприемлемо.

## 3:40–4:20 — Ограничения

- один прогон на ячейку, нет доверительных интервалов;
- 26 overflow не runs;
- context/prompt confounded;
- factual — string matching, не человеческая истина;
- usable=1 и он спорный;
- RAM — только peak RSS;
- Q4/Q8 различия не доказаны статистически.

## 4:20–4:40 — Вывод

- Лучший тестируемый компромисс: Qwen Q4 1024 P2.
- **Ни одна конфигурация не показала приемлемое качество usable-ответов.**
- Следующий шаг: evaluator v2 + anti-copy/citation prompt; новый прогон — только
  после отдельного разрешения.

## 4:40–4:55 — Материалы

- `comparison_table.csv`, `report.md`, `configuration_recommendation.md`,
  `limitations.md`.
- Слайды/скринкаст ещё нужно подготовить; видео не записано.
