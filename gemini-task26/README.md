# День 26. Локальная LLM и бюджет железа

Проект содержит **инфраструктуру** для offline-экспериментов с llama.cpp на
Intel Mac (конфигурацию моделей, строгую схему результатов, safety gates,
guarded runner, fail-closed state, monitoring, tokenizer binding и
offline-тесты) и **фактические результаты** разрешённых ручных запусков
Qwen2.5-1.5B и проверки границы памяти Qwen2.5-7B.

Цель задания — определить, насколько практично запускать локальную LLM на
Intel MacBook Pro 2020 с 16 GB RAM, измерить скорость, память, swap и границы
контекста, не выдавая ручные эксперименты за готовый production pipeline.

## Важно

- Runtime archive и модели находятся в `quarantine/`; runtime статически
  распакован в `llama-b13044/`, ожидаемый production path подготовлен копией в
  `runtime/llama-b13044-bin-macos-x64/` (см. `RUNTIME_VERIFICATION.md`).
- `llama-tokenize` реально запущен на Qwen2.5-1.5B и проверен (tokenizer anchor
  закреплён). `llama-cli` реально запущен вручную на Qwen2.5-1.5B для трёх
  тестовых prompt; результаты: `results/manual_qwen2.5-1.5b_2026-12-08/`.
- Qwen2.5-7B проверена только на границу памяти: единственная попытка
  остановлена после 3.15 s из-за роста swap; модель безопасно не загрузилась.
  Результаты: `results/manual_qwen2.5-7b_2026-12-08/`.
- Context sweep для Qwen2.5-1.5B остановлен на 2048 защитным контроллером
  из-за резкого падения free pages; 4096/8192/16384 не запускались.
  Результаты: `results/context_sweep_2026-12-08/`.
- `llama-server` и `llama-bench` не запускались.
- Ollama и LM Studio не устанавливались.
- Тесты, demo и проверки не запускают LLM и не обращаются к сети.
- `scripts/run_experiment.py` реализован, но **не запускался с реальным runtime**:
  production wrapper остаётся fail-closed из-за незаполненных anchors и
  отсутствующего `runtime/bin/python3`, а его флаг `-no-cnv` не принимается
  `llama-cli` b13044.
- Ручные запуски **не означают** готовность production runner. Production
  execution по-прежнему требует `--allow-model-run`, инициализированного state,
  одобренных anchors, tokenizer manifest и всех preflight проверок.
- Сводка и полная таблица измерений: `FINAL_REPORT.md`.

## Итоги экспериментов (2026-12-08)

Оборудование: MacBook Pro 13″ 2020, Intel Core i5-1038NG7 (4 physical /
8 logical), 16 GiB RAM, macOS 15.4.1, x86_64, CPU-only llama.cpp b13044.

| Показатель | Qwen 1.5B | Qwen 7B |
|---|---|---|
| Размер модели | 1.04 GiB | 4.36 GiB |
| Загрузка | Успешна | Безопасно не завершена |
| Генерация | 27–31 tok/s | Не началась |
| Peak RSS | ~1.93 GB | Не измерен |
| Swap growth | Без заметного роста | +635.75 MB |
| Практический вывод | Подходит | Не подходит в условиях эксперимента |

Qwen2.5-1.5B: три ручных запроса, exit code 0, prompt processing 77–94 tok/s,
короткий ответ около 5.5 s, ответ на 320 токенов около 14 s. Качество ответов
ограничено: были фактические ошибки (VRAM названа non-volatile) и неполный
ответ на сложный QA-запрос из-за лимита 320 токенов.

Qwen2.5-7B: единственная попытка остановлена через 3.15 s с `swap_growth`
+635.75 MB; генерация не началась. Это результат в фактическом состоянии
системы, а не доказательство невозможности запуска после reboot.

Context sweep (отдельно от успешного короткого запуска 1.5B). Статус:
`CONTEXT BOUNDARY REACHED — SAFE STOP`.

