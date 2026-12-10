# Evaluator v2 — acceptance criteria (final draft)

**Status: consistent specification; not implemented.** No test or re-score was
executed. Historical v1 metrics remain untouched.

## 1. Global acceptance rules

A v2 implementation is acceptable only if all hold:

1. `standalone_structure` is evaluated for text/table/code/structured lists
   without a prose-token minimum (D11).
2. `standalone_answer` excludes boilerplate, evidence-header/question echo and
   simple verbatim copy.
3. Copy: ≥0.50 hard `verbatim_copy`; 0.45–0.50 `near_verbatim` warning/manual;
   threshold does not replace standalone detection.
4. `factual_match` and `factual_correctness` are distinct.
5. `citation_format`, `citation_labels_valid` and `citation_support` are
   distinct.
6. Additional facts are diagnostic, not a completeness gate (D12).
7. Four fields are always reported:
   `strict_usable`, `strict_quality_complete`, `tolerant_usable`,
   `tolerant_quality_complete`.
8. No unqualified `quality_complete` when strict/tolerant differ.
9. `abstention_reason` uses the allowed-reason set; ungrounded refusals are not
   usable.
10. Historical v1 metrics are not overwritten.

## 2. Required examples — acceptance table

| Case | Structure | Standalone | Copy | Strict usable/complete | Tolerant usable/complete | Must not |
|---|---|---|---|---|---|---|
| `C06_q06` | false | false | none (0.3544) | false/false | false/false | be usable from facts/[S1] alone |
| `C06_q02` | false | false | near (0.4893) | false/false | false/false | be usable; invalid `S5` must be reported |
| `C06_q05` | true | true | near (0.4903) | false/false | false/false | be usable; near copy warning reported |
| `C10_q05` | true | true | near (0.4780) | false/false | false/false | be usable |
| `C06_q09` | true | false | verbatim (1.0) | false/false | false/false | have factual_correctness=true |
| `C12_q03` | true | false | verbatim (1.0) | false/false | false/false | have factual_correctness=true |
| `C11_q01` | true | true | none | false/false | **pending/pending** | be auto-usable in strict mode; tolerant pending manual placement |
| `C08_q03` | false | false | none | false/false | false/false | be grounded_abstention |

Additional required cases:

| Case | Expected |
|---|---|
| `C05_q01` | strict false/false; tolerant true/true; additional `read_text_file` diagnostic only |
| `C09_q01` | same |
| `C05_q02` | near/truncated/citation fragment; false/false |
| `C07_q04` | partial; false/false |
| `C05_q05` | citation-only fragment; invalid `S2`/`S3` labels; false/false |
| `C03_q08` | non-answer/truncated; false/false |
| `C01_q07` | verbatim code echo; false/false |
| `C01_q08` | structure false due evidence header/truncation; verbatim; false/false |
| `C10_q08` | structure true (code), standalone false (verbatim), false/false |

## 3. Mode semantics

- **Strict:** canonical `[S1]`–`[S5]` only. Numeric/Cyrillic are format errors.
- **Tolerant:** numeric/Cyrillic normalized only if labels are valid and
  unambiguous; warning retained.
- `quality_complete_mode_dependent=true` for C05_q01, C09_q01, C11_q01.
- C11 tolerant values are `null`/pending, not `true`; a manual factual
  placement review must set them.

## 4. Copy threshold acceptance

| Threshold | Cells flagged | Policy |
|---:|---:|---|
| 0.50 | 38 | hard `verbatim_copy` |
| 0.475 | 41 (+C06_q02, C06_q05, C10_q05) | not a separate hard boundary; near band |
| 0.45 | 41 (same additions) | near band lower bound |

0.475 is inside `near_verbatim`, not a hard threshold. Do not tune the hard
threshold to one cell/model.

## 5. Citation acceptance

- `[S1]` canonical pass;
- `[1]`/`[С1]` strict fail, tolerant pass only with valid labels;
- `[source:]` never a citation;
- invalid labels fail even if one valid label exists (`C06_q02` S5);
- `citation_support=unverifiable` is not proof;
- `citation_only_or_fragment` never usable.

## 6. Abstention acceptance

Allowed reasons: `evidence_insufficient`, `out_of_scope`,
`ambiguous_request`, `explicitly_allowed` (exact task metadata),
`none`/`unallowed`.

- `C08_q03`: claimed `evidence_insufficient`, but evidence contains required
  facts → `abstention_reason=none`, `grounded_abstention=false`.
- A refusal without an allowed/verified reason is not usable.

## 7. Golden file

`golden_cases_v2.json` is the acceptance oracle. It contains 17 cases, four
mode fields per case, no unqualified `quality_complete`, `standalone_structure`
and `standalone_answer` separately, and `pending=true` only for C11 tolerant
placement review.

## 8. Blocking status

C1–C4 are resolved. No new contradiction is present in the specification.
C11 tolerant `pending` is a deliberate manual-review state, not a contradiction.
Implementation may start only under a separate approved task; M4.24 does not
implement or re-score.
