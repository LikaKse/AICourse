# Day30 — сценарий демонстрационного видео (3–5 минут)

**Язык:** русский. **Ориентир:** 4:30. **Статус:** сценарий подготовлен; видео не записано.

## 0:00–0:25 — Вступление

На экране: заголовок `Day30 — Hybrid Local + Cloud Router`, файл `README.md`.

Сказать:
> «Приложение автоматически выбирает локальную или облачную модель. Решение
> принимает Python-код, а не системный промпт. Локальная модель — Qwen 0.5B Q4,
> облако — через серверный proxy. Реальный облачный ключ в этом окружении
> отсутствует, поэтому cloud-часть показана на mock и честно помечена.»

## 0:25–0:55 — Архитектура

На экране: `architecture.md` (схема).

Сказать:
> «Клиент не знает API-ключ. Он обращается только к router. Router сначала
> вызывает local llama-server, проверяет ответ, и только при необходимости —
> cloud provider. Cloud provider ходит только в server.py; ключ читается
> исключительно на сервере.»

Показать файлы:
```bash
ls client.py router.py policy.py local_provider.py cloud_provider.py server.py metrics.py
```

## 0:55–1:35 — Правила маршрутизации и private

На экране: `policy.py` / `router.py` (фрагменты `classify`, `validate_local_answer`, private guard).

Сказать:
> «Private-запросы определяются явным флагом и простыми паттернами: email,
> телефон, ИНН, пароль. Для них cloud запрещён кодом даже при плохом локальном
> ответе. Для остальных: local → техническая проверка → cloud fallback, если
> ответ непустой, не отказ, достаточной длины и нужного формата. Это проверка
> пригодности, а не фактической истинности.»

## 1:35–2:25 — Тесты и реальный offline-прогон

На экране: терминал.

```bash
cd ~/work/AICourse/gemini-task30
.venv/bin/python -m unittest discover -s tests -t .
```

Сказать:
> «29 тестов проходят: local success, fallback, private, offline, cloud
> unavailable, отсутствие ключа, приватность, стоимость и proxy.»

Показать уже готовые результаты:
```bash
head -5 routing_results.csv
cat routing_results.metrics.json
```

Сказать:
> «Реальный локальный прогон: 20 из 20 запросов обслужены локально, 0 cloud
> attempts, все 5 private остались на устройстве. Режим OFFLINE. Это реальные
> локальные ответы, но техническая валидность — не factual correctness.»

## 2:25–3:10 — Mock routing: fallback и private

```bash
.venv/bin/python client.py --demo --mock --csv routing_results_mock.csv
```

Сказать:
> «Это mock-провайдеры, не реальный cloud. Здесь видно 6 переходов в mock
> cloud, 14 локальных финалов; 5 private не уходят в cloud. Отдельно
> подчёркиваю: mock не выдаётся за реальные облачные результаты.»

Показать `routing_results_mock.metrics.json`.

## 3:10–3:50 — Безопасность

На экране: `server.py` (фрагмент `process_cloud`) и `tests/test_security.py`.

```bash
.venv/bin/python -m unittest -v tests.test_security tests.test_proxy_integration
```

Сказать:
> «Private на proxy блокируется до чтения ключа и сети — 403. Без ключа proxy
> возвращает 503, router сохраняет local. Ключ не входит в клиентский ответ,
> CSV или логи. Клиент не обращается к облачному API напрямую.»

## 3:50–4:20 — Ограничения

На экране: `report.md`, раздел «Ограничения».

Сказать:
> «Реальный облачный API не тестировался: ключа нет, поэтому реальные cloud
> cost/latency = 0. Mock проверяет только логику. 20 запросов — демо, не
> benchmark. Local validity — техническая проверка, не факты. Стоимость —
> оценка по настраиваемому тарифу.»

## 4:20–4:45 — Итог

Сказать:
> «Day30 готов к локальной/offline-демонстрации и mock routing. Для полной
> сдачи нужен реальный CLOUD_API_KEY на серверной стороне и один online-прогон;
> архитектуру и ключ в клиент не переносить. Commit/push не выполнялся.»

## Команды для записи (кратко)

```bash
cd ~/work/AICourse/gemini-task30
.venv/bin/python -m unittest discover -s tests -t .
head -5 routing_results.csv
cat routing_results.metrics.json
.venv/bin/python client.py --demo --mock --csv routing_results_mock.csv
.venv/bin/python -m unittest -v tests.test_security tests.test_proxy_integration
```

Не показывать на экране `.env`, ключи, приватные тексты запросов. В CSV уже
только ID и метаданные.
