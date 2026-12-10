# Day29 M2–M3 — подготовка моделей и smoke-тесты

Статус: **M2 PREPARATION COMPLETE (3/3 VERIFIED); M3 SMOKE 5/5 runs OK;
M3.1–M3.7 guard/matrix audit выполнен; M4 offline-реализация Guard и Matrix
завершена (offline-тесты OK). Полная матрица 120 генераций не запускалась.**

M4 меняет только код/тесты/документацию `gemini-task29/`. Исторические
`results/` не перезаписывались: 14 валидных ячеек, 5 overflow, 1 interrupted
(`C02_q09`) остаются как есть.

M2 — подготовка: pinned provenance, скачивание двух утверждённых файлов,
статическая проверка GGUF metadata, ChatML-совместимости, памяти и диска.
M3 smoke — первые реальные запуски `llama-cli` после отдельного разрешения:
5 прогонов для проверки шаблона, стриминга/TTFT, парсинга timing, RSS и guard.
Полная матрица 12×10 — следующий этап.

## 1. Модели и provenance

| # | Модель | Источник (pinned commit) | Файл | Размер | LFS OID = локальный SHA-256 | Статус |
|---|---|---|---|---:|---|---|
| 1 | Qwen2.5-0.5B-Instruct Q4_K_M | `Qwen/Qwen2.5-0.5B-Instruct-GGUF@9217f5db79a29953eb74d5343926648285ec7e67` | `qwen2.5-0.5b-instruct-q4_k_m.gguf` | 491 400 032 | `74a4da8c…a9db` | ✅ VERIFIED |
| 2 | Qwen2.5-0.5B-Instruct Q8_0 | тот же commit | `qwen2.5-0.5b-instruct-q8_0.gguf` | 675 710 816 | `ca59ca7f…844e` | ✅ VERIFIED |
| 3 | SmolLM2-360M-Instruct Q4_K_M | `unsloth/SmolLM2-360M-Instruct-GGUF@391ed11137586e383b1be0fab9acf01d282c2e11` | `SmolLM2-360M-Instruct-Q4_K_M.gguf` | 270 590 560 | `16c7f166…9e63` | ✅ VERIFIED |

Qwen Q4 — существующий файл Day27, не копировался и не изменялся
(`../gemini-task27/models/qwen2.5-0.5b/…`). Два новых файла лежат в
`models/` и исключены из Git; целостность фиксируется в
`model_manifest.json`.

Все три локальных SHA-256 совпали с опубликованными LFS OID (LFS OID — это
SHA-256 содержимого файла). Revision закреплены 40-hex commit'ами; `main` и
`latest` не использовались.

## 2. GGUF metadata

| Параметр | Qwen Q4_K_M | Qwen Q8_0 | SmolLM2 Q4_K_M |
|---|---|---|---|
| `general.architecture` | `qwen2` | `qwen2` | `llama` |
| `general.name` | `qwen2.5-0.5b-instruct` | `qwen2.5-0.5b-instruct` | `SmolLM2 360M Instruct` |
| `general.file_type` | `15` (Q4_K_M) | `7` (Q8_0) | `15` (Q4_K_M) |
| `general.size_label` | `630M` | `630M` | `360M` |
| `general.parameter_count` | отсутствует | отсутствует | отсутствует |
| Сумма элементов тензоров | 630 167 424 | 630 167 424 | 361 821 120 |
| `context_length` | 32 768 | 32 768 | 8 192 |
| `embedding_length` | 896 | 896 | 960 |
| `block_count` | 24 | 24 | 32 |
| Tensor count | 291 | 291 | 290 |
| Tensor types | F32 121, Q4_K 12, Q5_0 133, Q6_K 12, Q8_0 13 | F32 121, Q8_0 170 | F32 65, Q4_K 16, Q5_0 176, Q6_K 16, Q8_0 17 |

Qwen Q4/Q8 cross-check: одинаковая архитектура, имя модели, размер словаря и
SHA-256 chat template — **совпадают**. `general.parameter_count` в файлах не
записан, поэтому в manifest приведена сумма элементов тензоров; она совпадает
с `general.size_label` (630M / 360M).

## 3. Токенизаторы и ChatML