| Context | Prompt tokens | Peak RAM | Swap growth | Prompt tok/s | Generation tok/s | Результат |
|---:|---:|---:|---:|---:|---:|---|
| 2048 | 1781 | не измерен | 0 MB | N/A | N/A | Остановлен через 1.578 s, `low_free_pages` |
| 4096 | 3780 | — | — | — | — | Не запускался |
| 8192 | 7855 | — | — | — | — | Не запускался |
| 16384 | 15942 | — | — | — | — | Не запускался |

Free pages на 2048 упали примерно с 86 461 до 3 892; swap не рос. Предыдущий
короткий запуск 1.5B при context 2048 был успешным, поэтому sweep не доказывает
непригодность 2048. Максимальная граница контекста не установлена; 4096–16384
остаются непроверенными.

## Способ ручного запуска

Использован прямой ручной запуск проверенного `llama-cli`, без production
runner и без `-no-cnv`:

```bash
runtime/llama-b13044-bin-macos-x64/llama-cli \
  -m quarantine/models/model_a/qwen2.5-1.5b-instruct-q4_k_m.gguf \
  -f prompt.txt \
  -n 320 -c 2048 -t 4 -b 128 \
  --seed 42 --temp 0.0 --top-p 1.0 \
  --no-display-prompt --single-turn --perf --show-timings -ngl 0
```

Точные команды, prompt’ы, stdout/stderr, metrics JSON и memory samples лежат в
`results/manual_qwen2.5-1.5b_2026-12-08/`,
`results/manual_qwen2.5-7b_2026-12-08/` и
`results/context_sweep_2026-12-08/`. Production runner не использовался.

## Запуск guarded entry point

`run_llama.sh` не использует caller PATH. Абсолютный путь скрипта сначала
превращается в physical absolute path, `CDPATH` нейтрализуется до любых `cd`,
а каталог проекта вычисляется только из этого пути. Wrapper отказывается
запускаться через symlink, отвергает symlink для `runtime`, `runtime/bin`,
`runtime/bin/python3` и runner, требует regular file, ownership текущего
пользователя и executable bit. Дополнительно wrapper содержит single-user
pins `TRUSTED_PYTHON_SHA256` и `TRUSTED_RUNNER_SHA256`: fake runner или fake
interpreter с правильным owner больше не принимается. Runner передаётся
интерпретатору через stdin; интерпретатор хеширует именно прочитанные байты и
только затем компилирует/исполняет их, поэтому замена runner после открытия
файла не меняет исполняемые байты. `TRUSTED_PYTHON_SHA256` остаётся пустым:
TOCTOU между hash-проверкой самого interpreter и `exec` на macOS в текущей
архитектуре не устранён, поэтому production execution fail-closed до появления
доверенного launcher. Pins защищают от случайной/частичной подмены, но не от
владельца машины, который может изменить сам wrapper. Затем runner запускается
через `/usr/bin/env -i` с фиксированным окружением.

Перед первым реальным запуском нужно явно подготовить доверенный интерпретатор:

```text
<bootstrap>/runtime/bin/python3
```

Этот путь не скачивается проектом автоматически. Если файл отсутствует или не
исполняем, wrapper завершается fail-closed. Нельзя подменить интерпретатор
через PATH, `PYTHONPATH`, `PYTHONHOME` или переменные окружения: wrapper
использует `-E -s` и очищенное окружение.

## Trust model

Python не даёт криптографической защиты от произвольного кода в том же
процессе. Защита строится на другом:

- CLI runner не принимает `--config`, `--llama-cli`, `--monitor-script` или
  `--time-bin`; используются фиксированные пути;
- `GateResult` — только отчёт. `gate_b` и `gate_b8192` **не принимают**
  GateResult как доказательство, а пересчитывают prerequisites из raw rows;
- Gate A/A8192/B/B8192 привязаны к boot, model/revision/hash, run IDs,
  snapshot fingerprint и prerequisite fingerprint;
- каждый run резервируется в `run_registry.jsonl`, а завершённый результат
  запечатывается записью `seal` с fingerprint строки; predecessor без
  reserve+seal для того же boot/identity не принимается;
