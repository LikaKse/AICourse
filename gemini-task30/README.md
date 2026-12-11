# Day30 — Hybrid Local + Cloud LLM Router

Приложение на Python, которое само решает, отвечать локальной моделью или
делать fallback в облако. Решение принимает **код** (`policy.py` + `router.py`),
а не системный промпт.

## 1. Что уже используется

- **Локальная модель:** `Qwen2.5-0.5B-Instruct Q4_K_M`
  (`../gemini-task27/models/qwen2.5-0.5b/qwen2.5-0.5b-instruct-q4_k_m.gguf`).
- **Локальный runtime:** `llama-server` из существующего
  `../gemini-task26/runtime/llama-b13044-bin-macos-x64/`.
- Новая модель не скачивается.
- **Облако:** OpenAI-совместимый proxy (`server.py`), по умолчанию
  `deepseek-chat`; реальный ключ в этом окружении отсутствует. Поэтому
  реальные облачные вызовы не выполнялись; routing-демонстрация облака —
  явно помеченный mock.

## 2. Архитектура

```
client.py                         # CLI, 20 запросов, CSV
  -> router.py                    # программная маршрутизация
       -> policy.py               # private-паттерны, сложность, проверка ответа
       -> local_provider.py       # llama-server localhost
       -> cloud_provider.py       # HTTP только к proxy, без API-ключа
            -> server.py          # proxy: единственное место с CLOUD_API_KEY
                 -> cloud API     # реальный вызов только при наличии ключа
metrics.py                        # counts, privacy, стоимость
config.py                         # не-секретные настройки клиента
```

Подробнее: `architecture.md`.

## 3. Маршрутизация

1. `policy.classify()`:
   - explicit `private=True` или простые паттерны (email, телефон, ИНН,
     «пароль», API-key-like) → `private`;
   - длина, ключевые слова анализа, количество подзадач → `complex` /
     `long_context`;
   - иначе `simple`.
2. Router всегда сначала вызывает локальную модель.
3. `policy.validate_local_answer()` проверяет:
   - непустой ответ;
   - нет явной ошибки/отказа;
   - минимальную длину относительно запроса;
   - требуемый формат (JSON/list/code/table), если задан.
   Это **техническая пригодность**, не фактическая истинность.
4. Private: cloud не вызывается никогда, даже если локальный ответ плохой
   или локальный провайдер упал.
5. Simple/complex: если локальный ответ не прошёл проверку и режим ONLINE,
   выполняется cloud fallback. Если облако недоступно — сохраняется локальный
   ответ и причина fallback failure.
6. OFFLINE: cloud не вызывается; интерфейс показывает `OFFLINE`; при
   недоступной локальной модели возвращается понятная ошибка.

## 4. Безопасность

- `CLOUD_API_KEY` читается **только** `server.py` из его окружения/.env.
- Клиент (`client.py`, `cloud_provider.py`, `config.py`) не содержит ключа и
  не обращается к облачному API напрямую.
- Private-запрос блокируется router-ом до cloud provider; proxy также
  возвращает 403 на `private=true` до чтения ключа/сети.
- Ключ не выводится в логи/ответы; upstream error редактируется.
- `.env` в `.gitignore`; `.env.example` содержит только placeholder-имена.
- Тесты: `tests/test_security.py`, `tests/test_router.py`,
  `tests/test_proxy_integration.py`.

## 5. Установка и запуск

```bash
cd ~/work/AICourse/gemini-task30
python3 -m venv .venv
.venv/bin/python -m unittest discover -s tests -t .
```

Зависимостей вне стандартной библиотеки нет (`requirements.txt` пустой по
существу). Для локального запуска нужен существующий `llama-server` и GGUF;
пути можно переопределить в `.env` (см. `.env.example`).

### Реальная локальная демонстрация (20 запросов, OFFLINE)

```bash
.venv/bin/python client.py --demo --offline --csv routing_results.csv
```

Это реальный локальный прогон без облака. Он создаёт `routing_results.csv` и
`routing_results.metrics.json`.

### Mock routing demo (fallback/private/online)

```bash
.venv/bin/python client.py --demo --mock --csv routing_results_mock.csv
```

Mock-результаты явно помечаются; это **не** реальные облачные ответы.

### Mock cloud proxy (архитектурная проверка)

```bash
.venv/bin/python server.py --mock --port 18081
# в другом терминале:
.venv/bin/python client.py --demo --csv runtime/proxy_demo.csv
```

Этот режим проверяет HTTP-часть proxy. Если все локальные ответы проходят
проверку, cloud не вызывается; для fallback-сценария используйте `--mock`
(см. выше), а proxy отдельно проверяется `tests/test_proxy_integration.py`.

## 6. Реальный облачный провайдер

1. Создайте `.env` в `gemini-task30/` (не коммитится):

```text
CLOUD_API_KEY=ваш_ключ
CLOUD_API_BASE=https://api.deepseek.com/v1
CLOUD_MODEL=deepseek-chat
```

2. Запустите proxy:

```bash
.venv/bin/python server.py --port 18081
```

3. Запустите клиент без `--offline`/`--mock`. Клиент видит только
   `CLOUD_PROXY_URL`; ключ остаётся в серверном процессе.
4. Проверьте `/health` и один запрос вручную. Не коммитьте `.env`.

В текущем окружении ключа нет, поэтому реальные cloud-результаты не
заявляются.

## 7. Offline-тест

`--offline` программно отключает cloud (и `config.network_available()`
проверяет сеть отдельно). Тест проверяет:
- local provider продолжает отвечать;
- cloud provider не вызывается;
- mode = `OFFLINE`;
- private остаётся локальным;
- ошибки локального провайдера возвращаются понятно.

Для проверки реального физического отключения сети: отключите Wi-Fi/Ethernet,
запустите `client.py --demo --offline` (или без `--offline`, но proxy
недоступен) и убедитесь, что cloud не вызывается, а локальные ответы
сохраняются. Не используйте реальные приватные данные в демо.

## 8. Результаты

См. `report.md`, `VIDEO_SCRIPT.md` и `routing_results.csv`:

- 20 реальных локальных offline-запросов: **20/20 local**, 0 cloud,
  `privacy_kept=20`; 5 private.
- Mock routing demo: 14 local / 6 cloud (mock), 13/20 не покинули устройство;
  это только проверка логики.
- Cloud API в этом окружении не настроен; реальные cloud numbers = 0.

## 9. Ограничения

- 20 запросов — демонстрационный набор, не статистический benchmark.
- `validate_local_answer` проверяет пригодность, не факты.
- Локальная модель может отвечать неточно; это не оценивается как quality
  benchmark.
- Стоимость — ориентировочная, по настраиваемым ценам; не счёт провайдера.
- Реальный cloud fallback требует ключа и запущенного proxy; сейчас не
  проверялся.
- Peak RSS/токены в этом приложении не измеряются как отдельный benchmark;
  используются только usage от провайдера.
