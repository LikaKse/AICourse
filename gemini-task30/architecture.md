# Архитектура Day30

```
┌─────────────┐
│  client.py  │  CLI, 20 запросов, CSV, безопасный вывод
└──────┬──────┘
       │ Request
┌──────▼──────────────┐
│     router.py       │  local-first + fallback, private guard
│                     │
│  policy.py          │  private/complexity/answer validation
│  metrics.py         │  counts, privacy, cost
└───┬─────────────┬───┘
    │             │
    │ local       │ cloud (only if non-private, online)
┌───▼──────────┐  ┌▼────────────────┐
│ local_       │  │ cloud_provider.py│
│ provider.py  │  │ (HTTP, no key)   │
│ llama-server │  └───────┬──────────┘
│ localhost    │          │  POST /cloud
└──────────────┘  ┌───────▼──────────┐
                  │    server.py     │  CLOUD_API_KEY only here
                  │   proxy 403 for  │
                  │   private        │
                  └───────┬──────────┘
                          │ HTTPS
                  ┌───────▼──────────┐
                  │  Cloud LLM API   │
                  │ deepseek-chat    │
                  │ (if key exists)  │
                  └──────────────────┘
```

## Поток решения

1. `policy.classify` → private / simple / complex / long_context.
2. Если private → local, cloud запрещён кодом (router).
3. Иначе local → `validate_local_answer`.
4. Если ответ валиден → final local.
5. Если невалиден и ONLINE → cloud через proxy.
6. Если cloud недоступен → local сохраняется, ошибка fallback сообщается.
7. OFFLINE → cloud не вызывается.

## Границы безопасности

- Клиент не имеет API-ключа и не знает базовый URL облака.
- Proxy — единственный компонент с ключом; private блокируется также на proxy.
- `private=true` не передаётся в cloud provider router-ом; proxy
  дополнительно возвращает 403.
- CSV и stdout содержат только ID/метаданные, без текстов приватных запросов.
