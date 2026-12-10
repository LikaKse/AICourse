# Day29 M4 — offline-демонстрация Guard и Matrix (без inference)

Все шаги ниже безопасны: модель не загружается, `llama-cli`,
`llama-tokenize`, smoke, matrix и resume не запускаются. M4 — это
реализация Guard/Matrix; экспериментальная оценка моделей остаётся
отдельным этапом.

## 1. Offline-тесты

```bash
cd ~/work/AICourse/gemini-task29
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
```

Ожидается: `Ran 200 tests ... OK` (число может расти по мере добавления
тестов; актуальное значение — в выводе). Тесты работают на синтетических GGUF
fixture'ах и mocks, без сети, без настоящих моделей и без `llama-*`.

Оценка качества идёт по `eval_rubric.json` (`eval_version=day29-m4.6-v1`).
`completed_valid` означает только execution validity; `factual_correctness`,
citation/copy/truncation/coverage считаются отдельно. Sidecar пересчёта
пяти smoke-ответов: `audit/m4.6_smoke_recompute/eval_recompute.json`.

## 2. Матрица

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --matrix
```

Ожидается: `configs=12 planned_runs=120` и 12 строк `C01…C12`.

## 3. Preflight памяти/диска

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --preflight --report
```

Печатает JSON: `available_mib` = (free+inactive+speculative) × page_size,
`page_size`, `free_pages`, `inactive`, `compressed`, swap, pressure,
активные llama-процессы, диск и `violations`.

Guard fail-closed: отсутствующая/некорректная критическая метрика, ошибка
`vm_stat`/`sysctl`, timeout или ошибка `ps` — это FAIL, а не «безопасно».
`memory_free_percent` — необязательная диагностика. Zombie `llama-*` не
считаются активными. `--report` не маскирует FAIL: exit code 4 при FAIL,
0 при PASS. Пороги 1536/512 MiB — provisional; `available_mib` — оценка,
не гарантия.

## 4. Проверка моделей и manifest

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --verify --write-manifest
```

Ожидается три строки `[VERIFIED]` и `overall_status=VERIFIED m2_ready=True`.
Проверка читает файлы, считает SHA-256 и разбирает GGUF metadata статически;
модель в память не загружается.

## 5. Запрет случайного inference

```bash
python3 -B experiment.py --run
```

Ожидается `REFUSED: model execution is disabled in M2` и exit code 2.
Реальные запуски возможны только через `smoke.py --approved`.

## 6. M3 smoke — только список (без запуска)

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B smoke.py --list
```

`smoke.py --approved` запускает реальный `llama-cli` и **не входит** в
offline-демонстрацию. Он выполняется только после отдельного разрешения.
Результаты прошлого smoke: `results/m3_smoke_20261210T134104Z/`.

## 7. Экспериментальные команды (не выполнять в offline-демо)

```bash
# реальный smoke
PYTHONDONTWRITEBYTECODE=1 python3 -B smoke.py --approved

# реальная матрица (план задаётся явно; m3_plan.json не используется)
PYTHONDONTWRITEBYTECODE=1 python3 -B matrix.py --run --approved \
  --plan-path results/m4.9_plan_20261210T170825Z/plan.json

# resume существующего запуска
PYTHONDONTWRITEBYTECODE=1 python3 -B matrix.py --run --approved \
  --plan-path results/m4.9_plan_20261210T170825Z/plan.json \
  --resume <run_dir>
```

Эти команды запускают модели и требуют отдельного письменного разрешения.
Они не входят в `demo.sh` и не должны выполняться на этапе M4.

## 8. Полная demo (без inference)

```bash
./demo.sh
```

Запускает offline-тесты, `experiment.py --matrix`, preflight и (если файлы
есть) верификацию. Модели, smoke, matrix `--run` и resume не запускает.
M4 не означает завершение эксперимента.
