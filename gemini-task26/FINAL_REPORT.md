# День 26 — итоговый отчёт

Статус проекта: **DAY 26 DOCUMENTATION FINALIZED — READY FOR REVIEW**

Дата экспериментов: 2026-12-08. Все числа ниже взяты из сохранённых JSON/логов
в `results/`; оценочные значения помечены отдельно.

## 1. Оборудование и среда

- MacBook Pro 13″ 2020 (MacBookPro16,2).
- Intel Core i5-1038NG7, 4 physical / 8 logical cores.
- 16 GiB RAM.
- macOS 15.4.1, x86_64.
- CPU-only llama.cpp b13044; `-ngl 0`.
- Runtime: `runtime/llama-b13044-bin-macos-x64/llama-cli`
  (`66c7f7e3…f990f9cc`), `llama-tokenize` (`1df3bd47…99c9ea`).

## 2. Артефакты и целостность

| Артефакт | SHA-256 | Размер |
|---|---|---:|
| Model A, Qwen2.5-1.5B Q4_K_M | `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e` | 1 117 320 736 B |
| Model B part 1 | `dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db` | 3 993 201 344 B |
| Model B part 2 | `539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a` | 689 872 288 B |
| Runtime archive | `bef794b46fae583bc03850846665adabe8a7befb453497bfa077f4688c1b0dce` | 12 806 044 B |
| `llama-cli` | `66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc` | 20 744 B |
| `llama-tokenize` | `1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea` | 40 704 B |

Split-GGUF для 7B корректен: `split.count = 2`, part 1 `split.no = 0`,
part 2 `split.no = 1`, суммарно 339 тензоров (280 + 59).

Quarantine не изменялся. Production anchors не заполнялись.

## 3. Qwen2.5-1.5B — успешный ручной запуск

Использован прямой ручной запуск проверенного `llama-cli`, а не production
runner. Параметры: `-c 2048`, `-n 320`, `-t 4`, `-b 128`, `--seed 42`,
`--temp 0`, `--top-p 1.0`, `--single-turn`, `-ngl 0`.

### 3.1. Измерения по трём запросам

| Run | Prompt | Prompt tokens | Generated tokens | Prompt tok/s | Gen tok/s | Load time (derived) | Gen time (derived) | Wall time | Peak RSS | Exit |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | What is a local language model? Explain briefly. | 39 | ≈90 (proxy) | 83.9 | 30.3 | 2.09 s | 2.97 s | 5.53 s | 1.797 GiB | 0 |
| 2 | RAM vs VRAM, three examples | 50 | 320 (hit `-n`) | 93.8 | 27.3 | 2.05 s | 11.72 s | 14.31 s | 1.798 GiB | 0 |
| 3 | QA strategy for invoice REST API | 69 | 320 (hit `-n`) | 77.3 | 28.2 | 1.84 s | 11.35 s | 14.08 s | 1.800 GiB | 0 |

Пояснения:

- Prompt tokens измерены для ChatML prompt, отрендеренного из GGUF chat
  template и посчитанного закреплённым `llama-tokenize`.
- Runs 2 и 3 упёрлись в `-n 320`, поэтому generated tokens = 320.
- Run 1 остановился раньше; его generated count — proxy по повторной
  токенизации видимого ответа, а не счётчик, напечатанный `llama-cli`.
- Load time и generation time — производные от wall time и t/s; `llama-cli`
  этого build не печатает их напрямую.
- Peak RSS — `maximum resident set size` из `/usr/bin/time -l`.

### 3.2. Качество ответов

Качество ограничено, и это не скрывается:

- Run 1 дал фактически слабое определение: спутал «локальную» модель с моделью
  для конкретного языка/диалекта.
- Run 2 содержал фактическую ошибку: VRAM названа **non-volatile**.
- Run 3 дал структурированное начало QA-стратегии, но оборвался на 320
  токенах, не дойдя до boundary cases и data integrity checks.
- Ответы 2 и 3 неполные из-за лимита генерации, а не из-за ошибки runtime.

Полные ответы: `results/manual_qwen2.5-1.5b_2026-12-08/answer_1.txt`,
`answer_2.txt`, `answer_3.txt`.

## 4. Qwen2.5-7B — проверка границы памяти

Единственная разрешённая попытка. Параметры: `-c 1024`, `-n 64`, `-t 4`,
`-b 64`, `--seed 42`, `--temp 0`, timeout 300 s, `-ngl 0`.

| Показатель | Значение |
|---|---|
| Model size | 4 683 073 632 B (4.36 GiB) |
| Split-GGUF | корректен, 2 части |
| Загрузка | безопасно не завершена |
| Wall time до остановки | 3.15 s |
| Exit code | -9 (SIGKILL контроллером) |
| Причина | `swap_growth` |
| Swap growth | +635.75 MB |
| Peak RSS | не измерен |
| Prompt/generated tokens | N/A |
| Generation | не началась |
| Статус | `NOT SAFELY LOADED` |