| Параметр | Qwen Q4/Q8 | SmolLM2 |
|---|---|---|
| `tokenizer.ggml.model` | `gpt2` | `gpt2` |
| Vocab size | 151 936 | 49 152 |
| BOS | `151643` = `<|endoftext|>` | `1` = `<|im_start|>` |
| EOS | `151645` = `<|im_end|>` | `2` = `<|im_end|>` |
| PAD | `151643` = `<|endoftext|>` | `0` = `<|endoftext|>` |
| `add_bos_token` | `false` | `false` |
| `add_eos_token` | не задан | не задан |
| ChatML markers в шаблоне | `<|im_start|>`, `<|im_end|>`, `system` | `<|im_start|>`, `<|im_end|>`, `system` |
| SHA-256 chat template | `d5495a1e…` | `872be49d…` |

Оба шаблона — ChatML с обработкой `system`; при наличии первого system-
сообщения дефолтная подстановка не выполняется. Ручной ChatML из M1
(`<|im_start|>system … <|im_end|>\n<|im_start|>user … <|im_end|>\n<|im_start|>assistant\n`)
структурно совместим с обоими файлами. EOS у обеих моделей — `<|im_end|>`,
BOS не добавляется автоматически. Финальная проверка рендера/токенизации
остаётся за M3 smoke, но статических противоречий нет.

## 4. Manifest

`model_manifest.json` содержит для каждой модели: repo, commit, filename, URL,
ожидаемые размер/SHA/file_type/architecture, локальные размер/SHA, полный GGUF
summary (architecture, name, file_type, quantization, size_label, tensor count,
tensor types, context/embedding/block, tokenizer metadata, special tokens,
chat template excerpt + SHA + markers), список проверок и статус. Также
зафиксированы runtime SHA, Day28 evidence SHA и параметры матрицы.

## 5. Матрица (не запускалась)

12 конфигураций = 3 модели × 2 context (1024/2048) × 2 prompt (P1/P2),
по 10 control-вопросов Day22 → **120 генераций**. Evidence — top-5 из
`gemini-task28/results/m2_20261210T093957Z/retrieval.json` (read-only;
E5 не перезапускался). Trap-вопросы Day24 в основную матрицу не входят.
Порядок моделей — по возрастанию размера файла:
SmolLM2 → Qwen Q4 → Qwen Q8.

Важно для evidence: q03/q04 требуют top-5 (в top-1/top-3 отсутствуют
обязательные факты). Это явно зафиксировано в `QUESTION_TOP_K`; остальные
вопросы используют `CONTEXT_TOP_K` (1 для 1024, 3 для 2048).

## 6. Memory Guard и preflight (M4)

Guard теперь fail-closed. Критические метрики: `page_size`, `free_pages`,
`inactive_pages`, `speculative_pages`, `pressure_level`, `swap_used_mb`,
`swap_free_mb`. Ошибка `vm_stat`/`sysctl`, timeout, `OSError`, malformed
output или отсутствие любой критической метрики — это неуспешный сбор, а не
«безопасное состояние».

`memory_free_percent` — **необязательная диагностика**: ошибка
`memory_pressure -Q` или отсутствие процента попадают в `sample_warnings`, но
не блокируют Guard, если критические метрики корректны. Zombie-процессы
`llama-*` не считаются активными; ошибки `ps`/timeout/malformed output
по-прежнему fail-closed.

```
available_mib = (free_pages + inactive_pages + speculative_pages)
                * page_size / 2^20
```

`available_mib` — оценка reclaimable-памяти, **не гарантия** доступности:
inactive может быть грязной. Поэтому pressure и swap обязательны.

| Порог | Значение | Область |
|---|---:|---|
| `GUARD_START_RESERVE_MIB` | 1536 | preflight |
| `GUARD_RUNTIME_FLOOR_MIB` | 512 | runtime |
| `GUARD_MIN_SWAP_FREE_START_MB` | 512 | preflight |
| `GUARD_MIN_SWAP_FREE_RUNTIME_MB` | 128 | runtime |
| `GUARD_MAX_SWAP_GROWTH_MB` | 512 | runtime |
| start pressure | 1 | preflight |
| critical pressure | 2 | runtime |

`GUARD_MIN_FREE_PAGES=8192` оставлен **только** для parity-теста Day28 и
guard'ом не используется. `GUARD_MIN_AVAILABLE_PAGES` удалён. 1536/512 MiB —
**provisional**-пороги, измеренные на моделях ≤0.5B; они не являются
доказанной гарантией безопасности и требуют калибровки.