- `gate_a`, `gate_a8192`, `gate_b`, `gate_b8192` и `summarize_results`
  не принимают registry rows от вызывающего кода; registry загружается только
  из фиксированного production state, а completed/aborted success требует
  reserve+seal+publish и проверки опубликованных `result.json`/`runs.jsonl`.
- tokenizer имеет отдельный `TRUSTED_TOKENIZER_BINARY_SHA256`; manifest не
  создаёт доверие сам по себе;
- при отсутствии, повреждении или неоднозначности state запуск отклоняется.

`run_experiment.py` больше не имеет `allow_test_paths` в production
`RunDependencies`. Production API всегда вызывает `verify_production_dependencies`;
тестовые сценарии используют явный mock тестового seam, а не аргумент
включения test mode. Прямой CLI `python3 scripts/run_experiment.py
--allow-model-run` fail-closed: production execution разрешён только через
контролируемый `run_llama.sh`, который вызывает private launcher entry.

Локальный владелец машины всё равно может изменить код, state или бинарники.
Это ограничение документировано честно; chmod/HMAC не являются абсолютной
защитой от владельца.

## Фиксированные safety-пути

```text
config:        gemini-task26/config/models.json
runtime:       gemini-task26/runtime/llama-b13044-bin-macos-x64/llama-cli
prepared:      gemini-task26/llama-b13044/ (static verification only)
monitor:       gemini-task26/scripts/monitor_macos.sh
time:          /usr/bin/time
state:         gemini-task26/results/state/
```

CLI не позволяет заменить эти пути. `--model-dir`, `--tokenizer` и
`--tokenizer-manifest` задаются отдельно; tokenizer manifest привязан к модели,
revision и SHA-256 файлов.

В `config/models.json` поле `runtime.binary_sha256` сейчас `null` и **не
является trust anchor**. Production runner использует константы
`TRUSTED_RUNTIME_BINARY_SHA256`, `TRUSTED_MONITOR_SCRIPT_SHA256` и
`TRUSTED_TOKENIZER_BINARY_SHA256`. Runtime и monitor anchors пока `null`;
`TRUSTED_TOKENIZER_BINARY_SHA256` закреплён после реального запуска
`llama-tokenize` на model A. Пока хотя бы один обязательный anchor не
закреплён, production CLI отказывается запускаться. Порядок независимого
закрепления описан в `TRUST_ANCHORS.md`. Значения нельзя подставлять; anchor
остаётся `None`, если артефакт не проверен.

## Аппаратная конфигурация

Подтверждено фактическими запусками:

- MacBookPro16,2, 13″, 2020;
- Intel Core i5-1038NG7, 4 physical / 8 logical;
- 16 GiB RAM;
- x86_64, macOS 15.4.1;
- llama.cpp b13044 CPU-only, без GPU acceleration;
- использовано 4 threads.

Во время экспериментов система уже имела высокий swap (после 7B примерно
12–13 GB used). Это не считается чистым baseline. Для воспроизводимых
измерений нужен reboot/восстановление низкого swap и новые B0/B1.

## Архитектура

```text
check_hardware.sh       → hardware.json (read-only, без serial/UUID)
day26_hardware.py       → allowlist scan GGUF без symlink escape
monitor_macos.sh PID    → operational RSS/swap/pressure CSV
run_llama.sh            → guarded entry point
run_experiment.py       → fixed-path preflight, lock, monitor, cleanup, result
recover_publish.py      → explicit publish recovery после seal/result сбоя
measure_ttft.py         → localhost TTFT с prompt hash и deadline
context_sweep.py        → tokenizer-based context plan с provenance
summarize_results.py    → offline-сводка со строгой safety-валидацией
day26_core.py           → метрики, gates, JSON Schema, append-only
day26_tokenizer.py      → tokenizer manifest и фактический token count
day26_state.py          → fail-closed state, block history и run lock
```

## Модели

Model A — Qwen2.5-1.5B-Instruct Q4_K_M:

```text
Qwen/Qwen2.5-1.5B-Instruct-GGUF
qwen2.5-1.5b-instruct-q4_k_m.gguf
1 117 320 736 bytes
sha256 6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e
status: manual llama-cli run successful (3 prompts)
```

Model B — Qwen2.5-7B-Instruct Q4_K_M:

```text
Qwen/Qwen2.5-7B-Instruct-GGUF
qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf
sha256 dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db
3 993 201 344 bytes

qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf
sha256 539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a
689 872 288 bytes

total 4 683 073 632 bytes
split.count = 2, part 1 split.no = 0, part 2 split.no = 1, tensors 280 + 59
status: NOT SAFELY LOADED in the actual memory state (one guarded attempt)
```

`run_experiment.py` принимает только фиксированный `config/models.json` и
проверяет точные model IDs, revisions, quantizations, имена, размеры и SHA-256
всех файлов.

## State и блокировка

Перед первым запуском state нужно явно инициализировать:

```bash
cd ~/work/AICourse/gemini-task26
python3 -B scripts/init_state.py
```

State состоит из:

- `state.json` — marker, `state_id`, generation и identity state-директории;
- `block_history.jsonl` — hash-chain истории block events;
- `blocked_until_reboot.json` — текущий block;
- `run_registry.jsonl` — reserve/seal/publish записи run IDs;
- `generation.log` — hash-chain поколений и хэши state-файлов;
- `run_in_progress.json` — маркер незавершённого запуска;
- `run.lock` — диагностический файл; сам lock берётся на inode state-директории;
- `EMERGENCY_BLOCK` — аварийный маркер, если state/block нельзя записать.

Проверяются generation, хэши всех state-файлов, checksum chain, permissions,
symlinks и identity state-директории. Повреждение, удаление или откат
отдельных файлов обнаруживаются. Полный откат **всех** state-файлов, включая
`generation.log`, к старой внутренне согласованной копии без внешнего
доверенного монотонного хранилища неотличим от нормального состояния. Это
явное ограничение, а не заявляемая гарантия.

Run ID регистрируется глобально до B2. Повторное использование того же run ID
в другом out-dir отклоняется. Если запуск сорвался после регистрации, run ID
остаётся израсходованным — это fail-closed.

`run_in_progress.json` пишется до старта llama-cli и обновляется после Popen.
При SIGKILL supervisor маркер остаётся; следующий запуск получает
`unfinished_run_detected` и не стартует. Это не убивает уже осиротевший
llama-cli, но не позволяет молча продолжить эксперименты. Очистка маркера
происходит только после подтверждённого cleanup и успешной записи результата.

Маркер хранит boot_id. Для маркера предыдущей загрузки следующий запуск
получает `stale_run_in_progress` и также не стартует. Явное восстановление
выполняется только через `scripts/recover_state.py` с `--current-boot-id`,
`--confirm-no-processes` и отдельным действием; current-boot marker очистить
нельзя. Аналогично `EMERGENCY_BLOCK` требует явного recovery и не снимается
автоматически только из-за смены boot_id.

Если результат содержит `next_runs_blocked_reason` (включая thermal/metrics
cases), runner теперь пишет текущий state block и выставляет
`requires_reboot=true`, а не оставляет поле информационным. Следующий запуск
с другим out-dir также блокируется до reboot.

Явное восстановление stale-состояния:

```bash
python3 -B scripts/recover_state.py \
  --current-boot-id boot-... \
  --clear-stale-progress \
  --confirm-no-processes
```

Скрипт отказывается очищать marker текущего boot, marker без известного
boot_id и состояние при живых PID. `EMERGENCY_BLOCK` восстанавливается
отдельным `--clear-stale-emergency` с тем же подтверждением.

Запуск отклоняется (`NOT RUN`), если marker/history отсутствуют, повреждены,
имеют слишком открытые permissions, если block отсутствует при наличии history
для текущего boot, или если checksum/boot/JSON не сходятся. После обычного
reboot валидный block старого boot игнорируется, но history сохраняется.

