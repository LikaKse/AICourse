# M4.24 conflict resolution (C1–C4)

**Status: resolved.** The resolutions below are applied consistently in
`evaluator_policy_v2_final.md`, `citation_policy_final.md`,
`acceptance_criteria.md`, `implementation_plan.md` and
`golden_cases_v2.json`. No evaluator code, rubric, prompt, config, test or
historical metric was changed.

## C1 — Additional facts vs completeness

**Resolution:** D12 confirmed. Completeness depends only on required facts.
Additional facts are diagnostic and never gate `strict_quality_complete` /
`tolerant_quality_complete` unless the rubric explicitly marks them required.

Applied:

- `C05_q01`: strict usable/complete = false/false (numeric citation in strict
  mode); tolerant = true/true (`read_text_file` is additional, not required).
- `C09_q01`: same.
- `quality_complete` unqualified is not used; four mode-specific fields are
  reported.

No remaining contradiction: the final policy defines completeness as
mode-specific usability; golden cases carry both modes.

## C2 — Code/table answers

**Resolution:** prose-token minimum removed. A standalone answer may be text,
table, code or structured list. Two fields separate structure from copy:

- `standalone_structure`: direct, self-contained, structured, evidence-backed
  content shape, independent of copy;
- `standalone_answer`: structure + not boilerplate/echo + not simple verbatim.

Applied:

- `C10_q08`: `standalone_structure=true` (complete code block), but
  `standalone_answer=false` because `copy_status=verbatim_copy` (0.9665); the
  code is not rejected for being code.
- `C01_q08`: `standalone_structure=false` because of evidence header
  (`Контекст:`, `[S1]`, `source:`) + truncation; copy is separately verbatim.
- `C06_q09`/`C12_q03`: structure true (structured lists), but standalone false
  because simple evidence copy.
- `C01_q07`: structure false due code + question echo.

No remaining contradiction: code/table is allowed structurally; simple
verbatim remains non-standalone/not usable.

## C3 — Strict/tolerant completeness

**Resolution:** four independent fields are mandatory:

```
strict_usable
strict_quality_complete
tolerant_usable
tolerant_quality_complete
```

No unqualified `quality_complete` where the result depends on mode.
`quality_complete_mode_dependent=true` for C05_q01, C09_q01, C11_q01.

Applied:

- `C05_q01`/`C09_q01`: strict false/false, tolerant true/true.
- `C11_q01`: strict false/false; tolerant null/null with
  `pending=true` because `read_text_file` placement needs manual factual review
  (not invented; M4.21 noted it as a placement concern).
- All other golden cases: strict and tolerant agree; both fields still present.

No remaining contradiction: mode-sensitive values are explicit; pending is
not treated as true.

## C4 — Abstention

**Resolution:** `abstention_reason` added with allowed values:

- `evidence_insufficient`;
- `out_of_scope`;
- `ambiguous_request`;
- `explicitly_allowed` (exact reason declared in task metadata);
- `none` / `unallowed`.

Additional fields: `abstention_claimed_reason`, `abstention_reason_source`,
`grounded_abstention`. An unverified/unallowed refusal is not grounded.

Applied:

- `C08_q03` claims evidence insufficiency, but evidence contains the required
  facts; `abstention_reason=none`, `grounded_abstention=false`.
- Other golden cases have `detected=false`, `reason=none`.

No remaining contradiction: D13 is represented by explicit reason sources;
metadata is required for `explicitly_allowed`.

## Final consistency check

| Item | Status |
|---|---|
| C1 additional facts | resolved; golden C05/C09 mode-specific |
| C2 code/table | resolved; structure vs copy separated |
| C3 strict/tolerant | resolved; four fields, no unqualified completeness |
| C4 abstention | resolved; reason/source/grounded fields |
| D1–D14 | represented in final docs |
| Required examples | all present in `golden_cases_v2.json` (17 cases) |
| New contradiction | **none found after resolution** |
| Historical v1 | unchanged; no overwrite |

**No new contradiction was identified.** C11 tolerant usable/complete remains
`pending` by design because its factual placement review is not established;
this is not a policy contradiction.