`memory_free_percent` — только диагностика, не самостоятельный гейт и не
обязательное поле. `experiment.py --preflight --report` возвращает exit 4 при
FAIL и 0 при PASS; `--report` больше не маскирует провал.

## 6.1. Статусы ячеек и попыток

Ячейка (`run_id`, 120 штук) классифицируется один раз; попытки (строки
`runs.jsonl`) считаются отдельно. Статусы: `completed_valid`,
`guard_interrupted`, `timeout`, `failed`, `interrupted`,
`context_overflow`, `not_started`, `data_integrity_error`.

`completed_valid` требует одновременно: pre-sample ok; нет runtime
violations; `stop_requested == false`; termination не вызывался; `exit_code
== 0`; все четыре обязательных артефакта существуют; `metrics.json` —
валидный JSON; нет противоречий plan/attempts/artifacts.

`answer.txt`, `stdout.txt` и `stderr.txt` могут быть пустыми. Пустой
`answer.txt` допустим только при согласованном `metrics.json`
(`answer_chars=0`). Несогласованность answer/metrics —
`data_integrity_error`. Post-sample ошибка даёт `observability_warning`, но
не отменяет иначе корректный `completed_valid`.

`termination_failed` при наличии stop cause классифицируется как `failed`
(`failure_reason=termination_failed`), а не как `guard_interrupted`;
`termination_failed` без stop_requested — `data_integrity_error`.

Исторические строки со `status=completed` интерпретируются по
`guard.stop_reason`: guard-остановка = `guard_interrupted`, без перезаписи
старых файлов.

## 6.2. Resume, progress и SIGTERM

Resume проверяет hash плана, каждую строку `runs.jsonl`, полную identity
попыток (все пять полей обязательны; отсутствие или несовпадение —
`data_integrity_error`) и не перезаписывает существующие
`plan.json`/`preflight.json`. `runs.jsonl` только append. На resume
отсутствующие overflow-записи не синтезируются (в частности, `C04_q02`);
плановая классификация остаётся `context_overflow`. `progress.json` пишется
атомарно после каждой завершённой ячейки (`tmp` + `fsync` + `os.replace`) и
разделяет cell status и attempt counters; `summary.json` создаётся по новой
схеме только в конце.

SIGTERM обрабатывается кооперативно: matrix останавливает текущий process
group, пишет `stopped.json` со `stage=external_signal`, не перезаписывает
`summary.json` и завершается с exit code 130. `termination_failed`
фиксируется явно в `guard.termination`, `stopped.json`, `progress.json` и
`summary.json`.

## 6.3. Почему изменилась метрика

Сырой `Pages free` на macOS непригоден как единственный сигнал: ядро держит
его около нуля, паркуя RAM в файловом кэше. Первый запуск матрицы
останавливался на `low_free_pages` (5 105 страниц) при
`memory_free_percent=75`, pressure level 1 и swap free 1.3 GB. Это была
ошибка метрики, а не нехватка памяти. Текущий guard использует
`available_mib`, но по-прежнему требует pressure/swap и fail-closed
наблюдаемость.

## 7. Команды

```bash
cd ~/work/AICourse/gemini-task29

# offline-тесты (без моделей и сети)
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v

# матрица 12 конфигураций / 120 прогонов
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --matrix

# preflight памяти и диска (FAIL => exit 4, PASS => exit 0)
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --preflight --report

# проверка трёх моделей и manifest
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --verify --write-manifest

# M3 smoke (только после разрешения; создаёт results/m3_smoke_<ts>/)
PYTHONDONTWRITEBYTECODE=1 python3 -B smoke.py --approved

# demo
./demo.sh
```

`experiment.py --run/--generate/--smoke` намеренно отклоняются: подготовка и
исполнение разделены. Реальные запуски возможны только через `smoke.py
--approved`.

## 8. Безопасность

- Day21–Day28 только читаются; запись вне `gemini-task29/` запрещена
  (`config.ensure_writable`).
- В M2 модели не загружались: GGUF читался статически (header, metadata,
  tensor infos), tensor data не читался.
- В M3 smoke `llama-cli` запускался 5 раз по одному процессу; `llama-server`,
  `llama-tokenize`, E5, torch и облачные API не запускались.
