# Day 27 — демонстрация локальной LLM в консоли

Главный сценарий — **CLI backend**: приложение само запускает `llama-cli` с
локальной Qwen2.5-0.5B. Server backend показан в конце как дополнительный
режим.

Все команды выполняются из каталога проекта:

```bash
cd ~/work/AICourse/gemini-task27
```

> Qwen2.5-0.5B — маленькая модель. Ответы могут быть неточными, странными или
> обрываться на лимите токенов, особенно на русском языке. Демонстрация
> показывает запуск и потоковую выдачу, а не качество модели.

## 0. Проверка окружения (без запуска модели)

```bash
date -u
sysctl vm.swapusage
memory_pressure | tail -1
pgrep -x llama-cli || echo "no llama-cli"
pgrep -x llama-server || echo "no llama-server"
df -h .
```

Убедитесь, что нет активных `llama-*` процессов и swap не растёт. Не закрывайте
чужие приложения и не убивайте процессы.

## 1. Offline-проверки

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t . -v
```

Ожидается:

```text
Ran 78 tests
OK
```

Короткая проверка одной командой:

```bash
./demo.sh
```

Ожидается:

```text
Day 27 offline demo passed; no model was started.
```

## 2. Проверка модели и runtime

```bash
python3 -B main.py --preflight-only --require-tokenizer
```

Ожидается:

```text
[preflight] model: OK (...qwen2.5-0.5b-instruct-q4_k_m.gguf)
[preflight] llama-cli: OK (...llama-b13044-bin-macos-x64/llama-cli)
[preflight] llama-tokenize: OK (...llama-b13044-bin-macos-x64/llama-tokenize)
```

Preflight только читает и хэширует файлы; inference не запускается.

## 3. Запуск интерактивной консоли (CLI backend)

```bash
python3 -B main.py --allow-model-run --backend cli \
  --context-size 1024 --threads 2 --batch-size 64 \
  --max-tokens 48 --timeout 30
```

Приложение печатает:

```text
Interactive mode. Commands: /exit, /quit. Ctrl+C cancels generation.
>
```

### Вопрос 1

```text
> Что такое локальная языковая модель? Ответь одним предложением.
```

Ожидаемое поведение:

- `[model] Loading model...`, затем `[model] Streaming output...`;
- текст ответа появляется постепенно, до окончания генерации;
- в конце — `[done] wall=... exit=0` и строка метрик.

Пример реального результата:

```text
Локальная языковая модель - это специализированный алгоритм или модель, которая
обучается на данных конкретного языка, чтобы предсказывать или обрабатывать
текстовые сообщения в

[done] wall=2.59s exit=0
[metrics] prompt_tokens=49 generated_tokens=48 prompt=128.2 t/s generation=37.5 t/s
```

Ответ обрывается на 48 токенах — это ожидаемый лимит демонстрации, а не ошибка.

### Вопрос 2 (после завершения первого)

```text
> Назови два преимущества локальных языковых моделей. Ответь кратко.
```

Второй запрос принимается только после `[done]` первого. Ответ снова печатается
потоково и завершается `[done]` и `[metrics]`.

### Отмена генерации через Ctrl+C

Задайте третий запрос:

```text
> Расскажи, что такое машинное обучение.
```

Когда появится `[model] Streaming output...` и первые слова ответа, нажмите
**Ctrl+C**. Ожидается:

```text
[cancelled]
>
```

Приложение остаётся работоспособным: можно ввести новый запрос. Процесс
`llama-cli` при этом завершается, второй генерации параллельно не запускается.

### Выход

```text
> /exit
```

или

```text
> /quit
```

Приложение завершается с кодом 0. Проверить, что процесс модели не остался:

```bash
pgrep -x llama-cli || echo "no llama-cli"
```

## 4. Один запрос без интерактива (вариант для видео)

```bash
python3 -B main.py "Что такое локальная языковая модель? Ответь одним предложением." \
  --allow-model-run --backend cli \
  --context-size 1024 --threads 2 --batch-size 64 \
  --max-tokens 48 --timeout 30
```

Ожидаются потоковый ответ, `[done]` и `[metrics]`.

## 5. Дополнительный режим: server backend

Server backend не запускает вторую модель: он подключается к уже работающему
`llama-server`. В отдельном терминале:

```bash
cd ~/work/AICourse/gemini-task26/runtime/llama-b13044-bin-macos-x64
./llama-server \
  -m ../../gemini-task27/models/qwen2.5-0.5b/qwen2.5-0.5b-instruct-q4_k_m.gguf \
  -c 2048 -t 4 -b 256 -ub 128 -ngl 0 \
  --host 127.0.0.1 --port 8081
```

Во втором терминале:

```bash
cd ~/work/AICourse/gemini-task27
python3 -B main.py --backend server \
  --server-url http://127.0.0.1:8081 --preflight-only
python3 -B main.py "Что такое локальная языковая модель?" \
  --allow-model-run --backend server \
  --server-url http://127.0.0.1:8081 --max-tokens 32 --timeout 30
```

После демонстрации остановите сервер и убедитесь, что процессов не осталось:

```bash
pgrep -x llama-server || echo "no llama-server"
```

## 6. Реальные метрики для показа

CLI backend, один запрос (c=1024, t=2, b=64, max=48):

| Метрика | Значение |
|---|---|
| Wall time | 2.49 s |
| Prompt tokens | 49 |
| Prompt rate | 132.15 tok/s |
| Generated tokens | 48 (лимит) |
| Generation rate | 39.74 tok/s |
| Peak RSS | ~590 MiB |
| Swap | не вырос |

Интерактивная сессия: два ответа за 2.59 s и 2.53 s; 37.5 и 39.1 tok/s;
пик RSS ~592 MiB; Ctrl+C и `/exit` отработали корректно.

## 7. Ограничения, которые стоит проговорить

- Модель 0.5B, качество ограничено; на русском языке особенно.
- Ответы обрезаются на `--max-tokens`.
- Одновременно выполняется один запрос.
- Server backend требует отдельного `llama-server`.
- Day 26, runtime и модель не изменяются.