Lock берётся через `flock` на inode state-директории, а не на удаляемый
`run.lock`. Поэтому удаление `run.lock` не позволяет второму runner-у получить
параллельный execution path. `run.lock` остаётся диагностическим файлом.
Замена самой state-директории/full-disk restore — остаточное ограничение
локального владельца.

## Tokenizer requirement

Ручной `--prompt-tokens` не является доказательством длины prompt.
`run_experiment.py` и `context_sweep.py` требуют:

- `--tokenizer PATH`;
- `--tokenizer-manifest PATH`.

Manifest проверяет:

- `schema_version`;
- `model_id` и `model_revision`;
- SHA-256 всех файлов модели;
- `tokenizer_binary_sha256`;
- `tokenizer_name` и `tokenizer_version`.

`manifest.tokenizer_binary_sha256` — только декларация. Независимый anchor
находится в `day26_tokenizer.TRUSTED_TOKENIZER_BINARY_SHA256` и закреплён за
`llama-b13044/llama-tokenize` после повторной проверки SHA-256 и реального
запуска на model A; он относится к самому `llama-tokenize`, не к runtime
archive. Production token counting остаётся fail-closed для self-signed
manifest, изменённого tokenizer и symlink. Anchor не устраняет TOCTOU между
проверкой hash и exec (TOK-02). Тестовые fixture anchors передаются явно
только в тестах.

Native tokenizer contract:

```text
<llama-tokenize> -m <model.gguf> -f <prompt> --ids
```

Ожидается ровно один bracket-list ID в stdout; количество токенов равно длине
списка. Пустой список, пустой stdout, лишние строки, некорректный формат,
timeout и ненулевой exit code являются ошибкой. Модель проверяется по
`expected_model_sha256` (model A); vocabulary Qwen2.5-1.5B берётся из самого
GGUF. Совместимость tokenizer проверена реальным запуском `llama-tokenize` на
Qwen2.5-1.5B Q4_K_M (английский и русский prompt, UTF-8). Qwen2.5-7B ещё не
проверялась. При отсутствии/несовместимости tokenizer запуск запрещён:

```text
status = NOT RUN
experiment_status = not_run
stop_reason = tokenizer_...
context_overflow_risk = true
B2/B3 не создаются
```

`context_sweep.py` сохраняет фактический tokenizer name/version/hash, manifest
SHA-256, model ID/revision и hashes файлов.

Tokenizer subprocess запускается с отдельным allowlist environment
(`PATH=/usr/bin:/bin:/usr/sbin:/sbin`, `LANG/LC_ALL=C`, `TZ=UTC`), без shell.
stdout/stderr читаются отдельными bounded reader threads, каждый ограничен
8 MiB; при превышении процесс немедленно завершается. Invalid UTF-8 stdout —
ошибка, stderr декодируется с заменой для диагностики. Timeout сохраняется;
stdout и stderr не смешиваются.
`DYLD_*`, `LLAMA_*`, `GGML_*` и caller PATH не передаются.

## Run identity

Каждый допустимый `run_id` имеет фиксированную семантику в `RUN_SPECS`
(`day26_core.py`): role, model, revision, quantization, `run_kind`,
`context_size`, `prompt_id`, `prompt_sha256`, runtime provenance и model files.
Эти значения являются trust constants, а не данными из result row.

```text
a_cold_short / a_warm_short : run-kind=short  prompt-id=short  context=4096
a_medium                    : run-kind=medium prompt-id=medium context=4096
a_long                      : run-kind=long   prompt-id=long   context=4096
a_ctx_512..4096, a_ctx_8192 : run-kind=context prompt-id=context_sweep
b_ctx_2048..8192            : run-kind=context prompt-id=context_sweep
```

Prompt SHA-256 закреплены в коде для bundled prompt files. Для context-run
используется `benchmarks/prompts/medium.txt`. Несовпадение prompt file с
закреплённым hash блокирует запуск до subprocess. `run_kind`, `context_size` и
`prompt_id` проверяются на preflight, а затем повторно в validator/Gate/summary.

## Context prerequisites

