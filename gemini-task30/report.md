# Day30 — Hybrid Local + Cloud LLM Router: итоговый отчёт

## 1. Итог

Реализовано рабочее Python-приложение:
- локальная модель Qwen2.5-0.5B-Instruct Q4_K_M через существующий
  `llama-server`;
- программный router с private/complexity policy, local-first, проверкой
  ответа и cloud fallback;
- серверный proxy для облака, API-ключ только на сервере;
- metrics/стоимость, 20-запросный demo, offline-сценарий, 29 unit/security
  тестов.

Реальный локальный прогон 20 запросов выполнен; реальный облачный провайдер
**не настроен** (нет `CLOUD_API_KEY`), поэтому облачные результаты не
выдаются за реальные. Cloud-логика проверена на mock providers и proxy.
Новый benchmark не запускался после demo.

## 2. Что создано

```
gemini-task30/
  client.py            # CLI + 20 queries + CSV
  router.py            # routing decision + private guard
  policy.py            # private patterns, complexity, answer validation
  local_provider.py    # llama-server provider + mock
  cloud_provider.py    # proxy client (no key) + mock
  server.py            # cloud proxy, server-only API key
  metrics.py           # counts, privacy, cost
  config.py            # non-secret client config
  demo_queries.py      # 6 simple + 6 complex + 5 private + 3 long
  demo.sh
  tests/               # 29 tests
  README.md
  DEMO.md
  architecture.md
  report.md
  VIDEO_SCRIPT.md
  routing_results.csv
  routing_results.metrics.json
  .env.example
  .gitignore
  requirements.txt
  .venv/               # local, ignored
```

## 3. Локальная модель

- Модель: **Qwen2.5-0.5B-Instruct Q4_K_M**
  (`gemini-task27/models/qwen2.5-0.5b/qwen2.5-0.5b-instruct-q4_k_m.gguf`).
- Runtime: `gemini-task26/runtime/llama-b13044-bin-macos-x64/llama-server`.
- Контекст 1024, 2 потока, max_tokens 160, temperature 0.2.
- Модель уже была на компьютере; ничего не скачивалось.

## 4. Облачная модель

- Интерфейс: OpenAI-compatible proxy (`server.py`).
- Конфигурация по умолчанию: `CLOUD_MODEL=deepseek-chat`,
  `CLOUD_API_BASE=https://api.deepseek.com/v1`.
- `CLOUD_API_KEY` в окружении **отсутствует**; реальные облачные запросы не
  выполнялись.
- Проверена архитектура и mock proxy; реальные cloud results = 0.
- Инструкция подключения ключа — в `README.md`/`DEMO.md`; ключ только на
  сервере.

## 5. Маршрутизация

1. `policy.classify()`:
   - private flag или email/phone/ИНН/password/API-key-like паттерн → private;
   - длина/аналитические ключевые слова/подзадачи → complex/long_context;
   - иначе simple.
2. Router сначала вызывает local provider.
3. `validate_local_answer` проверяет: непустой ответ, нет ошибки/отказа,
   минимальную длину, требуемый формат.
4. Private → local только; cloud блокируется кодом, даже при плохом ответе.
5. Simple/complex: при невалидном local и ONLINE — cloud через proxy; при
   cloud failure сохраняется local.
6. OFFLINE → cloud не вызывается, mode=OFFLINE; при недоступном local —
   понятная ошибка.

Это техническая проверка пригодности, а не гарантия фактической истинности.

## 6. 20 запросов

Набор: 6 simple, 6 complex, 5 private, 3 long_context. CSV не содержит текстов
запросов/ответов; только ID и метаданные.

### Реальный прогон (local, OFFLINE)

| Метрика | Значение |
|---|---:|
| Всего | **20** |
| Local final | **20** |
| Cloud final | **0** |
| Local validity (техническая) | **20/20** |
| Private | **5** |
| Privacy protected | **5** |
| Не покинули устройство | **20/20** |
| Mode | **OFFLINE×20** |
| Cloud attempted | **0** |
| Avg elapsed | **3145.7 ms** |
| Local tokens in/out | **2628 / 1491** |
| All-cloud estimate | **$0.00234966** |
| Actual real cloud cost | **$0.0** |
| Estimated savings | **$0.00234966** |

Файлы: `routing_results.csv`, `routing_results.metrics.json`.

### Mock routing demo (не реальные облачные результаты)

| Метрика | Значение |
|---|---:|
| Всего | 20 |
| Local final | 14 |
| Cloud final | 6 |
| Cloud attempted | 7 |
| Local validity | 13/20 |
| Private / privacy kept | 5 / 13 |
| Mock cloud calls | 7 |
| Avg elapsed (mock) | 0.1 ms |
| Real cloud cost | $0.0 |

Файлы: `routing_results_mock.csv` (ignored), `routing_results_mock.metrics.json`.
Эти значения **не** являются реальным облачным прогоном; они проверяют
routing/fallback/private logic.

## 7. Offline-тест

Реальный `--offline` прогон:
- 20/20 local;
- 0 cloud attempts;
- `mode=OFFLINE` во всех строках;
- 5 private остались локальными;
- cloud provider не вызывался.

Дополнительно: при физическом отключении сети cloud не вызывается; локальные
ответы сохраняются. В тестах offline проверяется через `online=False`.

## 8. Безопасность

- `CLOUD_API_KEY` отсутствует в client/config/cloud_provider.
- Ключ читается только `server.py` из server env/.env.
- Private блокируется router-ом до cloud; proxy возвращает 403 на
  `private=true` до чтения ключа/сети.
- Нет ключа → proxy 503; router сохраняет local.
- Upstream errors редактируют ключ.
- Client CSV/stdout не содержат текстов private-запросов.
- `.env` в `.gitignore`; `.env.example` без секретов.
- 29 тестов: `Ran 29 tests ... OK`.

## 9. Что осталось для полной сдачи

1. Реальный `CLOUD_API_KEY` и запущенный `server.py` для проверки реального
   cloud fallback/цены/latency.
2. Реальный online-прогон 20 запросов (сейчас есть только local offline и
   mock routing).
3. Внешняя проверка качества локальных ответов: `local_valid` — техническая
   проверка, не factual correctness.
4. При необходимости — повторы для стабильности latency/RAM.
5. Подготовить слайды/видео по `DEMO.md` (видео не записано).

## 10. Ограничения

- 20 запросов — демонстрационный набор, не benchmark.
- Нет system-wide RAM/VRAM; приложение не измеряет их.
- Стоимость — оценка по настраиваемым ценам и локальным токенам; не счёт.
- Реальный cloud не проверен; mock не считается реальным.
- Локальная модель может ошибаться; техническая валидация это не ловит.
- Один локальный прогон; нет доверительных интервалов.

## 11. Статус

**Реализация и offline-демонстрация завершены.** Реальный cloud fallback
заблокирован отсутствием API-ключа; это честно зафиксировано. Commit/push не
выполнялись.
