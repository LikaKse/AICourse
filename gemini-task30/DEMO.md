# Демонстрация Day30

## 1. Подготовка

```bash
cd ~/work/AICourse/gemini-task30
python3 -m venv .venv
.venv/bin/python -m unittest discover -s tests -t .
```

Используется существующая модель Qwen2.5-0.5B Q4_K_M и `llama-server` из
предыдущих заданий; ничего не скачивается.

## 2. Реальный локальный прогон 20 запросов (OFFLINE)

```bash
.venv/bin/python client.py --demo --offline --csv routing_results.csv
```

Ожидаемо:
- 20 запросов, 6 simple, 6 complex, 5 private, 3 long_context;
- `mode=OFFLINE`;
- cloud не вызывается;
- private остаётся локальным;
- создаются `routing_results.csv` и `routing_results.metrics.json`.

Проверка CSV:

```bash
head -5 routing_results.csv
cat routing_results.metrics.json
```

## 3. Mock routing demo (ONLINE, fallback)

```bash
.venv/bin/python client.py --demo --mock --csv routing_results_mock.csv
```

Здесь local/cloud — **mock providers**. Демонстрируются:
- успешный local;
- fallback при коротком/невалидном local;
- private без cloud;
- online/offline logic.

Это не реальные облачные ответы. Файл `routing_results_mock.csv` отдельный и
в `.gitignore`.

## 4. Offline-сценарий

```bash
.venv/bin/python client.py --demo --offline --csv runtime/offline.csv
```

Проверить:
- все строки `mode=OFFLINE`;
- `cloud_attempted=false`;
- `privacy_protected=true` для P01–P05;
- `final_provider=local`.

Дополнительно можно физически отключить сеть: cloud не будет вызван, локальные
ответы сохранятся. Не используйте реальные приватные данные.

## 5. Реальный cloud (при наличии ключа)

Создать `.env` (не коммитить):

```
CLOUD_API_KEY=...
CLOUD_API_BASE=https://api.deepseek.com/v1
CLOUD_MODEL=deepseek-chat
```

Запустить proxy:

```bash
.venv/bin/python server.py --port 18081
```

В другом терминале:

```bash
.venv/bin/python client.py --demo --csv routing_results_online.csv
```

Клиент общается только с `CLOUD_PROXY_URL`; ключ остаётся на сервере.
Без ключа proxy возвращает 503, а router сохраняет локальный ответ.

## 6. Видео

Сценарий на 3–5 минут: `VIDEO_SCRIPT.md`. Видео не записано.

## 7. Проверки безопасности

```bash
.venv/bin/python -m unittest -v tests.test_security
.venv/bin/python -m unittest -v tests.test_proxy_integration
```

Ожидается: private → 403 на proxy; без ключа → 503; ключ не появляется в
клиентских ответах/логах.
