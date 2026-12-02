# Демонстрация Дня 23

Offline, без Gemini и без пересборки индексов.

## 1. Проверить read-only DB

```bash
cd ~/work/AICourse/gemini-task23
shasum -a 256 ../gemini-task21/data/indexes.db
git -C ~/work/AICourse status --short
```

## 2. Offline-тесты

```bash
PYTHONDONTWRITEBYTECODE=1 ../gemini-task21/.venv/bin/python -B \
  -m unittest discover -s tests -t . -v
```

Ожидается `31 test`, `OK`.

## 3. Основной прогон

```bash
HF_HOME="$PWD/../gemini-task21/.cache/huggingface" \
  ../gemini-task21/.venv/bin/python -B main.py \
  --family both --rewrite-provider fake --run-id demo-20261203
```

Показать:

- fixed and structural;
- A vector baseline;
- B MMR: 20→5, но это reranking, не filter;
- C hybrid RRF;
- D rewrite;
- A-R/C-O/C-R rewrite ablation;
- threshold sensitivity;
- Q11 отдельно.

## 4. Результаты

```bash
python3 -m json.tool results/run_demo-20261203/summary.json
sed -n '1,160p' results/run_demo-20261203/report.md
```

Фактический прогон `offline-20261203c`:

- fixed A: hit@5 0.9, MRR 0.6417;
- structural A: hit@5 1.0, MRR 0.85;
- fixed C: hit@5 0.9, improved 3 / worsened 1;
- structural C: hit@5 1.0, improved 0 / worsened 3;
- B fixed: hit@5 0.8, worsened 3;
- Q11: vector/lexical/hybrid hit rank 1 на обоих индексах;
- threshold: structural q04 unique=19, q05 unique=12, raw=20;
- в `rewrite_ablation.json` есть четыре явные delta-поля.

## 5. Audit

```bash
grep -o '"origin": "[^"]*"' results/run_demo-20261203/audit_all.jsonl | sort | uniq -c
```

В `audit_all.jsonl` для каждого вопроса/стратегии есть:

- vector/lexical/final rank;
- vector/BM25/RRF/MMR scores;
- origin;
- evidence groups;
- relevance;
- decision/reason.

## 6. Проверить read-only

```bash
shasum -a 256 ../gemini-task21/data/indexes.db
git -C ~/work/AICourse status --short
```

SHA-256 не должен измениться.

## 7. Live (не запускать сейчас)

```bash
# после отдельного разрешения
GEMINI_API_KEY=... \
  ../gemini-task21/.venv/bin/python main.py \
  --family both --rewrite-provider live --live --allow-live \
  --max-live-rewrites 20
```

Перед live нужно показать planned rewrites (11), hard limit и стоимость.