- Никаких `.env`, ключей и секретов; тесты проверяют это автоматически.

## 9. M3 smoke — результаты

Run: `results/m3_smoke_20261210T134104Z` (5/5 exit 0, guard не срабатывал).

| Run | Модель | ctx | prompt | top-k | prompt tok | compl tok | stop | TTFT ms | prefill ms | t/s | RSS MiB | swap Δ |
|---|---|---:|---|---:|---:|---:|---|---:|---:|---:|---:|---:|
| S1 | SmolLM2 Q4_K_M | 1024 | P1 | 1 | 650 | 192 | max_tokens | 4 756 | 4 186 | 37.71 | 366.9 | 0.0 |
| S2 | Qwen Q4_K_M | 1024 | P1 | 1 | 374 | 67 | eos | 3 218 | 2 472 | 35.19 | 592.9 | 0.0 |
| S3 | Qwen Q4_K_M | 2048 | P2 | 5 | 1 234 | 46 | eos | 9 602 | 8 651 | 29.45 | 604.5 | 0.0 |
| S4 | Qwen Q8_0 | 1024 | P1 | 1 | 374 | 71 | eos | 3 437 | 2 483 | 32.64 | 738.4 | 0.0 |
| S5 | Qwen Q4_K_M | 2048 | P1 | 5 | 1 081 | 45 | eos | 8 778 | 7 808 | 29.43 | 604.3 | 0.0 |

Проверки:

- `p2_has_more_prompt_tokens_than_p1 = true` (1 234 vs 1 081) — system prompt
  из `-sys` реально применяется шаблоном модели, а не игнорируется.
- `q4_q8_prompt_tokens_equal = true` (374 = 374) — один tokenizer, корректная
  токенизация.
- `ttft_ge_prefill_all = true`; `ttft_minus_prefill_ms` = 570–970 ms — это
  загрузка модели и старт процесса.
- Все ответы — `eos`, кроме S1, который упёрся в `max_tokens=192`.
- RSS: 367 / 593 / 604 / 738 MiB (Smol / Q4 / Q4-2048 / Q8); swap delta 0.0.

**TTFT-методика.** `llama-cli` печатает prompt echo, поэтому stdout был переведён
на PTY с большим окном; TTFT — время от `Popen` до первого символа ответа после
prompt echo, с удалением ANSI. Через pipe TTFT получался ≈ wall time из-за
блочной буферизации — этот вариант отклонён. TTFT включает загрузку модели и
prefill; `prompt_eval_ms` из `slot print_timing` публикуется отдельно и не
подменяет TTFT.

**Ограничение smoke-качества.** S1 (SmolLM2) `is_correct=true` только потому,
что модель дословно вывела таблицу evidence: substring-матчер засчитал все
facts. Это не качественный вывод, а ограничение метрики. После M3.1 evaluator
помечает такие ответы `evidence_copy_suspected=true` (S1: coverage 0.978), не
меняя `is_correct`; для матрицы смотрите также `needs_manual_review`. Qwen-
модели ответили только alias'ами и пропустили `readonly`/`tools`.

## 10. M3.1 — аудит evaluator, TTFT и артефактов

**Evaluator.** `required_facts` проверяются как подстроки после casefold +
collapse whitespace (`all_of` — все, `any_of` — хотя бы одна); `forbidden` —
подстроки; отказ определяется по наборам фраз; `manual_review_if` — отдельные
флаги. Определение `is_correct` не менялось: все facts, нет forbidden, нет
abstention.

Добавлена диагностика копирования evidence (не влияет на `is_correct`):

- `evidence_copy_suspected` — покрытие ответа verbatim 24-символьными
  n-граммами из evidence ≥ 0.5 при ≥ 40 символах;
- `evidence_copy_coverage`, `evidence_copy_covered_chars`,
  `evidence_copy_longest_chars`;
- `needs_manual_review` и `manual_review_reasons`
  (`manual_review_if` / `evidence_copy_suspected`).

Пересчёт на сохранённых smoke-ответах: S1 coverage 0.978 (flag), S2 0.30,
S3 0.22, S4 0.28, S5 0.42 (без flag); `is_correct` не изменился ни в одном
run. Ограничение остаётся: substring-матчер всё ещё даёт S1 `is_correct=true`,
поэтому в матрице нужен ручной review/агрегация с учётом диагностики.

