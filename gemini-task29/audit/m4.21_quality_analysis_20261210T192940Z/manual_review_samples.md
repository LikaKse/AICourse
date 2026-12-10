# M4.21 manual review samples

Read-only review of the M4.20 run. These are representative examples, not a
manual review of all 94 cells. Paths are relative to
`results/m419_ready_20261210T190107Z/`.

| # | Cell | Metrics | Why selected |
|---|---|---|---|
| S1 | `C06/C06_q06_profile_b` | factual ✓, usable ✓, complete ✓, copy 0.354 (not flagged), no citations missing | the **only** `quality_usable` answer |
| S2 | `C11/C11_q01_mcp_servers` | factual ✓, usable ✗, citation fail (numeric `[1]`), no trunc/copy | near-usable, format-only citation issue |
| S3 | `C05/C05_q02_tool_routing` | factual ✗, truncated (192), copy ✓, citation ✓ | evidence echo, missing `no_parse` |
| S4 | `C07/C07_q04_fetched_at` | factual ✗, citation fail, no trunc/copy | partial answer: `fetched_at` but no `observed_at` |
| S5 | `C05/C05_q05_memory_layers` | factual ✗, citation ✓, no trunc/copy | storage paths instead of layer contents |
| S6 | `C06/C06_q09_demo_observations` | factual ✓, usable ✗, copy 1.0, citation fail | verbatim evidence list |
| S7 | `C03/C03_q08_content_text` | factual ✗, truncated (192), no answer | degenerate repetition |
| S8 | `C01/C01_q07_intent` | factual ✓, usable ✗, copy ✓, citation fail | correct code echo, no citations |

## S1 — the only usable answer is an evidence/question echo

`C06/C06_q06_profile_b` (Qwen Q4, P2). `quality_usable=true`,
`quality_complete=true`, `evidence_copy_suspected=false`,
`evidence_copy_coverage=0.3544`, no manual-review flags.

Answer (verbatim):

```
[S1]source: gemini-task12/results/personalization/report.md
section: Профиль B
lines: 86-88

## Профиль B

Предпочтения: length: подробно, code: не показывать, style: формальный.

Вопрос: Какие настройки у профиля B в отчёте персонализации?
```

Evidence in the prompt is the same block plus `Ответ:`; the model copied the
evidence header/section, the preference line and the question, and produced no
independent answer.

**Confirmed by data:** this is the sole `quality_usable` cell; it contains
prompt/evidence boilerplate and no answer sentence.

**Hypothesis (needs manual/evaluator review):** `quality_usable` is a likely
false positive. The copy detector did not fire because coverage was 0.354
(<0.50 threshold), and the fact matcher found the three required strings and
`[S1]`. A rule that detects prompt/evidence header echo or requires an answer
sentence would reject it. This is not proven as an evaluator defect; it is a
concrete case for rubric review.

## S2 — factual, but citations use `[1]` instead of `[S1]`

`C11/C11_q01_mcp_servers` (Qwen Q8, P1): factual ✓, no missing required,
no truncation, no copy; `citation_fail=true`.

```
[1] `catalog` — собственный Python, инструменты `search`, `get_item`, `summarize`, `read_text_file` (read-only).
[2] `notes` — собственный Python, инструменты `search`, `get_note`, `summarize`.
[3] `filesystem` — официальный `@modelcontextprotocol/server-filesystem@2.4.0`, read-only инструменты `read_text_file`.
```

The content is a reasonable synthesis, but the rubric requires `[S1]…[S5]`;
`[1]` is not accepted. The model also places `read_text_file` under `catalog`
(possibly a factual error not covered by the required-fact patterns), so this
needs manual review even if citation formats are relaxed.

**Confirmed:** citation failure is a format issue here, not missing evidence.
**Decision needed:** whether `[1]`/`[С1]` should be accepted; the current
rubric/prompts require `[S1]`. Do not change the rubric in M4.21.

## S3 — evidence echo and truncation; missing `no_parse`

`C05/C05_q02_tool_routing` (Qwen Q4, P1): factual ✗, truncated ✓
(`completion_tokens=192`), copy ✓, citation ✓.

```
[S1] source: ... ## Публичные имена и маршрутизация ... <server_alias>__<original_tool_name> ...
catalog__search ... notes__search ... routes[...] = ToolRoute(...)
```