Обязательная последовательность определяется **role, run_id и context size**.
`--prompt-id` и `--run-kind` обязаны соответствовать `RUN_SPECS`; это
проверяется на preflight до создания subprocess. Predecessor должен иметь
reserve+seal в state registry и успешный terminal status.

```text
A: a_ctx_512 → a_ctx_1024 → a_ctx_2048 → a_ctx_4096 → a_ctx_8192
B: b_ctx_2048 → b_ctx_4096 → b_ctx_8192
```

`--prompt-id manual --context-size 8192` не обходит проверку. Для 8192 нужен
именно соответствующий run ID и успешный predecessor в том же boot, с той же
моделью/revision, RSS ниже лимита, swap delta ≤512 MB и B3 restored. Повторный
run ID отклоняется.

## Environment and artifact identity

llama-cli и monitor получают отдельные минимальные окружения с фиксированным
`PATH`; `DYLD_*`, `LLAMA_*`, `GGML_*` и остальные переменные caller-а не
передаются.

Runner запоминает `device/inode/size/mtime` для model files, runtime, tokenizer,
manifest, monitor script, prompt и B1. Перед стартом и после завершения
проверяется, что артефакты не изменились; изменение переводит run в aborted и
блокирует следующие запуски. Это обнаруживает замену, но не устраняет
фундаментальный TOCTOU между проверкой и открытием файла самим llama.cpp.
Полная защита потребовала бы immutable staging или передачи уже проверенных
file descriptors; для split GGUF и внешнего runtime это отдельное ограничение.

## Operational monitoring

`run_experiment.py` запускает `monitor_macos.sh` с фиксированным окружением:

```text
PATH=/usr/bin:/bin:/usr/sbin:/sbin
LANG=C
LC_ALL=C
TZ=UTC
```

Monitor использует абсолютные системные пути (`/bin/ps`, `/usr/sbin/sysctl`,
`/bin/date`, `/usr/bin/sed`, `/usr/bin/tr`, `/bin/sleep`, `/usr/bin/dirname`).
Fake `ps`/`sysctl` в PATH не влияет на production monitor. Runner передаёт
ожидаемую identity процесса (`lstart`, owner, pgid), и monitor завершает работу
с ошибкой при PID reuse/identity mismatch.

Controller проверяет:

- grace period для временно недоступной метрики;
- freshness последней sample и timestamp;
- RSS/swap/pressure thresholds;
- отсутствие keepalive-зависания;
- финальный drain всех samples после завершения llama-cli;
- exit code monitor.

Monitor failure, отсутствие последней валидной sample или violation перед
завершением процесса всегда исключают success.

## Cleanup и B3

После остановки проверяются:

- `stop_outcome["exited"]`;
- остаток процессов группы llama-cli;
- завершение monitor process group;
- отсутствие дочерних процессов.

B3 создаётся только при подтверждённом cleanup. При unconfirmed cleanup:

```text
status = aborted
experiment_status = failed_aborted
requires_reboot = true
B3 не имитирует нормальный snapshot
block state / emergency marker обязательны
```

Остановка: SIGINT → SIGTERM → SIGKILL с ожиданием.

## Метрики и safety limits

- A RSS < 4 GB;
- B RSS < 9 GB;
- B 8192: B4096 RSS < 8 GB;
- B2 vs B1 swap delta ≤ 512 MB;
- swap growth during run > 512 MB → stop;
- free swap < 512 MB → stop;
- B3 absolute swap delta ≤ 256 MB;
- post-stop swap growth ≤ 64 MB / 5 s;
- CLI prefill / server TTFT ≤ 30 s;
- no response > 120 s;
- `rss_peak_bytes` — `/usr/bin/time -l` для CLI;
- `rss_peak_source="time -l"`, `rss_scope="cli_process"`;
- raw swap B1/B2/B3 должны быть конечными и неотрицательными;
- derived swap пересчитывается из raw.

Пороги не ослаблены.

## JSON Schema и результаты

`config/measurement_schema.json` — полноценная JSON Schema:

