# Evaluator Policy v2 — final target specification

**Status: PROVISIONAL / NOT FROZEN.** The owner decisions are incorporated
below, but M4.22 draft/golden inconsistencies C1–C4 in `owner_decisions.md`
remain unresolved. This document is the intended final target, not an
implementation-ready freeze. No evaluator code or rubric was changed.

Version: `day29-eval-policy-v2` (target).

## 1. Principles

1. A factual string match is not an answer.
2. A standalone answer is mandatory for usability.
3. Boilerplate, evidence-header echo and question echo are not answers.
4. Copy is diagnostic; ≥0.50 coverage is hard verbatim, 0.45–0.50 is a warning.
5. Citation format, label validity and claim support are separate dimensions.
6. Partial and complete answers are distinct; abstention must be justified.
7. Historical v1 metrics are immutable; v2 is a new version/sidecar.

## 2. Structural answer classification

Fields:

- `evidence_header_echo`: `source:`, `section:`, `lines:`, `[Sx]source:` or an
  exact evidence header block.
- `question_echo`: normalized question or a long verbatim span of it appears
  in the answer.
- `role_echo`: `Вопрос:`, `Ответ:`, system/assistant markers.
- `boilerplate_echo`: any of the above.
- `content_kind`: `prose`, `code`, `table`, `mixed`, `labels_only`, `empty`.
- `self_contained`: answer contains enough content to address the question
  independently; bare labels/empty are not.
- `standalone_answer`:
  - not `boilerplate_echo`;
  - `self_contained`;
  - not empty/labels-only;
  - **code/table is allowed** if it independently and completely answers
    (owner D11). No prose-only requirement.

Code/table-specific rule:

- A code block alone is not automatically an answer, and not automatically
  rejected. It is accepted as a standalone answer only if it is self-contained
  and answers the question; otherwise `code_or_table_fragment`.
- `code_or_table_fragment` is non-standalone.
- `verbatim_copy` still hard-fails independently of `content_kind`.

**Conflict C2:** the M4.22 draft required prose (`prose_token_count>=8`); the
golden `standalone=false` for code cases needs re-annotation under D11. This
spec follows the owner D11, but the freeze is blocked until the draft/golden
are reconciled.

## 3. Copy

- `copy_coverage`, `copy_matched_chars`, `copy_longest_run` from 24-char
  n-grams.
- `copy_status`:
  - `none`: <0.45;
  - `near_verbatim`: 0.45 ≤ coverage <0.50 (with ≥40 matched chars);
  - `verbatim_copy`: coverage ≥0.50 (with ≥40 matched chars).
- `near_verbatim` is a warning/manual review and does not by itself decide
  usability.
- `verbatim_copy` is a hard fail for `answer_usable`.
- Copy detection is independent of standalone/boilerplate detection.
- `boilerplate_echo` is a hard non-answer even if copy coverage is low.

## 4. Citation

### 4.1 Format

`citation_format ∈ canonical_s | numeric | cyrillic_s | mixed | metadata_only | none`.

- Canonical `[S1]`–`[S5]` is the default strict mode.
- Numeric `[1]` and Cyrillic `[С1]` are **tolerant-mode variants**, not
  canonical.
- `[source:]` is metadata, never a citation.
- Mixed formats are reported component-wise.

### 4.2 Validity

- Normalize accepted variants to S labels only where unambiguous.
- `citation_labels_valid = every cited label exists in the evidence`.
- Invalid labels fail citation validity even if another valid label is present.
- `citation_support` is separate: `supported | unsupported | unverifiable`;
  automatic mode reports `unverifiable` unless a validated claim matcher exists.
- Citation presence alone is not support.
- `citation_only_or_fragment` = citations present but not standalone or
  required facts missing.

### 4.3 Modes

- **strict (default):** canonical only; numeric/Cyrillic are format errors.
- **tolerant (opt-in):** numeric/Cyrillic accepted after normalization if all
  labels are valid; `citation_format_warning=true`.

