# Day29 — M4.24 Policy Resolution (C1–C4)

**Status: SPECIFICATION CONSISTENT — READY FOR IMPLEMENTATION (as a separate
approved task). No implementation performed.**

C1–C4 are resolved using the owner decisions. The final policy documents and
`golden_cases_v2.json` are internally consistent; no new contradiction was
found after resolution. Active evaluator, rubric, prompts, config, tests,
M4.20 results and M4.22/M4.23 artifacts were not modified. No model, matrix,
smoke, inference or dual-evaluation ran. No commit/push.

Audit directory:
`gemini-task29/audit/m4.24_policy_resolution_20261210T194858Z/`

Source: `audit/m4.23_policy_freeze_20261210T194609Z/`

---

## 1. Resolutions

### C1 — Additional facts

D12 confirmed: additional facts are diagnostic, not a completeness gate.
Completeness depends only on required facts. `C05_q01` and `C09_q01` are
re-annotated per mode:

- strict: usable/complete = false/false (numeric citation rejected);
- tolerant: usable/complete = true/true (`read_text_file` is additional).

`quality_complete` unqualified is removed where mode matters.

### C2 — Code/table answers

The prose-token minimum is removed. Code/table/structured lists may be
standalone. Two fields separate concerns:

- `standalone_structure`: direct, self-contained, structured, evidence-backed,
  independent of copy;
- `standalone_answer`: structure + not boilerplate/echo + not simple verbatim.

Applied:

- `C10_q08`: structure **true** (complete code), standalone false because
  `verbatim_copy` (0.9665); code is not rejected for being code;
- `C01_q08`: structure false due evidence header (`Контекст:`, `[S1]`,
  `source:`) + truncation; copy is separately verbatim;
- `C06_q09`/`C12_q03`: structure true (lists), standalone false because simple
  evidence copy;
- `C01_q07`: structure false due code + question echo.

### C3 — Strict/tolerant completeness

Four independent fields are mandatory:

```
strict_usable
strict_quality_complete
tolerant_usable
tolerant_quality_complete
```

No unqualified `quality_complete` when modes differ.
`quality_complete_mode_dependent=true` for C05_q01, C09_q01, C11_q01.

`C11_q01`: strict false/false; tolerant values are **pending** (`null`) until
the `read_text_file` placement is manually adjudicated. This is a deliberate
pending state, not a contradiction.

### C4 — Abstention

`abstention_reason` added with allowed values:

- `evidence_insufficient`;
- `out_of_scope`;
- `ambiguous_request`;
- `explicitly_allowed` (exact reason declared in task metadata);
- `none` / `unallowed`.

Additional fields: `abstention_claimed_reason`, `abstention_reason_source`,
`grounded_abstention`. `C08_q03` claims evidence insufficiency but evidence
contains required facts → `abstention_reason=none`, grounded=false.

## 2. Required examples

| Case | Final decision |
|---|---|
| `C06_q06` | boilerplate echo; structure false, standalone false; not usable |
| `C06_q02` | 0.4893 near + invalid `S5`; citation-only fragment; not usable |
| `C06_q05` | 0.4903 near + wrong granularity; not usable |
| `C10_q05` | 0.4780 near + wrong granularity; not usable |
| `C06_q09` | verbatim 1.0; factual_match true, factual_correctness false; not usable |
| `C12_q03` | verbatim 1.0; same |
| `C11_q01` | numeric; strict false/false; tolerant pending/pending; manual placement |
| `C08_q03` | ungrounded abstention; not usable |

Additional cases: C05_q01/C09_q01 (strict false vs tolerant true), C05_q02,
C07_q04, C05_q05, C03_q08, C01_q07, C01_q08/C10_q08. All in
`golden_cases_v2.json` (17 cases).

## 3. Consistency checks

| Check | Result |
|---|---|
| C1 resolved | yes; additional facts diagnostic |
| C2 resolved | yes; no prose minimum; structure vs copy separated |
| C3 resolved | yes; four mode fields; no unqualified completeness |
| C4 resolved | yes; reason/source/grounded |
| Documents vs each other | consistent |
| Golden vs policy | consistent |
| Required examples | all included |
| New contradiction | **none found after resolution** |
| Historical v1 | unchanged; no overwrite |

C11 tolerant `pending` is an intentional data/annotation state, not a policy
conflict.

## 4. Is the specification ready for implementation?

**Yes, at the specification level**, as a separate approved engineering task.
The policy target is consistent and the golden oracle exists. Implementation
must preserve:

- strict/tolerant separation;
- no unqualified mode-dependent completeness;
- code/table allowed without prose minimum;
- additional facts diagnostic;
- explicit abstention reasons;
- v1 history immutable.

Implementation is **not** performed in M4.24. C11 tolerant values must remain
pending until manual factual placement review.

## 5. Files

- `owner_decisions.md` — D1–D14 + C1–C4 resolutions.
- `evaluator_policy_v2_final.md` — final target policy.
- `citation_policy_final.md` — canonical/tolerant/label/support.
- `acceptance_criteria.md` — 17-case acceptance oracle.
- `golden_cases_v2.json` — mode-specific expected fields.
- `implementation_plan.md` — future implementation/comparison.
- `conflict_resolution.md` — C1–C4 resolution record.
- `checksums.txt` — source and new files.

## 6. Preservation

`checksums_before.txt` / `checksums_after.txt` and `checksums.txt` show source,
evaluator, rubric, M4.20 results and M4.22/M4.23 artifacts unchanged. No active
code or history was modified.

## 7. Conclusion

C1–C4 are resolved; the specification is consistent and ready for a separate
implementation task. No new contradiction was found. No implementation,
historical re-score or commit was performed.
