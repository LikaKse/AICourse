# Day29 — краткий итог для сдачи

## Что измерено

- Завершённый прогон: **94/94 planned cells**; **26 context_overflow** не
  являются benchmark runs.
- 0 failed/timeout/interrupted/Guard.
- Все 94 имеют answer.txt, metrics.json, stdout.txt, stderr.txt.
- Единицы: Peak RSS = process peak RSS (MiB), не вся RAM; tok/s =
  `generation_tokens_per_s`; TTFT = `ttft_ms`.

## Сравнение моделей (по planned cells)

| Model | Quant | n | Factual | Usable | Trunc | Copy | Peak RSS MiB mean/med | tok/s mean/med | TTFT ms mean/med |
|---|---|---:|---:|---:|---:|---:|---|---|---|
| Qwen2.5-0.5B | Q4_K_M | 36 | 11 (30.6%) | 1 (2.8%) | 30.6% | 41.7% | 599.1/602.4 | 27.66/29.18 | 6962/5796 |
| Qwen2.5-0.5B | Q8_0 | 36 | 9 (25.0%) | 0 | 19.4% | 19.4% | 747.1/750.2 | 30.64/31.44 | 6136/5565 |
| SmolLM2-360M | Q4_K_M | 22 | 10 (45.5%) | 0 | 90.9% | 72.7% | 395.4/407.7 | 28.41/28.51 | 9819/8936 |

## Лучшая конфигурация по качеству

**Qwen2.5-0.5B-Instruct Q4_K_M, context 1024, P2**:

- factual **5/8 (62.5%)**;
- usable **1/8 (12.5%)** — единственная usable-ячейка, но это evidence/question
  echo `C06_q06` (вероятный false positive v1);
- truncation **0/8**;
- copy 50%, citation failure 62.5%;
- peak RSS **592.6 MiB** mean, tok/s **32.18** mean, TTFT **4519 ms** mean.

## Ответы на вопросы

1. **Q4 → Q8:** factual 30.6% → 25.0% (−5.6 п.п.), usable 1 → 0; Q8 быстрее
   (tok/s +10.8%, TTFT −11.9%) и меньше trunc/copy, но +148 MiB RSS; качество
   не улучшилось.
2. **Q8 vs Smol при ограниченной памяти:** Smol 395 MiB против Q8 747 MiB, но
   Smol имеет 90.9% truncation, 72.7% copy и 0 usable. При жёстком <400 MiB
   Smol — единственный вариант, но качество неприемлемо. Q8 не даёт usable
   качества за +350 MiB.
3. **Prompt factual:** P2 лучше: 24.0% → 40.9% (+16.9 п.п.); у Qwen Q4
   11.1% → 50.0% (+38.9 п.п.).
4. **Prompt usability/trunc/copy:** P2 даёт 1 usable vs 0, снижает truncation
   44.0% → 36.4%, но увеличивает copy 34.0% → 47.7% и citation failure
   58.0% → 61.4%. P2 — качественный, но не бесплатный.
5. **Context:** 1024 лучше 2048: factual 41.0% vs 25.5%, usable 2.6% vs 0,
   trunc 20.5% vs 54.5%, TTFT 4319 vs 9438 ms. Но это confounded comparison
   (39/55 planned, 21/5 overflow, разный evidence/top-k).
6. **Best compromise:** Qwen Q4 1024 P2, но **ни одна конфигурация не
   обеспечивает приемлемое качество**; это лучший тестируемый компромисс.
7. **Нельзя доказать:** статистическую стабильность, причинный эффект
   context/prompt, превосходство Q4 над Q8, качество Smol, полную RAM.

## Что отсутствует

Повторные прогоны/доверительные интервалы, system-wide RAM, стандартизованный
TTFT, ручная factual-разметка всех 94, реализация evaluator v2/re-score,
ablation context/prompt. Новый эксперимент для этого не запускался.

## Материалы

- полный отчёт: `report.md`;
- таблица: `comparison_table.csv`;
- рекомендация: `configuration_recommendation.md`;
- prompt/context: `prompt_analysis.md`, `context_analysis.md`;
- ограничения: `limitations.md`;
- видео: `video_outline.md`.
