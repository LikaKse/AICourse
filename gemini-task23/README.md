# День 23. Реранкинг и фильтрация

Offline-сравнение retrieval-стратегий на двух active-индексах Дня 21:

- fixed — 142 chunks;
- structural — 249 chunks.

SQLite Дня 21 открывается только read-only (`mode=ro`, `PRAGMA query_only=ON`).
Индексы не пересобираются. Gemini/API не вызываются.

## Стратегии

- **A** — vector baseline: original question, top-20 candidates → top-5.
- **B** — vector + MMR (λ=0.7): diversity reranking 20 → 5. Это **не** relevance filter.
- **C** — vector + lexical BM25 + RRF: original question, vector top-20 и lexical top-20 → RRF top-5.
- **D** — C с query rewrite: rewritten query используется только для retrieval.
- Диагностика rewrite: `A-R` (rewritten + vector), `C-O` (= C), `C-R` (= D).

### RRF

```text
rrf(key) = 1.0/(60 + vector_rank) + 1.0/(60 + lexical_rank)
```

Один chunk, найденный обоими поисками, получает сумму обоих вкладов.
Дедупликация идёт по `(source, char_start, char_end)`.
Tie-break: `RRF`, vector contribution, lexical contribution, ranks, `chunk_id`,
source, позиции.

### Lexical

In-memory BM25 + coverage-first exact identifier ranking:

- `k1=1.2`, `b=0.75`;
- точные identifiers (`_content_text`, `MCPCallResult`, `TaskNotFound`, `2.4.0`, `--read-only`) получают отдельный приоритет;
- dotted identifier разбивается на части;
- Day21 DB не получает FTS-таблиц.

### MMR

MMR меняет порядок, а не отбрасывает нерелевантные чанки:

```text
MMR = λ * sim(query, chunk) - (1-λ) * max sim(chunk, selected)
```

`λ=0.7`. В отчёте до/после: 20 → 5, но это ограничение контекста/диверсификация.

### Threshold sensitivity

Threshold не используется в main B. Sensitivity показывает, что absolute 0.55/0.65
не фильтруют E5 score; relative `top1−0.01` слишком агрессивен, `top1−0.05` почти
ничего не меняет. Результаты сохранены в `threshold_sensitivity.json`.

## Результаты offline

Запуск:

```bash
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
  ../gemini-task21/.venv/bin/python -B main.py \
  --family both --rewrite-provider fake --run-id offline-20261203c
```

### Main matrix

| index | strategy | hit@1 | hit@3 | hit@5 | MRR | hit_count | avg_irrelevant | before | after |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| fixed | A | 0.5 | 0.8 | 0.9 | 0.6417 | 9 | 2.5 | 20.0 | 5.0 |
| fixed | A-R | 0.3 | 0.7 | 0.8 | 0.4867 | 8 | 2.6 | 20.0 | 5.0 |
| fixed | B | 0.5 | 0.6 | 0.8 | 0.5900 | 8 | 3.1 | 20.0 | 5.0 |
| fixed | C | 0.4 | 0.9 | 0.9 | 0.6500 | 9 | 2.3 | 31.5 | 5.0 |
| fixed | D | 0.4 | 0.8 | 0.9 | 0.6033 | 9 | 2.4 | 31.3 | 5.0 |
| structural | A | 0.8 | 0.8 | 1.0 | 0.8500 | 10 | 2.9 | 19.1 | 5.0 |
| structural | A-R | 0.7 | 0.7 | 1.0 | 0.7650 | 10 | 2.6 | 19.0 | 5.0 |
| structural | B | 0.8 | 0.8 | 1.0 | 0.8500 | 10 | 3.0 | 19.1 | 5.0 |
| structural | C | 0.6 | 0.8 | 1.0 | 0.7283 | 10 | 2.7 | 31.4 | 5.0 |
| structural | D | 0.6 | 0.8 | 1.0 | 0.7283 | 10 | 2.6 | 31.0 | 5.0 |

`before` для C/D — объединение vector и lexical keys, поэтому больше 20.

### Rewrite ablation

| index | vector original hit@5 | vector rewritten hit@5 | hybrid original hit@5 | hybrid rewritten hit@5 |
|---|---:|---:|---:|---:|
| fixed | 0.9 | 0.8 | 0.9 | 0.9 |
| structural | 1.0 | 1.0 | 1.0 | 1.0 |

FakeRewriter на текущих правилах **ухудшил** vector fixed (4 worsened),
hybrid fixed/structural по hit@5 не изменился; D улучшил/ухудшил отдельные
ранги. Это честный offline-результат, не «успех rewrite».