- `additionalProperties=false`;
- все 74 поля в `required`;
- type/nullable/enum/minimum/maximum;
- nested `model_files` structure;
- `allOf` cross-field условия для run_id ↔ model/revision/context/prompt/
  experiment_type/model_files/model_file_sha256.

Все Gate-функции (`gate_a`, `gate_a8192`, `gate_b`, `gate_b8192`) вызывают
полный `validate_result_row` для каждой входной строки. Публичные Gate-функции
не принимают synthetic registry: registry загружается из fixed state, а
`passed=true` требует reserve+seal+publish и проверки result.json/runs.jsonl.
Gate не может вернуть `passed=true`, если Python validator отвергает строку
или публикация неполна. Дополнительные run IDs не принимаются как
доказательство.

`validate_result_row` дополнительно проверяет safety-инварианты:

- completed/aborted run_id принадлежит фиксированному A/B набору;
- model_id/revision/SHA-256 соответствуют роли;
- context_size и prompt_id соответствуют стадии;
- `model_files` точно совпадает с ожидаемыми именами/размерами/SHA-256,
  а `model_file_sha256` совпадает с их объединением;
- b2_id и b3_id различны, а все B2/B3 snapshot IDs уникальны в наборе;
- completed success требует B3 restored;
- CLI success не содержит server TTFT;
- server/bench timing не смешивается с CLI;
- raw swap неотрицателен, derived совпадает;
- `comparison_valid` и `comparison_reason` согласованы;
- timestamps парсятся как timezone-aware datetime и упорядочены;
- `stop_reason`, `requires_reboot`, `experiment_status` согласованы.

`append_jsonl` использует flock, fsync, отклоняет duplicate run_id, duplicate
B2/B3 snapshot IDs (включая повторное использование ID между B2 и B3),
b2_id==b3_id, partial и contradictory rows. `result.json` создаётся до append
JSONL; успешная публикация дополнительно фиксируется registry-записью
`publish`.

Порядок публикации: результат формируется, затем создаётся registry seal с
`row_fingerprint(result)`, затем `result.json`, затем строка `runs.jsonl`, и
только после успешной проверки обоих файлов добавляется registry-запись
`publish` с hashes. Gate/summary требуют `publish`; `recover_publish.py`
позволяет явно завершить публикацию sealed-результата после сбоя, проверяя
result.json/JSONL и не удаляя seal. `result.json` и `runs.jsonl` остаются двумя
файлами; multi-file atomicity не заявлена.

`summarize_results.py` использует тот же строгий validator. Extra run IDs,
safety-invalid success, duplicate run IDs и противоречивые rows не входят в
success count. B/B8192 rows не считаются success без успешных A/A8192
prerequisites; incomplete A dataset инвалидирует зависимые B rows.

## TTFT

`measure_ttft.py`:

- считает SHA-256 фактически отправленного prompt и сверяет с
  `--prompt-sha256` до запроса;
- разрешает только localhost;
- имеет общий `--deadline-seconds`; SSE читается worker-потоком через очередь,
  а consumer ждёт не дольше общего deadline. Один медленный recv/байт не
  сбрасывает бюджет; watchdog дополнительно закрывает соединение. Slow-trickle
  сервер с одним байтом каждые 0.4 s при deadline 1.0 s завершается около 1 s;
- ограничивает размер одной SSE-строки (1 MiB) и общий объём потока (16 MiB);
- не считает токеном пустой chunk/service event/`[DONE]`/malformed JSON;
- timeout до первого токена, timeout после первого токена, stream limit и
  connection failure имеют разные причины;
- не выставляет success при потере обязательной части результата.

## Запуск offline-проверок

```bash
cd ~/work/AICourse/gemini-task26
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
./demo.sh
```

`demo.sh` не запускает LLM. Он показывает context overflow, tokenizer NOT RUN,
B2/B3, Gate A и comparison_valid. Ожидаемый результат текущего набора:
**220 tests, OK**.

## Ограничения

- Runtime и модели скачаны в `quarantine/`; `llama-tokenize` и ручной
  `llama-cli` на Qwen2.5-1.5B проверены. Production runner с реальным runtime
  ещё не запускался и остаётся BLOCKED.
