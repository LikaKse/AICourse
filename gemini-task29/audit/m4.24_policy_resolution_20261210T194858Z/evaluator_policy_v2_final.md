# Evaluator Policy v2 — final specification

**Status: SPECIFICATION CONSISTENT; NOT IMPLEMENTED.**

Version: `day29-eval-policy-v2`.

Owner decisions D1–D14 and resolutions C1–C4 are incorporated. No evaluator,
rubric, prompt, config, test or historical result was changed. This document is
the implementation target; it is not an implementation.

## 1. Core separation

v2 reports independently:

1. `standalone_structure` — can the response shape stand alone?
2. `standalone_answer` — is it a standalone answer (not boilerplate/echo/verbatim)?
3. `factual_match` — required facts present as strings/patterns.
4. `factual_correctness` — answer-level correctness.
5. `copy_status` — none/near/verbatim.
6. `citation_format`, `citation_labels_valid`, `citation_support`.
7. `strict_usable` / `tolerant_usable`.
8. `strict_quality_complete` / `tolerant_quality_complete`.
9. `abstention_reason` / `grounded_abstention`.

No single metric substitutes for another.

## 2. Standalone structure and answer

### 2.1 `standalone_structure`

A response shape can be standalone if **all** are true:

- it directly responds to the question;
- it has clear structure (text/table/code/structured list);
- it is self-contained, not bare labels or an empty template;
- it is supported by the evidence;
- it is not merely an evidence header, question echo or role boilerplate.

There is **no prose-token minimum**. A code/table answer can have
`standalone_structure=true` when it is a complete, self-contained response.

### 2.2 `standalone_answer`

```
standalone_answer =
    standalone_structure
    and not boilerplate_echo
    and not simple_evidence_echo
    and not verbatim_copy
```

- `simple_evidence_echo`: evidence header/section/question repeated without an
  answer, or an evidence block reproduced with no synthesis.
- `verbatim_copy` is determined by copy status; this is the separation required
  by C2.
- A code/table block with `standalone_structure=true` but `verbatim_copy` has
  `standalone_answer=false`; it is not rejected for being code, but for being a
  verbatim copy.

`boilerplate_echo` fields: `evidence_header_echo`, `question_echo`,
`role_echo`.

## 3. Copy

From normalized 24-char n-gram coverage:

| Status | Rule |
|---|---|
| `none` | coverage < 0.45 |
| `near_verbatim` | 0.45 ≤ coverage < 0.50 and ≥40 matched chars |
| `verbatim_copy` | coverage ≥ 0.50 and ≥40 matched chars |

- `near_verbatim` is a warning/manual review, not a hard fail by itself.
- `verbatim_copy` sets `standalone_answer=false` and `answer_usable=false`.
- `copy_status` is independent of `standalone_structure`: a code block can have
  structure true and copy verbatim.
- 0.475 is inside the near band; it is not a separate hard threshold.

## 4. Citation

- Canonical `[S1]`–`[S5]` is strict default.
- Numeric `[1]` and Cyrillic `[С1]` are tolerant-mode variants only.
- `[source:]` is metadata, never a citation.
- `citation_labels_valid`: every cited label exists in the evidence.
- `citation_support`: `supported` / `unsupported` / `unverifiable`; presence is
  not support.
- `citation_only_or_fragment`: citations exist but the answer is not
  standalone or required facts are missing.

Two modes:

- `strict`: only canonical accepted; numeric/Cyrillic are format failures;
- `tolerant`: numeric/Cyrillic normalized and accepted only with valid labels
  and unambiguous mapping; format warning retained.

Details: `citation_policy_final.md`.

## 5. Factual metrics

| Field | Definition |
|---|---|
| `required_facts_matched` | string/pattern match of required facts |
| `additional_facts_matched` | diagnostic only by default |
| `factual_match` | all required facts matched |
| `factual_correctness` | standalone answer + all required facts + no forbidden claims + no unexpected abstention |
| `partial_answer` | standalone answer + some but not all required facts |
| `complete_answer` | standalone answer + all required facts + no forbidden/abstention |

