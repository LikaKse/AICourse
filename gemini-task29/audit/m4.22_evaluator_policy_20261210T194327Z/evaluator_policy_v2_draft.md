# Day29 evaluator policy v2 — draft specification

**Status: DRAFT / NOT IMPLEMENTED.** Version id: `day29-eval-policy-v2-draft`.
This document does not change `evaluation.py`, `eval_rubric.json`, historical
results, or the M4.20 run. It is a specification for a future versioned
evaluator and its comparison plan.

## 1. Goals

The v2 policy must distinguish, in separate fields:

1. a **standalone answer** written in the model's own words;
2. a **factual string match** (the required facts are present);
3. **verbatim evidence copy** (even when facts are present);
4. **boilerplate / prompt / evidence-header echo**;
5. **correct vs incorrect citation** (format, valid labels, claim support);
6. a **partial answer** vs a **complete answer**;
7. a **grounded** vs **ungrounded abstention**.

Non-goals: changing the rubric facts, re-scoring the historical run, tuning to
one model, or making `quality_usable` a proxy for scientific correctness.

## 2. Pipeline (conceptual)

```
answer
  -> normalize
  -> structural analysis (boilerplate, prose/code, question echo)
  -> copy analysis (coverage / longest run / hard vs near)
  -> citation analysis (format, labels, validity, support)
  -> abstention analysis (expected vs actual)
  -> fact matching (required + additional)
  -> classification + usability decision
```

Every stage is independently reportable. No single flag silently overrides
all others.

## 3. Structural fields

| Field | Definition |
|---|---|
| `evidence_header_echo` | answer contains evidence metadata lines (`source:`, `section:`, `lines:`, `[Sx]source:`) or an exact evidence header block |
| `question_echo` | the normalized question (or a long verbatim span of it) appears in the answer |
| `role_echo` | answer contains `Вопрос:`, `Ответ:`, system/assistant role markers |
| `boilerplate_echo` | any of the above |
| `prose_token_count` | tokens outside code fences, tables, labels and evidence headers |
| `standalone_answer` | `not boilerplate_echo` AND `prose_token_count >= 8` AND at least one prose sentence that is not the question/code/evidence; code/table may supplement, not replace |
| `code_or_table_only` | non-whitespace content is essentially code/table/labels, below the prose minimum |

The thresholds (8 tokens, question-echo span) are proposals; they must be
calibrated against independent annotations, not a single model.

## 4. Copy status

Use the existing diagnostic:

- normalized 24-character n-grams against all evidence texts;
- `copy_coverage`, `copy_matched_chars`, `copy_longest_run`.

Proposed policy (see `copy_detection_analysis.md` for data):

| Level | Rule | Effect |
|---|---|---|
| `none` | below 0.45 | no copy flag |
| `near_verbatim` | coverage 0.45–0.4999 (with ≥40 matched chars) | diagnostic/manual warning; not a hard fail by itself |
| `verbatim_copy` | coverage ≥0.50 and ≥40 matched chars | hard fail for `answer_usable` |
| `boilerplate_echo` | structural flags | independent hard fail for `standalone_answer` |

0.475 is inside the near band, not a separate hard boundary. It is documented
as a sensitivity point, not a recommended cut-off.

## 5. Citation status

### 5.1 Format

`citation_format` ∈
`{canonical_s, numeric, cyrillic_s, mixed, metadata_only, none}`.

- canonical: `[S1]`–`[S5]` (case-insensitive), the strict default;
- numeric: `[1]`–`[5]`, compatibility variant only;
- cyrillic: `[С1]`–`[С5]`, compatibility variant only;
- metadata: `[source:]` only — **not** a citation;
- mixed: more than one accepted family.

### 5.2 Label validity

`citation_labels` are normalized to S-labels where unambiguous. Every cited
label must exist in the evidence set:

```
valid_labels = cited_labels ∩ evidence_labels
invalid_labels = cited_labels \ evidence_labels
citation_labels_valid = invalid_labels == []
```

This catches `[С5]` when only `[S1]` exists.

### 5.3 Policy modes

| Mode | Canonical | Numeric | Cyrillic | Metadata |
|---|---|---|---|---|
| `strict` (v1-compatible default) | accepted | `format_error` | `format_error` | not a citation |
| `tolerant` (explicit opt-in) | accepted | accepted after normalization if labels are valid | accepted after normalization if labels are valid | not a citation |

A versioned evaluator must report both `citation_format` and
`citation_format_accepted`; it must not hide the format variant. The default
mode should be decided at product level; M4.22 does not choose it silently.

### 5.4 Claim support

Format/label validity is not semantic correctness. v2 must expose:

- `citation_support`: `supported` / `unsupported` / `unverifiable`;
- `citation_support_method`: `rule` / `manual` / `none`.