Evidence supports `format`, `route` and `no_parse`; the answer stops before the
sentence explaining that the manager does not parse names, and consists largely
of evidence code/table. Missing `no_parse` (and `exact_table`).

**Confirmed:** truncation and evidence copying; factual omission.
**Attribution:** model verbosity/echo + output cap; not evidence insufficiency.

## S4 — partial field answer

`C07/C07_q04_fetched_at` (Qwen Q4, P1): factual ✗, citation fail, no trunc/copy.

```
По полю `period_start` и `period_end` фильтрует периоды в read_observations и build_report,
так как они фильтруют по `fetched_at` — времени получения данных приложением.
```

Evidence states the filter is `fetched_at` (time received) and `observed_at` is
kept as original API time. The answer mentions `fetched_at` but omits
`observed_at` and gives a misleading "period_start/period_end are the field"
phrasing. Required facts `fetched`, `observed`, `reason` → only partial.

**Confirmed:** model extraction/answer error, not missing evidence.
**Manual:** whether "period_start/period_end" wording is acceptable context or
a factual error; the rubric treats it as incomplete.

## S5 — answers storage paths, not what layers store

`C05/C05_q05_memory_layers` (Qwen Q4, P1): factual ✗, citation ✓, no trunc/copy.

```
[S1] Краткосрочная память хранится в `state/short_term.json`.
[S2] Рабочая память хранится в `state/working_memory.json`.
[S3] Долговременная память хранится в `state/long_term.json`.
```

Evidence: short-term = current dialogue; working = goal/deadline/budget/
constraints/results/status; long-term = durable facts/decisions/knowledge;
profile is separate. The answer gives file locations, not contents; profile is
missing. All 9 q05 cells were factual ✗.

**Confirmed:** model/prompt comprehension failure (question asks "что хранят",
answer gives "где хранится"). **Not** an evidence problem.

## S6 — verbatim evidence list marked factual but unusable

`C06/C06_q09_demo_observations` (Qwen Q4, P2): factual ✓, usable ✗,
`evidence_copy_suspected=true`, `evidence_copy_coverage=1.0`,
`citation_fail=true`.

The answer is the evidence bullet list verbatim:

```
- четыре строки `run #1..#4`;
- одинаковый `observed_at` от Open-Meteo;
- разные `fetched_at` — приложение учитывает каждый запуск;
- `report #1` с двумя записями;
- `report #2` с четырьмя записями;
- `ObservationStore`: 4 строки и последний отчёт ...
```

**Confirmed:** this is not a synthesized answer; copy flag is correct. It shows
why `factual_correctness` alone is misleading (required strings are present in
the copied list).

## S7 — repetition / truncation

`C03/C03_q08_content_text` (SmolLM2, P1): factual ✗, truncated ✓,
`completion_tokens=192`, no citations.

The answer repeats the question/“Собирает текст из result.content?” until the
192-token cap, never gives the code explanation; the same pattern occurs in
other SmolLM2 2048-context cells.

**Confirmed:** model degeneration/verbosity + output cap; not context overflow.
**Manual:** whether a stop-sequence/prompt change is warranted; no change here.

## S8 — correct code echo, no citations

`C01/C01_q07_intent` (SmolLM2, P1): factual ✓, copy ✓, citation fail,
truncated ✗.

```
@dataclass(frozen=True)
class Intent:
    context: bool
    catalog: bool
    notes: bool
...
Какие поля входят в dataclass Intent в flow_agent.py?
```

The facts are correct, but the answer repeats code and the question, has no
`[S1]`, and is an evidence echo; unusable despite factual ✓.

## S9 — wrong public-name format

`C06/C06_q02_tool_routing` (Qwen Q4, P2): factual ✗, citation echo
`[С5] [S1]`, copy false, truncated false.

```
... catalog__search__search
... notes__search__search
...
Вопрос: ... ?
Ответ:
```

The answer modifies the required `catalog__search`/`notes__search` examples to
`...__search__search`, and ends at `Ответ:` without explaining `ToolRoute` or
"не парсит". This is a model synthesis/format error, not a retrieval failure.

## Review limits

- Only a sample of cells was read manually; copy/quality labels for all 38/94
  cells are **not** individually adjudicated.
- `quality_usable` is an evaluator field, not a human judgment; S1 shows it can
  be true for an evidence echo.
- The evaluator was not modified; no answer was re-scored.