**TTFT.** PTY + большое окно, удаление ANSI, фильтр служебных prefixes
(`[ Prompt:`, `Exiting...`, banner/timing) и ожидание неполных служебных
prefixes. TTFT засчитывается только если exit=0, нет timeout/guard-stop,
`completion_tokens > 0` и ответ непустой; иначе `ttft_ms=null`, а
`ttft_candidate_ms`/`ttft_invalid_reason` сохраняются. TTFT включает загрузку
модели и prefill; `prompt_eval_ms` хранится отдельно. Проверено на реальных
stdout: offset указывает ровно на первый символ ответа (S1–S5), а на
синтетических последовательностях сервисные строки не дают TTFT.

**Артефакты.** `summary.json` и `runs.jsonl` совпадают объект-в-объект; 5/5
runs, потерь нет; у каждого run есть answer/metrics/command/stdout/stderr/
system/prompt_user; `prompt_tokens` и `completion_tokens` совпадают с
`slot print_timing` в stderr; фиксированные параметры одинаковы (различается
только context, как и задумано); секретов не найдено; минимум free pages во
время smoke 980 791, max swap used 1 206.75 MB, pressure 1.

Полная матрица 120 генераций **не запускалась** — следующий отдельный этап.

## 11. M4 — offline-реализация Guard и Matrix

Реализованы только offline-компоненты и тесты. Модели, tokenizer,
`llama-*`, smoke, matrix и resume в M4 не запускались.

**Guard.** `MemorySample`, `MemorySampleResult`, `ProcessScan`,
`Evaluation`, `TerminationResult`, `collect_memory()`,
`scan_llama_processes()`, единый `evaluate(phase=start|runtime)` и
`terminate_group()`. `run_guarded` удалён; второй реализации нет.

**Process termination.** `terminate_group` отвечает только за process group;
`smoke.py` отдельно проверяет `proc.poll()`/`proc.wait(timeout=30)`. Ошибка
`ps`/timeout/malformed/PermissionError/OSError — `termination_failed`, а не
«процессов нет». Только зомби не считаются живыми, но фиксируются в
`TerminationResult.detail`. Если `proc.wait` дал `TimeoutExpired`, итог —
`termination_failed`.

**Matrix.** Раздельные статусы ячеек/попыток, строгий resume с hash плана,
append-only `runs.jsonl`, атомарный `progress.json`, SIGTERM/exit 130,
`termination_failed_attempts` в progress/summary. Исторические
`summary.json`, `runs.jsonl`, `plan.json` и артефакты не перезаписывались.

**Текущие исторические счётчики (read-only):** `completed_valid=14`,
`context_overflow=5`, `interrupted=1 (C02_q09)`, `not_started=100`,
`failed=0`, `guard_interrupted cells=0` (2 guard-attempts у перезапущенных
ячеек). `C02_q09` не перезапускается; missing overflow row `C04_q02` не
добавляется.

### Команды только для offline-проверки

```bash
cd ~/work/AICourse/gemini-task29
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --matrix
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --preflight --report
PYTHONDONTWRITEBYTECODE=1 python3 -B experiment.py --verify
PYTHONDONTWRITEBYTECODE=1 python3 -B smoke.py --list
PYTHONDONTWRITEBYTECODE=1 python3 -B matrix.py --help
git diff --check
```

### Команды экспериментальных запусков (не выполнять без отдельного разрешения)

```bash
# реальный smoke
PYTHONDONTWRITEBYTECODE=1 python3 -B smoke.py --approved
# реальная матрица / resume (план задаётся явно; m3_plan.json не используется)
PYTHONDONTWRITEBYTECODE=1 python3 -B matrix.py --run --approved \
  --plan-path results/m4.9_plan_20261210T170825Z/plan.json
PYTHONDONTWRITEBYTECODE=1 python3 -B matrix.py --run --approved \
  --plan-path results/m4.9_plan_20261210T170825Z/plan.json \
  --resume <run_dir>
```

`--plan-path` обязателен. Для `--plan`/`--refresh` обязателен явный
`--plan-out`; исторический `results/m3_plan.json` защищён от записи.

Реализация Guard/Matrix и экспериментальная оценка моделей — разные этапы;
M4 не означает, что эксперимент завершён.

## 12. M4.6–M4.8 — rubric, evaluator v2 и quality gating

