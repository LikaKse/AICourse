# Day24 datasets

## control_questions.json

Точная побайтовая копия `gemini-task22/dataset.json` (10 контрольных вопросов).
Исходный SHA-256:

```text
6ed2da16f19f77809d38b85fbfd02576fd5644bd136df9be2bb6b7bd6d16b6e6
```

Evaluation-поля (`expected_answer`, `expected_source`, `required_facts`,
`forbidden`) используются только для отчёта и никогда не попадают в prompt.

## trap_questions.json

Пять отдельных вопросов-ловушек. Для каждой записи зафиксированы:

- `why_unanswerable`;
- `absence_patterns` — regex, при совпадении ловушка невалидна;
- `similar_evidence_patterns` и `similar_evidence`;
- `correct_refusal`;
- `forbidden_claims`;
- `expected_abstained=true`.

SHA-256: `11f3dde8168da736d06036a73c1605dab6301117fa89f89decd33f1d6884db3d`.

## calibration_questions.json

8 answerable + 8 unanswerable. Для каждой записи есть `id`, `question`,
`label`, `expected_behavior`, `rationale`, `origin`, а также
`supporting_chunk_ids`/`supporting_anchors` или `absence_patterns`.

SHA-256: `e7c72206516a95c30e008001fd6aa1c3a1002b3e3485386558e5e5b0015c5aed`.

Калибровка экспериментальная: 16 примеров не дают статистической гарантии.
Control и trap-наборы не использовались для выбора threshold.

## trap_audit.json / trap_audit.md

Сгенерированы `scripts/audit_traps.py` по всем active structural chunks
(249 chunks, 10 documents). Содержат `db_sha256`, `index_id`, answer matches и
near-miss evidence.

## calibration_audit.json

Сгенерирован `scripts/audit_calibration.py`. Проверяет positive supporting
chunks/anchors и negative absence patterns по всем active structural chunks.