### Q11 version stress (отдельно)

Q11 не входит в основную десятку. На обоих индексах vector, lexical и hybrid
нашли evidence на rank 1:

```text
fixed/vector      hit=True rank=1
fixed/lexical     hit=True rank=1
fixed/hybrid      hit=True rank=1
structural/vector hit=True rank=1
structural/lexical hit=True rank=1
structural/hybrid hit=True rank=1
```

### Relevance

`relevant` = expected source **и** хотя бы одна evidence group.
Просто source-hit не считается релевантным.
Evidence может покрываться разными chunks.
`partially_relevant` и `other_source_evidence` считаются отдельно.

### Threshold sensitivity (фактические counts)

| index | rule | raw avg/range | unique avg/range | retained avg/range | final avg | hit@5 | MRR |
|---|---|---|---|---|---:|---:|---:|
| fixed | absolute 0.55 | 20.0 (20–20) | 20.0 (20–20) | 20.0 (20–20) | 5.0 | 0.9 | 0.6417 |
| fixed | top1−0.01 | 20.0 (20–20) | 20.0 (20–20) | 2.3 (1–4) | 2.3 | 0.7 | 0.5667 |
| fixed | top1−0.02 | 20.0 (20–20) | 20.0 (20–20) | 5.8 (1–11) | 4.0 | 0.9 | 0.6417 |
| structural | absolute 0.55 | 20.0 (20–20) | 19.1 (12–20) | 19.1 (12–20) | 5.0 | 1.0 | 0.85 |
| structural | top1−0.01 | 20.0 (20–20) | 19.1 (12–20) | 2.7 (1–10) | 2.2 | 1.0 | 0.85 |
| structural | top1−0.02 | 20.0 (20–20) | 19.1 (12–20) | 7.2 (1–20) | 3.4 | 1.0 | 0.85 |

Structural `19.1` — это **unique candidates после dedup**, а `20.0` — raw
top-20 до dedup. Per-question counts (`q04=19`, `q05=12`) сохранены в
`threshold_sensitivity.json`; абсолютный 0.55 не фильтрует, поэтому retained
unique = unique.

### Rewrite deltas

Направление: rewrite = rewritten − original; fusion = hybrid − vector.

| index | delta | hit@1 | hit@3 | hit@5 | MRR |
|---|---|---:|---:|---:|---:|
| fixed | rewrite vector | -0.2 | -0.1 | -0.1 | -0.155 |
| fixed | rewrite hybrid | 0.0 | -0.1 | 0.0 | -0.046667 |
| fixed | fusion original | -0.1 | +0.1 | 0.0 | +0.008333 |
| fixed | fusion rewritten | +0.1 | +0.1 | +0.1 | +0.116666 |
| structural | rewrite vector | -0.1 | -0.1 | 0.0 | -0.085 |
| structural | rewrite hybrid | 0.0 | 0.0 | 0.0 | 0.0 |
| structural | fusion original | -0.2 | 0.0 | 0.0 | -0.121667 |
| structural | fusion rewritten | -0.1 | +0.1 | 0.0 | -0.036667 |

D остаётся C-R; alias map сохранён в summary.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  -m unittest discover -s tests -t . -v
```

Результат: **31 test, OK**.

## Артефакты

```text
results/run_offline-20261203c/
├── config.json
├── queries.jsonl
├── audit_all.jsonl
├── retrieval_A.jsonl
├── retrieval_A-R.jsonl
├── retrieval_B.jsonl
├── retrieval_C.jsonl
├── retrieval_D.jsonl
├── rewrite_ablation.json
├── threshold_sensitivity.json
├── mmr_sensitivity.json
├── rrf_sensitivity.json
├── q11_stress.json
├── summary.json
└── report.md
```

`config.json` содержит active index IDs, fingerprints, DB SHA-256, dataset hash,
BM25/MMR/RRF params и rewrite provider.

## Live

Live rewrite не запускался. Для будущего live:

- 10 основных rewrites + 1 optional Q11 = 11;
- hard limit 20;
- `--rewrite-provider live --live --allow-live`;
- перед запуском показать model/params/planned rewrites/стоимость и получить
  отдельное разрешение.

## Ограничения

- BM25 слаб на русской морфологии; vector остаётся основным.
- MMR — diversity reranking, не фильтр релевантности.
- Threshold absolute/relative не подбирался под контрольную десятку.
- Q11 отдельный version stress, не main.
- Используется окружение Дня 21; новые модели не скачивались.
- `gemini-task21` и `gemini-task22` не изменялись.
- Коммит не создавался.
