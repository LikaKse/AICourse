# Демонстрация Дня 26 — offline-проверки и ручные запуски

Этот документ описывает, как воспроизвести offline-проверки и как были
получены фактические результаты ручных запусков. Новые запуски моделей для
проверки документации не выполняются.

## 1. Offline tests

```bash
cd ~/work/AICourse/gemini-task26
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
```

Ожидаемый результат текущего набора: **220 tests, OK**. Тесты не запускают
llama.cpp, модели и не обращаются к сети.

```bash
./demo.sh
```

`demo.sh` показывает offline-сценарии: context overflow, tokenizer NOT RUN,
B2/B3, Gate A и comparison_valid. LLM не запускается.

## 2. Успешный ручной запуск Qwen2.5-1.5B

### 2.1. Preflight

```text
model: quarantine/models/model_a/qwen2.5-1.5b-instruct-q4_k_m.gguf
size:  1 117 320 736 bytes
sha256:
  6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e

runtime: runtime/llama-b13044-bin-macos-x64/llama-cli
sha256:
  66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc
arch: x86_64
```

Модель и бинарник — regular files, не symlinks. Production runner не
использовался; запуск прямой, с проверкой hashes и memory guard.

### 2.2. Команда

```bash
runtime/llama-b13044-bin-macos-x64/llama-cli \
  -m quarantine/models/model_a/qwen2.5-1.5b-instruct-q4_k_m.gguf \
  -f prompt.txt \
  -n 320 -c 2048 -t 4 -b 128 \
  --seed 42 --temp 0.0 --top-p 1.0 \
  --no-display-prompt --single-turn --perf --show-timings -ngl 0
```

`-no-cnv` не использовался: этот build `llama-cli` его отвергает. Точный
runner и сохранённые артефакты: `results/manual_qwen2.5-1.5b_2026-12-08/`.

### 2.3. Три запроса

1. `What is a local language model? Explain briefly.`
2. `Explain the difference between RAM and VRAM when running a local language model. Give three practical examples.`
3. `You are a QA engineer. Design a concise test strategy for a REST API that creates invoices. Include positive tests, negative tests, boundary cases, and data integrity checks. Explain why each category matters.`

Полные ответы сохранены в:

```text
results/manual_qwen2.5-1.5b_2026-12-08/answer_1.txt
results/manual_qwen2.5-1.5b_2026-12-08/answer_2.txt
results/manual_qwen2.5-1.5b_2026-12-08/answer_3.txt
```

### 2.4. Фактические показатели

| Run | Prompt tokens | Generated tokens | Prompt tok/s | Gen tok/s | Load time (derived) | Gen time (derived) | Wall time | Peak RSS | Exit |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 39 | ≈90 (proxy) | 83.9 | 30.3 | 2.09 s | 2.97 s | 5.53 s | 1.797 GiB | 0 |
| 2 | 50 | 320 (hit `-n`) | 93.8 | 27.3 | 2.05 s | 11.72 s | 14.31 s | 1.798 GiB | 0 |
| 3 | 69 | 320 (hit `-n`) | 77.3 | 28.2 | 1.84 s | 11.35 s | 14.08 s | 1.800 GiB | 0 |

Пояснения:

- prompt tokens измерены для ChatML prompt, отрендеренного из GGUF chat
  template и посчитанного закреплённым `llama-tokenize`;
- runs 2 и 3 упёрлись в `-n 320`, поэтому generated tokens = 320;
- run 1 остановился раньше; его generated count — proxy по повторной
  токенизации видимого ответа;
- load time и generation time — производные от wall time и t/s, а не
  напечатанные `llama-cli` значения;
- peak RSS — `maximum resident set size` из `/usr/bin/time -l`.

### 2.5. Качество ответов

Качество ограничено:

- Run 1 дал фактически слабое определение, спутав «локальную» модель с моделью
  для конкретного языка/диалекта.
- Run 2 содержал фактическую ошибку: VRAM названа **non-volatile**.
- Run 3 дал структурированное начало QA-стратегии, но оборвался на 320
  токенах, не дойдя до boundary cases и data integrity checks.

Это не скрывается и не исправляется постфактум: ответы сохранены как есть.

## 3. Проверка Qwen2.5-7B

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
| Генерация | не началась |
| Статус | `NOT SAFELY LOADED` |

Это результат в фактическом состоянии системы во время эксперимента. Не
утверждается, что 7B гарантированно не запустится после reboot или в других
условиях. Полные данные: `results/manual_qwen2.5-7b_2026-12-08/`.

## 4. Context sweep

Статус: `CONTEXT BOUNDARY REACHED — SAFE STOP`. Планировались 2048, 4096,
8192, 16384. Запущен только 2048.

| Context | Prompt tokens | Peak RAM | Swap growth | Prompt tok/s | Generation tok/s | Результат |
|---:|---:|---:|---:|---:|---:|---|
| 2048 | 1781 | не измерен | 0 MB | N/A | N/A | Остановлен через 1.578 s, `low_free_pages` |
| 4096 | 3780 | — | — | — | — | Не запускался |
| 8192 | 7855 | — | — | — | — | Не запускался |
| 16384 | 15942 | — | — | — | — | Не запускался |

Free pages на 2048 упали примерно с 86 461 до 3 892; swap не рос; генерация не
началась. Предыдущий короткий запуск 1.5B при context 2048 был успешным, поэтому
этот stop не доказывает непригодность 2048. Максимальная граница контекста не
установлена; 4096–16384 остаются непроверенными.

Полные данные: `results/context_sweep_2026-12-08/`.

## 5. Production runner

Production runner **остаётся BLOCKED**:

- `TRUSTED_RUNTIME_BINARY_SHA256 = None`;
- `TRUSTED_MONITOR_SCRIPT_SHA256 = None`;
- `TRUSTED_PYTHON_SHA256 = ""`;
- отсутствует `runtime/bin/python3`;
- `run_experiment.py` передаёт `-no-cnv`, который `llama-cli` b13044 отвергает.

Успешные ручные запуски не означают готовность production runner. Registry и
publication state не создавались.

## 6. Ограничения

- Ручные запуски выполнены вне production runner.
- 7B не загрузилась в фактическом состоянии системы; это не доказательство
  невозможности запуска в других условиях.
- Context sweep остановлен защитным контроллером; максимум контекста не
  установлен.
- Для остановленных запусков отсутствующие метрики не подменяются оценками.
- Качество ответов 1.5B ограничено; ответы 2 и 3 неполные из-за лимита 320
  токенов.
- TOK-02/TOK-03, A-01/A-03, F-03/F-08 и другие остаточные findings не
  исправлялись.

## 7. Что не делать

- Не запускать `run_llama.sh` без отдельного разрешения.
- Не считать ручные запуски production execution.
- Не утверждать, что 7B гарантированно не запустится на этой машине.
- Не утверждать, что все размеры контекста проверены.
- Не заявлять абсолютную tamper protection от владельца машины.