Automatic claim-level support cannot be guaranteed from the current text-only
evaluator. Default `citation_support=unverifiable` unless a future
claim-citation matcher is added and tested. A mere `[S1]` must not be treated
as proof that the claim is supported.

### 5.5 Citation-only fragment

`citation_only_or_fragment = citations_present AND (not standalone OR required
facts missing)`. This is not a citation success; it is an answer failure.

## 6. Factual match vs factual correctness

Split the fields:

| Field | Meaning |
|---|---|
| `required_facts_matched` | required-fact string/pattern matching (current diagnostic) |
| `additional_facts_matched` | additional facts |
| `factual_match` | all required facts matched (string-level) |
| `factual_correctness` | answer-level correctness: standalone answer + all required facts + no forbidden claims + not an unexpected abstention |
| `partial_answer` | standalone + some but not all required facts |
| `complete_answer` | standalone + all required + all additional facts + no forbidden/abstention |

This deliberately makes `factual_match` true while `factual_correctness` false
for a verbatim evidence/code copy. It preserves the useful string diagnostic
without calling the copy a correct answer.

## 7. Abstention

| Field / state | Meaning |
|---|---|
| `abstention_detected` | explicit refusal phrase |
| `expected_abstention` | evidence cannot support required facts |
| `grounded_abstention` | expected + abstained + no forbidden claims |
| `ungrounded_abstention` | not expected + abstained |
| `abstention_correct` | grounded_abstention, or non-abstained when not expected |

`grounded_abstention` is a usable answer (no factual claims required);
`ungrounded_abstention` is not usable. Current `detect_abstention` patterns
should remain, but the decision must distinguish the two cases. C08_q03 is the
required negative example.

## 8. Truncation

- `truncated = stop_reason == "max_tokens"` (hard).
- `truncation_suspected = answer ends with an unbalanced code fence, ends with
  `**`, or has a mid-word cut` (diagnostic only).
- Do not let the trailing-`**` heuristic alone mark a completed answer as
  truncated; report it as `truncation_suspected` and require manual review
  unless stop_reason is max_tokens.

## 9. Decision model

```
answer_class =
  empty/non_answer            if no prose
  boilerplate_echo            if boilerplate_echo
  verbatim_evidence           if verbatim_copy
  citation_only_fragment      if citation_only_or_fragment
  grounded_abstention         if grounded_abstention
  ungrounded_abstention       if ungrounded_abstention
  partial_answer              if standalone and not all required facts
  complete_answer             if standalone + required + additional
  standalone_answer           otherwise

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

quality_complete = answer_usable and additional_facts_matched
```

`citation_policy_accepted` is mode-dependent (strict/tolerant) and requires
valid labels; `citation_support` remains a separate manual/unverifiable field
unless future claim matching is implemented.

## 10. Required example decisions

| Example | v2 class | v2 usable? | Reason |
|---|---|---|---|
| `C06_q06` | `boilerplate_echo` | **false** | evidence header + question echo; no standalone answer; copy 0.354 does not save it |
| `C06_q02` | `citation_only_fragment` / `boilerplate_echo` | false | 0.4893 near-copy, `[S1]` + invalid `[С5]`, missing route/no_parse, empty answer |
| `C06_q05` | `partial_answer` | false | 0.4903 near-copy warning; storage paths, all required layer facts missing |
| `C10_q05` | `partial_answer` | false | 0.478 near-copy warning; same q05 content error |
| `C06_q09` | `verbatim_evidence` | false | coverage 1.0; factual_match true but not standalone; no citation |
| `C12_q03` | `verbatim_evidence` | false | coverage 1.0; factual_match true but no synthesis/citation |
| `C11_q01` | `standalone_answer` + `citation_format=numeric` | false in strict; candidate in tolerant | labels S1–S3 valid; content mostly correct but `read_text_file` placement needs manual check |
| `C08_q03` | `ungrounded_abstention` | false | evidence contains required facts; model refuses |

These are golden expectations, not a re-score. Exact JSON in
`golden_cases.json`.

## 11. What must not change

- `eval_rubric.json` facts and thresholds are unchanged.
- No historical metric is rewritten or overwritten.
- No model/prompt is tuned to pass v2.
- No single cell or single model determines a threshold.
- v2 will be a new version (`eval_version`), with v1 retained for comparison.

## 12. Open decisions (require product/owner input)

1. Strict canonical citations only, or tolerant numeric/Cyrillic compatibility?
2. Minimum standalone-answer threshold (prose tokens/sentence rule).
3. Whether `near_verbatim` is a warning or a hard fail.
4. Whether claim-level citation support is required automatically or manual.
5. How to treat code-only answers that contain all required strings
   (`factual_match=true`, but not a prose answer).
6. Whether `quality_complete` requires all additional facts or only required.

M4.22 does not implement or choose these silently.
