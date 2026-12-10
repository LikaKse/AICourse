# M4.24 — Owner decisions (C1–C4 resolved)

**Status: decisions resolved; policy specification consistent; no
implementation.** The v1 evaluator, rubric, prompts, config, tests, M4.20
results and M4.22/M4.23 artifacts were not modified. No model, matrix, smoke,
inference or dual-evaluation was run.

Source: `audit/m4.23_policy_freeze_20261210T194609Z/`

## 1. Base decisions (D1–D14)

| # | Decision |
|---|---|
| D1 | Canonical citations are `[S1]`–`[S5]`. |
| D2 | Numeric `[1]` and Cyrillic `[С1]` are a separate tolerant mode, not canonical. |
| D3 | `[source:]` is not a citation. |
| D4 | Standalone answer is mandatory for usability. |
| D5 | Boilerplate, evidence-header echo and question echo are not standalone. |
| D6 | Copy coverage ≥ 0.50 is hard verbatim copy. |
| D7 | Coverage 0.45–0.50 is near-verbatim warning/manual review. |
| D8 | Copy threshold does not replace standalone detection. |
| D9 | Factual match and factual correctness are separate metrics. |
| D10 | Citation format, label validity and claim support are separate dimensions. |
| D11 | Code/table answers are allowed if independently and completely answering. |
| D12 | Additional facts are not mandatory for completeness unless required. |
| D13 | Abstention is allowed only for insufficient evidence or another explicitly allowed reason. |
| D14 | Historical v1 metrics are never overwritten. |

## 2. C1–C4 resolutions

### C1 — Additional facts vs completeness

**Resolved by D12.** Completeness depends only on required facts. Additional
facts are diagnostic (`additional_facts_matched`) and must not make an
otherwise usable answer incomplete.

Strict/tolerant completeness is recorded separately (see C3). For the affected
cases:

| Case | Strict usable/complete | Tolerant usable/complete | Note |
|---|---|---|---|
| `C05_q01` | false / false | **true / true** | missing `read_text_file` is additional, not required; strict fails only on numeric citation |
| `C09_q01` | false / false | **true / true** | same |

### C2 — Code/table answers

**Resolved by D11.** The prose-token minimum is removed. A standalone answer
may be prose, a table, code or a structured list. Structural acceptance:

1. directly answers the question;
2. covers all required facts;
3. has clear structure;
4. is supported by evidence;
5. is not a simple evidence echo or verbatim copy.

To keep copy independent, v2 reports two fields:

- `standalone_structure`: responsive/self-contained/clear/evidence-backed
  content shape, **regardless of copy status**;
- `standalone_answer`: `standalone_structure` AND not boilerplate/echo AND not
  simple verbatim copy.

Re-annotation of the contested code cases:

| Case | Structure | Standalone answer | Copy | Reason |
|---|---|---|---|---|
| `C10_q08` | **true** (complete code block directly shows `_content_text`) | **false** | `verbatim_copy` (0.9665) | copy is separate; code is not rejected for being code |
| `C01_q08` | **false** | false | `verbatim_copy` (0.8311) | evidence header (`Контекст:`, `[S1]`, `source:`) + truncation; structure fails before copy |
| `C06_q09` | true (structured list) | false | `verbatim_copy` (1.0) | simple evidence list, not synthesized |
| `C12_q03` | true (structured list) | false | `verbatim_copy` (1.0) | same |
| `C01_q07` | false | false | `verbatim_copy` (0.7130) | code + question echo |

These are structural annotations, not new factual/manual verdicts.

### C3 — Strict/tolerant completeness

**Resolved.** Golden cases and v2 reports use four independent fields:

```
strict_usable
strict_quality_complete
tolerant_usable
tolerant_quality_complete
```

No unqualified `quality_complete` is used when the result depends on mode.
`quality_complete_mode_dependent=true` when the four fields differ.

Updated mode-sensitive cases:

| Case | Strict usable | Strict complete | Tolerant usable | Tolerant complete | Note |
|---|---|---|---|---|---|
| `C11_q01` | false | false | **pending** | **pending** | strict rejects numeric; tolerant is pending manual factual placement review |
| `C05_q01` | false | false | **true** | **true** | strict numeric rejection; tolerant otherwise usable; additional fact not required |
| `C09_q01` | false | false | **true** | **true** | same |

For all other golden cases strict and tolerant agree; both fields are still
reported.

### C4 — Abstention reasons

**Resolved.** Add `abstention_reason` with allowed values:

- `evidence_insufficient`;
- `out_of_scope`;
- `ambiguous_request`;
- `explicitly_allowed` — only when the exact reason is declared in task
  metadata;
- `none` — no claimed reason;
- `unallowed` — claimed reason is not in the allowed set.

Additional fields:

```
abstention_claimed_reason   # parsed from answer, if any
abstention_reason           # verified/allowed reason
abstention_reason_source    # evidence|metadata|annotation|none
grounded_abstention         # true only for an allowed, verified reason
```

An ungrounded refusal cannot be `grounded_abstention`. `C08_q03` claims
evidence insufficiency, but evidence contains the required facts; therefore
`abstention_reason=none`, `grounded_abstention=false`.

## 3. Consistency rule

The final documents and `golden_cases_v2.json` use these resolutions without
an unqualified mode-dependent completeness field. No new contradiction was
found after applying C1–C4.