- Qwen2.5-7B на этой машине (16 GB, высокий исходный swap) безопасно не
  загрузилась: попытка остановлена из-за роста swap. Это не доказывает, что 7B
  не запустится после reboot или в других условиях; для практического 7B нужна
  машина с большим объёмом RAM или меньшая квантизация.
- Context sweep остановлен на 2048 защитным контроллером (`low_free_pages`);
  4096/8192/16384 не проверялись. Предыдущий короткий запуск 1.5B при 2048 был
  успешным; максимальная граница контекста не установлена.
- Качество ответов 1.5B ограничено: были фактические ошибки (VRAM названа
  non-volatile) и неполный ответ на сложный QA-запрос из-за лимита генерации.
- У ручного запуска 1.5B есть peak RSS в `/usr/bin/time -l`, но нет
  непрерывных memory samples; JSONL samples сохранены для 7B и context sweep.
- Успешные ручные запуски не означают готовность production runner; registry и
  publication state не создавались.
- `TRUSTED_RUNTIME_BINARY_SHA256` и `TRUSTED_MONITOR_SCRIPT_SHA256` в коде
  пока `null`, production runner fail-closed.
- `TRUSTED_TOKENIZER_BINARY_SHA256` закреплён за проверенным
  `llama-b13044/llama-tokenize`; TOCTOU между проверкой hash и exec (TOK-02)
  остаётся нерешённым.
- `TRUSTED_PYTHON_SHA256` в wrapper пуст; production wrapper fail-closed до
  подготовки проверенного интерпретатора.
- `run_registry` защищает от ручной подмены JSONL в обычном workflow, но не
  является криптографическим доказательством против владельца машины: он может
  переписать registry и state вместе.
- Полный rollback state (F-01), path replacement (F-02), orphan после SIGKILL
  (F-03) и TOCTOU (F-08) остаются остаточными ограничениями. Для учебного
  single-user запуска их нужно принять и документировать; после аварийного
  завершения — reboot, ручная проверка процессов, `scripts/recover_state.py`
  только для stale previous-boot markers.
- Tokenizer manifest должен быть подготовлен и проверен отдельно.
- State нужно инициализировать явно.
- Полный откат всех state-файлов к старой согласованной копии неотличим без
  внешнего доверенного монотонного хранилища.
- SIGKILL supervisor оставляет `run_in_progress` и блокирует следующий запуск,
  но не гарантирует уничтожение уже осиротевшего llama-cli.
- TOCTOU между проверкой артефакта и его открытием runtime полностью не
  устранён; identity-проверки лишь обнаруживают замену и переводят run в abort.
- Локальный владелец машины может изменить код/state/trust anchor; абсолютной
  tamper protection нет.
- Intel CPU-only; Qwen2.5-7B в фактическом состоянии системы безопасно не
  загрузилась.
- b13044 — prerelease.
- Split GGUF B требует обе части.
- Ручные результаты 1.5B/7B и context sweep уже получены и сохранены в
  `results/`; production runner по-прежнему требует отдельного разрешения,
  anchors, `runtime/bin/python3` и исправления несовместимости `-no-cnv`.

## Итоговый вывод

Qwen2.5-1.5B Q4_K_M — практичный локальный вариант для этого Intel Mac:
27–31 tok/s генерации, 77–94 tok/s prompt processing, ~1.93 GB peak RSS,
короткий ответ около 5.5 s. Context 2048 подтверждён коротким ручным запуском,
но максимальная граница контекста не установлена.

Qwen2.5-7B Q4_K_M в фактическом состоянии системы (16 GB RAM, высокий swap)
безопасно не загрузилась. Это не доказательство невозможности запуска после
reboot, но для практического 7B нужен больший запас RAM или меньшая
квантизация.

Production runner не готов: anchors не заполнены, `runtime/bin/python3`
отсутствует, а `-no-cnv` несовместим с `llama-cli` b13044. Ручные запуски
выполнены отдельно и не означают production readiness.