Это результат в фактическом состоянии системы во время эксперимента. Не
утверждается, что 7B гарантированно не запустится после reboot или в других
условиях.

## 5. Context sweep для Qwen2.5-1.5B

Статус: `CONTEXT BOUNDARY REACHED — SAFE STOP`. Планировались 2048, 4096,
8192, 16384. Запущен только 2048.

| Context | Prompt tokens | Peak RAM | Swap growth | Prompt tok/s | Generation tok/s | Результат |
|---:|---:|---:|---:|---:|---:|---|
| 2048 (sweep) | 1781 | не измерен | 0 MB | N/A | N/A | Остановлен через 1.578 s, `low_free_pages` |
| 4096 | 3780 | — | — | — | — | Не запускался |
| 8192 | 7855 | — | — | — | — | Не запускался |
| 16384 | 15942 | — | — | — | — | Не запускался |

Во время остановки 2048:

- free pages: примерно 86 461 → 3 892;
- swap growth: 0 MB;
- pressure level: 1;
- генерация не началась;
- peak RSS не измерен.

Предыдущий короткий ручной запуск 1.5B при context 2048 был успешным. Неудача
sweep не является доказательством непригодности context 2048. Максимальная
граница контекста не установлена; 4096–16384 остаются непроверенными.

## 6. Сравнение моделей

| Показатель | Qwen 1.5B | Qwen 7B |
|---|---|---|
| Размер модели | 1.04 GiB | 4.36 GiB |
| Загрузка | Успешна | Безопасно не завершена |
| Генерация | 27–31 tok/s | Не началась |
| Peak RSS | ~1.93 GB | Не измерен |
| Swap growth | Без заметного роста | +635.75 MB |
| Практический вывод | Подходит | Не подходит в условиях эксперимента |

## 7. Память и стабильность

- 1.5B: peak RSS ~1.93 GB; swap заметно не рос; три запуска завершились
  успешно.
- 7B: попытка остановлена при росте swap на 635.75 MB; free pages падали,
  модель не загрузилась.
- Context sweep 2048: swap не рос, но free pages резко упали ниже защитного
  порога; сработал memory guard.
- Система начинала эксперименты с высоким swap (после 7B ~12–13 GB used).
  Это не считается чистым benchmark-состоянием.

## 8. Production runner

Production runner **остаётся BLOCKED**:

- `TRUSTED_RUNTIME_BINARY_SHA256 = None`;
- `TRUSTED_MONITOR_SCRIPT_SHA256 = None`;
- `TRUSTED_PYTHON_SHA256 = ""`;
- отсутствует `runtime/bin/python3`;
- `run_experiment.py` передаёт `-no-cnv`, который `llama-cli` b13044 отвергает.

Успешные ручные запуски не означают готовность production runner. Registry и
publication state не создавались.

## 9. Ограничения

- Ручные запуски выполнены вне production runner.
- 7B не загрузилась в фактическом состоянии системы; это не доказательство
  невозможности запуска в других условиях.
- Context sweep остановлен защитным контроллером; максимальная граница
  контекста не установлена.
- Для остановленных запусков часть метрик отсутствует и не подменяется
  оценками.
- У ручного запуска 1.5B сохранены `/usr/bin/time -l` peak RSS и time-файлы, но
  нет непрерывных memory samples; JSONL memory samples есть у 7B и context
  sweep.
- Качество ответов 1.5B ограничено: есть фактические ошибки и обрывы на лимите
  генерации.
- TOK-02/TOK-03, A-01/A-03, F-03/F-08 и другие остаточные findings не
  исправлялись.
- Production anchors не заполнены.

## 10. Итоговая оценка оборудования

Qwen2.5-1.5B Q4_K_M на этом Intel Mac работает комфортно: 27–31 tok/s
генерации, 77–94 tok/s обработки prompt, ~1.93 GB peak RSS, короткий ответ
около 5.5 s, ответ на 320 токенов около 14 s. Для локального использования и
небольших экспериментов это практичный вариант при context 2048.

Qwen2.5-7B Q4_K_M в фактическом состоянии системы безопасно не загрузилась.
Для 7B нужен больший запас RAM или меньшая квантизация; 16 GB с высоким swap
оказалось недостаточно.

Context 2048 подтверждён предыдущим коротким запуском 1.5B, но sweep не
установил максимальную границу. Для продолжения нужен чистый reboot/низкий
swap и отдельное разрешение.

## 11. Ссылки на результаты

- `results/manual_qwen2.5-1.5b_2026-12-08/`
  - `measurements.json`, `report.md`, `answer_*.txt`, `run_*.metrics.json`
- `results/manual_qwen2.5-7b_2026-12-08/`
  - `summary.json`, `report.md`, `run_1.metrics.json`, `run_1.memory_samples.jsonl`
- `results/context_sweep_2026-12-08/`
  - `summary.json`, `report.md`, `prompt_counts.json`, `prompts/`,
    `run_2048.*`
- `RUNTIME_VERIFICATION.md` — runtime hashes и ограничения production runner.
