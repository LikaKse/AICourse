# M4.23 — Owner decisions and consistency check

**Status: decisions recorded; policy NOT frozen — contradictions found.**

These are the owner decisions for evaluator policy v2. They are authoritative
for the intended policy. This document does not implement them and does not
change `evaluation.py`, `eval_rubric.json`, prompts, config, tests or any
historical result.

Source draft: `audit/m4.22_evaluator_policy_20261210T194327Z/`

## 1. Recorded decisions

| # | Decision | M4.22 draft consistency |
|---|---|---|
| D1 | Canonical citations are `[S1]`–`[S5]`. | Consistent (`citation_policy.md`) |
| D2 | Numeric `[1]` and Cyrillic `[С1]` are a separate **tolerant** mode, not canonical. | Consistent (strict/tolerant modes) |
| D3 | `[source:]` is not a citation. | Consistent |
| D4 | A standalone answer is mandatory for usability. | Consistent |
| D5 | Boilerplate, evidence-header echo and question echo are not a standalone answer. | Consistent |
| D6 | Copy coverage ≥ 0.50 is hard verbatim-copy. | Consistent |
| D7 | Coverage 0.45–0.50 is a near-verbatim warning and manual review. | Consistent |
| D8 | Copy threshold does not replace standalone-answer detection. | Consistent |
| D9 | Factual match and factual correctness are different metrics. | Consistent |
| D10 | Citation format, label validity and claim support are different dimensions. | Consistent |
| D11 | Code/table answers are allowed if they independently and completely answer the question. | **Contradiction with draft prose-only standalone rule; golden cases need re-review** |
| D12 | Additional facts are not mandatory for completeness unless they are explicitly required. | **Contradiction with draft completeness rule and two golden cases** |
| D13 | Abstention is allowed only for insufficient evidence or another explicitly specified reason. | **Gap:** draft only models evidence-insufficiency; no field for other explicit reasons |
| D14 | Historical v1 metrics are never overwritten. | Consistent |

## 2. Contradictions (not resolved here)

### C1 — D12 vs draft completeness rule and golden cases

M4.22 draft says:

- `complete_answer` = standalone + all required **+ all additional** facts
  (`evaluator_policy_v2_draft.md:138`);
- `quality_complete = answer_usable and additional_facts_matched`
  (`evaluator_policy_v2_draft.md:195`);
- open decision #6 still asks whether completeness requires additional facts
  (`:234`).

Owner decision D12 says additional facts are **not** mandatory for
completeness unless they are required. The draft's `additional_facts` are not
required by definition, so the draft rule conflicts.

Affected golden cases:

| Case | Current `missing_additional` | Golden `quality_complete` | Problem under D12 |
|---|---|---|---|
| `C05_q01_mcp_servers` | `read_text_file` | `false` | Additional fact missing; under D12, completeness should not fail for this reason (and tolerant candidate is otherwise usable) |
| `C09_q01_mcp_servers` | `read_text_file` | `false` | same |

Other golden cases with missing additional facts are already unusable for
other reasons (`C06_q09`, `C06_q05`, etc.), so their `quality_complete=false`
is not directly contradictory, but their rationale may mention
additional-facts incompleteness.

### C2 — D11 vs draft standalone/code rule

M4.22 draft says:

- `standalone_answer` requires `prose_token_count >= 8` and a prose sentence;
  “code/table may supplement, not replace” (`:48`);
- `code_or_table_only` is non-standalone (`:49`);
- code/table answers are implied non-standalone.

D11 explicitly allows code/table answers if they independently and completely
answer the question. A code/table answer can be a standalone complete answer;
the blanket prose requirement contradicts D11.

Golden-case impact: `C01_q08_content_text` and `C10_q08_content_text` are
verbatim code blocks and expected `standalone=false` / `verbatim_evidence`.
They remain hard-fail because of verbatim copy (D6), not because code is
inherently non-standalone. The golden `standalone=false` labels are therefore
ambiguous under D11 and need re-annotation. `C03_q08` is repetition, not a
counterexample.

### C3 — Mode ambiguity in golden completeness

`C11_q01_mcp_servers` golden:

```
strict_usable: false
tolerant_candidate: true
quality_complete: true
```

If `quality_complete` requires usable (as in v1 and draft), it cannot be true
when `strict_usable=false`; it can only be true in tolerant mode. A single
unqualified `quality_complete` is internally inconsistent.

`C05_q01`/`C09_q01` have `tolerant_candidate:true` but `quality_complete:false`
because additional facts are missing — which is also the D12 conflict.

The golden schema needs mode-qualified fields such as
`strict_quality_complete`, `tolerant_quality_complete`, or clearly tagged
per-mode decisions.

### C4 — D13 explicit-abstention reason not modeled

M4.22 draft `grounded_abstention` is defined only as
“expected_abstention = evidence cannot support required facts.” D13 allows
“insufficient evidence **or another explicitly specified reason**.” There is no
`abstention_reason` / allowed-reason field in the draft or golden schema.
`C08_q03` is correctly an ungrounded abstention, but the policy is incomplete
for D13.

## 3. Consistency summary

| Area | Status |
|---|---|
| Canonical/numeric/Cyrillic/source policy | Consistent |
| Standalone/boilerplate requirements | Consistent except code/table rule (C2) |
| Copy 0.50 / 0.45–0.50 / standalone independence | Consistent |
| Factual match vs correctness | Consistent |
| Citation format / labels / support | Consistent |
| Completeness and additional facts | **Contradiction C1** |
| Golden schema mode handling | **Contradiction C3** |
| Abstention reasons | **Gap C4** |
| Historical v1 preservation | Consistent |

## 4. Freeze status

**NOT FROZEN.** The policy cannot be declared implementation-ready until the
owner resolves C1–C4 and the golden cases are updated/annotated accordingly.
No contradiction has been silently resolved in this document.