Создан `eval_rubric.json` (Day29-local overlay; Day22 dataset read-only).
`eval_version = day29-m4.6-v1`. Rubric содержит для всех 10 вопросов
required/additional facts, forbidden-противоречия и правила отказа.

`evaluation.py` теперь разделяет:

```text
execution_validity
required_facts_coverage
additional_coverage
factual_correctness
evidence_grounding
evidence_copy_suspected
truncation
citation_compliance
abstention_correct
needs_manual_review
```

Legacy-поля (`is_correct`, `required_facts_missing`, `evidence_copy_*`)
сохранены. `completed_valid` больше не означает правильность ответа.

Evaluator использует boundary-aware phrases/regex, поэтому:
- `формальный` не совпадает с `неформальный`;
- q07 требует `bool`-типы;
- q03 network требует `TaskApiError`/`ToolError`;
- q10 проверяет ветки `is_error=True/False`;
- citation-only/фрагменты получают `manual_review`.

P1/P2 prompts согласованы: самостоятельный ответ, единый формат `[S1]…[S5]`,
короткая цитата только как подтверждение, единый отказ при недостатке
evidence.

Sidecar пересчёта пяти smoke-ответов:

```text
audit/m4.6_smoke_recompute/eval_recompute.json
rubric_sha256 = 9ae44cd78441433c46af28b0277d66f21f9a41e65dab73fa565491d95270f33d
```

S1: execution valid, factual correct, но `quality_usable=false` из-за copy,
truncated и citation_missing; S2/S4/S5: execution valid, factual incomplete;
S3: citation-only/incomplete. Исходные smoke-файлы не перезаписывались.

### M4.8 — quality_usable и воспроизводимость

`evaluation.py` теперь возвращает:

```text
quality_usable = execution_validity
                 AND factual_correctness
                 AND required_facts_coverage == 1.0
                 AND evidence_support
                 AND NOT evidence_copy_suspected
                 AND NOT truncation
                 AND citation_compliance (если требуется)
                 AND NOT citation_only_or_fragment
                 AND NOT unexpected_abstention

quality_complete = quality_usable AND additional_coverage == 1.0
```

`matrix.aggregate` считает quality accuracy по `quality_usable`, отдельно
публикует `factual_correct`, `quality_complete`, `abstention_correct`,
`copy_suspected`, `truncated`, `citation_failure`, `needs_manual_review`.
Если `quality_usable` отсутствует (legacy), `accuracy=null`, а
`quality_not_computed` > 0: legacy `factual_correctness` не подменяет quality.

q01 имеет Day29-local question override в `eval_rubric.json`; Day22 dataset не
изменён. Plan/summary/run metadata содержат `eval_version`, `rubric_sha256`,
`prompt_sha256`, `prompt_id`, `question_id`, `model_key`, `context_size`,
`top_k`, `question_top_k`, `context_top_k`.

Sidecar hash: `9ae44cd78441433c46af28b0277d66f21f9a41e65dab73fa565491d95270f33d`.

## 13. M4.9 — token accounting status

M4.9 token accounting was attempted only through the existing Day29 planner.
The planner stopped at its own fresh preflight (`swap_free` below 512 MiB), so
the full `llama-tokenize` accounting run and the M4.9 plan were **not**
created. No old plan or result was overwritten.

Code-side M4.9 metadata/aggregation additions are implemented and offline-tested:
`quality_usable`, `quality_complete`, quality-evaluated denominator, plan
`plan_version=day29-m4.9`, output reserve 192, total_required, prompt hashes,
eval/rubric hashes and q03/q04 top5 metadata.

The earlier blocking condition (`swap_free_mb=338.0` < 512) was resolved by a
later authorized recovery: M4.9 completed with 120/120 cells, 94 fit and 26
context_overflow. See `audit/m4.9_recovery_20261210T170746Z/`.

## 14. M4.11 — matrix execution safety corrections

`matrix.py --run` and `--resume` now require an explicit `--plan-path`; the
legacy `results/m3_plan.json` is never an implicit run input. The selected
plan file SHA-256 is checked against `--plan-sha256` or a sibling
`manifest.json`, and the plan structure/version/configuration is validated
before any launch.