Additional facts never gate `factual_correctness` or completeness unless the
rubric explicitly marks them as required. Current rubric additional facts are
diagnostic (C1/D12).

## 6. Completeness and strict/tolerant fields

Under D12, additional facts are not required; therefore:

```
strict_quality_complete  = strict_usable
tolerant_quality_complete = tolerant_usable
```

If a future rubric marks selected additional facts as required, they move to
the required set and both completeness fields account for them.

Four fields are always reported:

```
strict_usable
strict_quality_complete
tolerant_usable
tolerant_quality_complete
```

`quality_complete_mode_dependent=true` when strict and tolerant differ.
No unqualified `quality_complete` is used when the answer depends on mode.

## 7. Abstention

```
abstention_claimed_reason  # parsed from text: evidence_insufficient|out_of_scope|ambiguous_request|explicitly_allowed|none
abstention_reason          # verified/allowed reason or none
abstention_reason_source   # evidence|metadata|annotation|none
grounded_abstention        # true only if abstained and reason allowed/verified
```

Allowed reasons:

- `evidence_insufficient` — verified when evidence lacks required facts;
- `out_of_scope` — allowed when task metadata declares it;
- `ambiguous_request` — allowed when metadata declares it;
- `explicitly_allowed` — only the exact reason declared in task metadata;
- `none` / `unallowed` — not grounded.

An ungrounded refusal is not usable. C08_q03 claims evidence insufficiency but
the evidence contains required facts; it is ungrounded.

## 8. Answer usability

```
strict_usable =
    execution_valid
    and standalone_answer
    and factual_correctness
    and required_facts_matched
    and evidence_support
    and not forbidden_claims
    and not truncated
    and not citation_only_or_fragment
    and strict_citation_accepted
    and (not abstained or grounded_abstention)

tolerant_usable = same with tolerant_citation_accepted
```

`near_verbatim` does not by itself change these booleans; it triggers manual
review. `additional_facts_matched` does not change them.

## 9. Classification

```
answer_class =
  non_answer                  if no standalone structure
  boilerplate_echo            if boilerplate_echo
  verbatim_evidence           if verbatim_copy
  citation_only_fragment      if citation_only_or_fragment
  grounded_abstention         if grounded_abstention
  ungrounded_abstention       if abstained and not grounded
  partial_answer              if standalone and required facts missing
  complete_answer             if standalone and all required facts
  standalone_answer           otherwise
```

## 10. Required examples

| Case | Structure | Standalone | Copy | Strict usable/complete | Tolerant usable/complete | Decision |
|---|---|---|---|---|---|---|
| C06_q06 | false | false | none (0.354) | false/false | false/false | boilerplate echo; not usable |
| C06_q02 | false | false | near (0.4893) | false/false | false/false | citation fragment/invalid S5; not usable |
| C06_q05 | true | true | near (0.4903) | false/false | false/false | partial/incorrect; not usable |
| C10_q05 | true | true | near (0.4780) | false/false | false/false | partial/incorrect; not usable |
| C06_q09 | true | false | verbatim (1.0) | false/false | false/false | factual_match true, factual_correctness false |
| C12_q03 | true | false | verbatim (1.0) | false/false | false/false | same |
| C11_q01 | true | true | none | false/false | **pending/pending** | numeric tolerant candidate; manual placement |
| C08_q03 | false | false | none | false/false | false/false | ungrounded abstention |

Additional golden cases and exact fields: `golden_cases_v2.json`.

## 11. Historical policy

v1 (`day29-m4.6-v1`) remains active and immutable. v2 writes new fields to a
new report/sidecar; it never overwrites historical `runs.jsonl`, `metrics.json`,
`summary.json` or audit reports (D14).

## 12. Status

The specification is internally consistent and ready as an implementation
target. It is **not implemented**; no dual-evaluation or re-score was run.
Implementation requires a separate approved task.
