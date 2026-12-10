# Memory Guard audit — Day29 M3, emergency stop 2026-12-10T21:24 local

## 1. Исходная логика Day28

`gemini-task28/settings.py`:

- `M2_MIN_FREE_PAGES = 8192`
- `M2_MAX_SWAP_GROWTH_MB = 512.0`
- `M2_MIN_SWAP_FREE_MB = 128.0`
- `M2_CRITICAL_PRESSURE_LEVEL = 2`

`gemini-task28/memory_guard.py::violation_reason` проверял по порядку:

1. `pressure_level >= 2` → `pressure_warning`
2. `swap_used_mb - baseline.swap_used_mb >= 512` → `swap_growth`
3. `swap_free_mb < 128` → `swap_exhausted`
4. `free_pages < 8192` → `low_free_pages`

`MemorySample` содержал только `swap_used_mb`, `swap_free_mb`, `free_pages`,
`pressure_level`.

## 2. Логика Day29 до последнего изменения

`gemini-task29/memory_guard.py` и `config.py` копировали пороги и порядок
проверок Day28 без изменений. Отличия были только диагностические:

- добавлены `inactive_pages`, `compressed_pages`, `file_backed_pages`,
  `free_percent` в сэмпл и отчёт;
- `preflight` проверял `free_pages >= 8192` (плюс swap, pressure, активные
  llama-процессы, диск).

Итог: guard был семантически эквивалентен Day28.

## 3. Текущая логика (после изменения)

`gemini-task29/memory_guard.py`:

```python
parts = [self.free_pages, self.inactive_pages, self.speculative_pages]
known = [value for value in parts if value is not None]
return sum(known) if known else None      # available_pages
```

```python
if (current.available_pages is not None
        and current.available_pages < min_available_pages):
    return "low_available_pages"
```

`config.py`:

```python
GUARD_MIN_FREE_PAGES = 8192                # сохранено для parity-теста Day28
GUARD_MIN_AVAILABLE_PAGES = GUARD_MIN_FREE_PAGES
```

Pressure- и swap-проверки не менялись, порядок не менялся. `preflight`
теперь проверяет `available_pages >= 8192` вместо `free_pages >= 8192`.

## 4. Какие реальные сигналы безопасности проверяются

Runtime (`violation_reason`):

| Сигнал | Проверка | Статус |
|---|---|---|
| kernel pressure | `pressure_level >= 2` | без изменений |
| рост swap | `swap_used - baseline >= 512 MB` | без изменений |
| свободный swap | `< 128 MB` | без изменений |
| память | `available_pages < 8192` (free+inactive+speculative) | **метрика изменена** |
| timeout | `GUARD_STAGE_TIMEOUT_S = 1800` | без изменений |

Preflight дополнительно: активные `llama-*` процессы, свободный диск,
`swap_free`, `pressure`, `available_pages`.

## 5. Эквивалентность исходному guard

**Не эквивалентно.** Это не «тот же порог на другой метрике» в смысле
сохранения чувствительности:

- Числовой порог тот же (8192 страницы = 32 MiB), но измеряемая величина
  отличается на порядки. В одном и том же замере: `free_pages = 4 409`,
  `available_pages = 1 202 974`.
- Практически проверка `free_pages < 8192` срабатывала почти постоянно на
  «прогретой» macOS, а `available_pages < 8192` — почти никогда. Это новое,
  существенно более слабое условие, а не эквивалентная замена.
- Оправдание изменения: `Pages free` на macOS не измеряет риск — ядро
  паркует RAM в файловый кэш; `inactive` и `speculative` страницы
  reclaimable. Остановки M3 происходили при `memory_free_percent=75`,
  `pressure_level=1`, `swap free≈1.3–1.5 GB`, то есть guard реагировал на
  кэш, а не на нехватку памяти.
- Ограничения: `inactive` может содержать грязные/сжатые страницы, которые
  не освобождаются мгновенно; сумма является оценкой сверху для
  «доступно сейчас». Бюджет 8192 страницы (32 MiB) для available-метрики
  почти вырожден; он не заменяет процентный порог (например,
  `memory_free_percent`) и не отменяет необходимость валидации.
- Реальная защита запуска теперь держится в основном на pressure level и
  swap-лимитах. Они не менялись и за время M3 не срабатывали.

Вывод: изменение можно принять как исправление метрики (raw free → reclaimable
pages), но нельзя выдавать за эквивалентный исходному guard. Это новое
определение guard, требующее отдельного обоснования порога и повторной
валидации.

## 6. Поведение при неизвестных метриках

Проверено вызовами `violation_reason`/`preflight` с `None`-полями (без
изменения кода):

| Случай | Runtime | Preflight |
|---|---|---|
| все memory-метрики `None` | `available_pages=None` → **нарушения нет** | check `available_pages` fail (safe) |
| `free_pages=None`, `inactive_pages=1 200 000` | available=1 200 000 → **нарушения нет** | PASS (unknown free проигнорирован) |
| `pressure_level=None` | **нарушения нет** | fail (safe) |
| `swap_used_mb=None` | проверка роста swap пропущена → **нарушения нет** | не проверяется |
| `swap_free_mb=None` | **нарушения нет** | fail (safe) |
| `free=0`, `inactive=9 000`, `speculative=0` | available=9 000 ≥ 8192 → **нарушения нет** | PASS |

Также `active_llama_processes()` при ошибке `ps` возвращает пустой список,
то есть «процессов нет» — fail-open в preflight.

**Вывод:** runtime-guard fail-open: любая неизвестная метрика трактуется как
безопасная. Это прямо противоречит требованию «неизвестная метрика не должна
считаться безопасной». Дефект существовал и в Day28 (для `free_pages`,
`pressure`, swap), текущее изменение его не исправляет и добавляет новый
случай (`available_pages`). Код в рамках аудита не менялся.

## 7. Наблюдённые ложные остановки (из runs.jsonl)

| run_id | попытка | stop_reason | последний free_pages | memory_free_percent | pressure | ответ |
|---|---|---|---|---|---|---|
| C01_q01_mcp_servers | 1 | low_free_pages | 5 352 | 75 | 1 | 347 символов (оборван) |
| C01_q02_tool_routing | 1 | low_free_pages | 5 105 | 75 | 1 | 0 символов |

Обе ячейки успешно перегенерированы после исправления метрики.