A fresh run directory is created without requiring a pre-existing
`runs.jsonl`; `run_meta.json` binds it to the canonical and file SHA-256 of the
source plan. Resume validates the binding, `plan_sha256` and `prompt_sha256`
of every journal row, and fails closed before writing on any mismatch.

Start-phase memory preflight runs immediately before every planned cell, in
addition to the runtime guard. A preflight failure prevents the spawn and
stops the matrix; there is no automatic retry. Historical plans and run
artifact directories are protected from `--plan`/`--refresh` writes.

M4.11 is offline-only. The experimental matrix remains forbidden until a
separate audit and explicit user approval.

## 15. M4.13 — resume integrity and fail-closed corrections

- `--run`/`--resume` require a valid sibling `manifest.json`; an explicit
  `--plan-sha256` must agree with it and cannot replace it.
- Duplicate `run_id` values in `runs.jsonl` are rejected before any write or
  spawn.
- Resume rejects `answer.txt`/`metrics.json` without a corresponding journal
  row; existing artifacts are not overwritten.
- Per-cell preflight exceptions and simulated SIGINT write `stopped.json` and
  then re-raise the original exception. The configured SIGINT handler uses the
  normal stop path.
- `progress.json` is a **derived cache**, not an authoritative checkpoint.
  `runs.jsonl` plus validated artifacts are authoritative; resume never trusts
  or preserves a corrupt progress file.

M4.13 remains offline-only. The experimental matrix remains forbidden until an
independent M4.14 audit and explicit user approval.

## 16. M4.15 — security corrections

- `load_verified_plan()` reads the plan bytes once, verifies the manifest SHA
  against those exact bytes, and parses the same byte snapshot. A swap between
  hash and parse is rejected.
- Run directories are protected by an exclusive advisory lock (`.m4.lock`)
  acquired before resume validation and before fresh-run writes/spawn. A busy
  run is refused before file changes or spawn; the lock is never auto-unlinked
  and is released on normal exit, exceptions, or process death.
- Critical run files and smoke artifacts are opened through `safeio.py`, which
  rejects symlinked components, paths outside the run root, and non-regular
  files. Journal appends are serialised and atomically replaced; atomic JSON
  writes use unique temp files, eliminating shared `.tmp` collisions.
- Fresh run directories are created with exclusive `mkdir`; timestamp collisions
  are refused rather than overwritten.

M4.15 remains offline-only. The experimental matrix remains forbidden until an
independent M4.16 audit and explicit user approval.

The descriptor-based path traversal, hard-link rejection and atomic append
introduced in M4.17 supersede the symlink-only details above; see section 17.

## 17. M4.17 — security corrections and final stabilization

M4.17 resolves the M4.16 audit findings F1–F6. Offline/mocked only.

- **F1/F2 — descriptor-based `safeio.py`.** Every path component is opened
  relative to the previous directory descriptor with `O_NOFOLLOW |
  O_DIRECTORY`; security never depends on re-resolving a string path. Writes
  create a unique `O_EXCL` temp file in the verified parent directory and
  `os.replace()` it, so an existing inode (including a hard link) is never
  modified. Hard-linked writable targets are rejected before the replace.
  `append_text()` serialises with an exclusive `flock` on the verified parent
  directory, reads the old bytes and atomically replaces with old+new, so
  concurrent appends are not lost and a hard link is never written through.
- **F3 — fresh-run lock ordering.** The run directory is created/validated and
  the lock is acquired before `plan.json`, `run_meta.json` or
  `preflight.json` are written. A crash before `run_meta.json` leaves an
  adoptable directory (`.m4.lock`, `plan.json`, `preflight.json` only); the
  next fresh run adopts it under the lock instead of being wedged forever.
- **F4 — unique resume evidence.** `summary_resume` and `stopped_resume` names
  keep the UTC stamp and add PID plus a random token, so two resumes in the
  same second never overwrite each other.
- **F5 — exclusive plan creation.** `write_plan()` writes a temp file and
  `link()`s it to the final name; an existing target fails with
  `PermissionError` and is never silently replaced.
- **F6 — deterministic concurrency tests.** The maintained tests use one shared
  mock context outside the worker threads. The frozen M4.15 test remains as
  historical evidence; its corrected copy and 20-run stability proof are in
  the M4.17 audit directory.

M4.17 remains offline-only and does not authorise the experimental matrix. An
independent M4.18 audit and explicit user approval are still required.