The mode is a versioned product switch; it is not silently changed.
Details: `citation_policy_final.md`.

## 5. Factual metrics

Separate fields:

| Field | Definition |
|---|---|
| `required_facts_matched` | string/pattern match of required facts |
| `additional_facts_matched` | string/pattern match of additional facts (diagnostic) |
| `factual_match` | all required facts matched |
| `factual_correctness` | standalone + all required facts + no forbidden claims + not an unexpected abstention |
| `partial_answer` | standalone + some but not all required facts |
| `complete_answer` | standalone + all required facts + no forbidden/abstention |

`factual_match=true` is allowed for a verbatim code/evidence copy;
`factual_correctness=false` and `answer_usable=false` in that case.

## 6. Completeness

Owner D12: **additional facts are not required for completeness unless they
are explicitly classified as required.** In the current rubric,
`additional_facts` are not required, so they are diagnostics, not a
completeness gate.

```
quality_complete = answer_usable
```

until/unless the rubric gains a `required: true` marker for selected additional
facts. If a future rubric marks an additional fact as required, it moves to the
required set for completeness.

**Conflict C1:** M4.22 draft and golden `C05_q01`/`C09_q01` used additional
facts as a completeness gate and set `quality_complete=false`; under D12 they
must be true if otherwise usable. This is not silently resolved here.

## 7. Abstention

Fields:

- `abstention_detected`;
- `abstention_reason`: `insufficient_evidence`, `explicit_allowed_reason`, or
  `none`;
- `grounded_abstention`: abstained and the reason is allowed (evidence
  insufficient or another explicitly specified/allowed reason);
- `ungrounded_abstention`: abstained without an allowed reason.

`grounded_abstention` is usable (no factual claims); `ungrounded_abstention`
is not. The current rubric has no structured “other reason” field, so D13 is a
**gap C4** until the allowed reasons are specified.

## 8. Answer classes and decision

```
answer_class =
  non_answer                  if empty/labels-only
  boilerplate_echo            if boilerplate_echo
  verbatim_evidence           if verbatim_copy
  citation_only_fragment      if citation_only_or_fragment
  grounded_abstention         if grounded_abstention
  ungrounded_abstention       if ungrounded_abstention
  partial_answer             if standalone and not all required facts
  complete_answer            if standalone + all required facts
  standalone_answer          otherwise

answer_usable =
  execution_valid
  and standalone_answer
  and not boilerplate_echo
  and not verbatim_copy
  and not truncated
  and required_facts_matched
  and evidence_support
  and not forbidden_claims
  and citation_policy_accepted
  and not citation_only_or_fragment
  and not ungrounded_abstention

quality_complete = answer_usable   # per D12, current rubric
```

`near_verbatim`, `additional_facts_missing`, `citation_format_warning`, and
`truncation_suspected` are reported diagnostics; only the rules above (plus
selection of strict/tolerant mode) affect usability.

## 9. Required example intent (subject to conflicts)

| Example | Intended v2 decision |
|---|---|
| `C06_q06` | boilerplate_echo; non-answer; not usable |
| `C06_q02` | near_verbatim + header + invalid `[С5]`; not usable |
| `C06_q05` | near_verbatim warning + wrong granularity; not usable |
| `C10_q05` | near_verbatim warning + wrong granularity; not usable |
| `C06_q09` | verbatim_evidence; factual_match true, factual_correctness false, not usable |
| `C12_q03` | verbatim_evidence; same |
| `C11_q01` | numeric; strict not usable; tolerant candidate; manual placement review |
| `C08_q03` | ungrounded_abstention; not usable |

`golden_cases.json` from M4.22 needs mode-qualified completeness and
additional-fact updates before it can be an acceptance oracle (C1/C3).

## 10. Freeze status

**NOT FROZEN / NOT IMPLEMENTATION-READY.** Owner decisions D11–D13 conflict
with or are under-modeled by the M4.22 draft/golden cases. The policy target
above is written, but implementation must wait for owner resolution of C1–C4
and updated golden cases. No code/rubric/history was changed.
