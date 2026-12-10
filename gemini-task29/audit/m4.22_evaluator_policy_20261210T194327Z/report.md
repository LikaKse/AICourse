# Day29 — M4.22 Evaluator Policy v2 Draft

**Status: draft specification only. Not implemented; no historical re-score.**

Read-only preparation. No model/matrix/smoke/inference was run. The active
`evaluation.py`, `eval_rubric.json`, M4.20 results and M4.21 reports were not
modified. No commit/push.

Audit directory:
`gemini-task29/audit/m4.22_evaluator_policy_20261210T194327Z/`

Inputs:
- M4.20 run: `results/m419_ready_20261210T190107Z/`
- M4.21 analysis: `audit/m4.21_quality_analysis_20261210T192940Z/`
- independent evaluator check: `audit/m4.21_independent_evaluator_check_20261210T193953Z/`

---

## 1. Why v2 is needed

The current v1 evaluator is deterministic and reproducible, but it conflates:

- **factual string match** with answer-level correctness;
- **citation presence** with correct citation;
- **low copy coverage** with a standalone answer;
- **usable** with a factually correct evidence/code copy.

Observed consequences in M4.20/M4.21:

| Observation | Data |
|---|---:|
| Factual string match | 30/94 |
| `quality_usable` | 1/94 |
| Only usable cell is an evidence/question echo | `C06_q06` |
| Truncated at 192 tokens | 38/94 |
| Citation failures | 56/94 |
| Copy-suspected | 38/94 |
| Requirement: distinguish verbatim copy from answer | currently not fully |

M4.22 proposes a **versioned policy**, not a change to the active evaluator.

## 2. Proposed v2 at a glance

New independent fields:

- `answer_class`: standalone / partial / verbatim / boilerplate / citation-only
  / grounded abstention / ungrounded abstention / non-answer;
- `standalone_answer`: structural minimum, not just fact matching;
- `boilerplate_echo`: evidence header, question echo, role echo;
- `copy_status`: `none` / `near_verbatim` (0.45–0.50) / `verbatim_copy` (≥0.50);
- `citation_format`: canonical / numeric / Cyrillic / mixed / metadata / none;
- `citation_labels_valid`: every cited label exists in evidence;
- `citation_support`: supported / unsupported / unverifiable (semantic check,
  separate from format);
- `factual_match` vs `factual_correctness`: string match vs standalone answer;
- `partial_answer` vs `complete_answer`;
- `grounded_abstention` vs `ungrounded_abstention`;
- `truncated` (hard) vs `truncation_suspected` (diagnostic).

`answer_usable` requires: execution valid + standalone + no boilerplate + no
hard copy + no truncation + required facts + evidence support + accepted
citation policy + not citation-only + not ungrounded abstention.
`quality_complete` additionally requires all additional facts.

Details: `evaluator_policy_v2_draft.md`.

## 3. Copy threshold analysis

Existing coverage values, threshold sensitivity:

| Threshold | Flagged cells |
|---:|---:|
| **0.50 (current hard)** | **38** |
| **0.475** | **41** |
| **0.45** | **41** |

At 0.45/0.475 the same three cells are added: `C06_q02` (0.4893),
`C06_q05` (0.4903), `C10_q05` (0.4780). All three are already unusable for
other reasons. The next cell, `C05_q05`, is **0.4420** and is not flagged even
at 0.45.

Recommendation: **keep 0.50 as the hard copy threshold; treat 0.45–0.50 as a
`near_verbatim` warning/manual band.** Do not lower the hard threshold just to
catch these cells; use boilerplate/standalone rules for `C06_q06` (0.3544).
0.475 is not a natural boundary in this data.

Details: `copy_detection_analysis.md`.

## 4. Citation policy

Current v1 checks only `[S1]…[S5]` presence. v2 must report:

- **format**: canonical / numeric / Cyrillic / mixed / metadata-only / none;
- **label validity**: cited labels must exist in the evidence;
- **policy mode**: strict (v1-compatible canonical only) or tolerant
  (numeric/Cyrillic normalized if valid);
- **claim support**: separate `supported/unsupported/unverifiable`; presence
  alone is not support;
- **citation-only/fragment**: citations do not make a fragment usable.

`[source:]` is metadata, never a citation. `C06_q02` has `[S1]` plus invalid
`[С5]`; `C11_q01` has numeric `[1]/[2]/[3]` with valid S1–S3 labels. Strict
mode rejects C11 on format; tolerant mode is an explicit opt-in candidate
pending manual content review.

Details: `citation_policy.md`.

## 5. Required examples and v2 decisions

| Example | Current | v2 decision |
|---|---|---|
| `C06_q06` | factual ✓, usable ✓, copy 0.3544 | **boilerplate_echo / non-answer; not usable**; evidence header + question echo; copy threshold cannot catch it |
| `C06_q02` | copy 0.4893, `[S1]` + invalid `[С5]`, missing route/no_parse | **near_verbatim + citation_only_fragment; not usable**; header/echo and invalid label |
| `C06_q05` | copy 0.4903, factual ✗ | **near_verbatim warning + partial/incorrect; not usable**; storage paths vs contents |
| `C10_q05` | copy 0.4780, factual ✗ | same as C06_q05 |
| `C06_q09` | factual ✓, copy 1.0, no citation | **verbatim_evidence; factual_match=true, factual_correctness=false, usable=false** |
| `C12_q03` | factual ✓, copy 1.0, no citation | same; two-line evidence copy is not a synthesized answer |
| `C11_q01` | factual ✓, numeric `[1]`, strict citation fail | **format=numeric, labels valid; strict not usable; tolerant candidate; manual placement check** |
| `C08_q03` | abstained, factual ✗ | **ungrounded_abstention; not usable** (evidence supports facts) |

Additional cases (C05/C09 q01, C05_q02, C07_q04, C05_q05, C03_q08,
C01_q07, C01_q08/C10_q08) and exact expected fields are in
`golden_cases.json` (17 cases).

## 6. Migration plan

`migration_and_comparison_plan.md` defines the future steps, without doing them:

1. Freeze v1 and annotate golden cases.
2. Implement v2 in a separate module/policy; do not edit active v1.
3. Add unit/golden tests.
4. Dual-evaluate the 94 answers **offline** with v1 and v2, sidecar only.
5. Manually adjudicate every usability change.
6. Calibrate thresholds on multiple runs/annotators, not one model/cell.
7. Roll out with a new `eval_version`; never rewrite historical metrics.

## 7. What is not implemented

- No change to `evaluation.py` or `eval_rubric.json`.
- No v2 code, no re-score, no changed M4.20/M4.21 metrics.
- No decision between strict and tolerant citation policy.
- No new thresholds applied to historical results.
- No model/prompt tuning.

## 8. Open decisions for the owner

1. Strict canonical citations vs tolerant numeric/Cyrillic mode.
2. Exact minimum standalone-answer rule (prose tokens/sentence).
3. Is `near_verbatim` a warning or a hard fail?
4. Is claim-level citation support automatic or manual?
5. How to classify code/table answers that contain required strings.
6. Does `quality_complete` require all additional facts?

## 9. Preservation

`checksums.txt` records the source/evaluator/result/M4.21 artifacts used and
all new draft files. `checksums_before.txt` and future comparison records show
that the active evaluator, rubric, M4.20 results and M4.21 reports were not
changed by M4.22.

## 10. Conclusion

The draft v2 policy separates standalone answers, string matches, verbatim
copy, boilerplate, citation quality, partial/full answers and abstention. It
makes `C06_q06` a non-answer, treats the 0.45–0.50 band as a warning, preserves
0.50 as the hard copy threshold, and handles numeric/Cyrillic citations as a
reported format decision rather than silently accepting them.

This is a **specification only**; implementation and historical comparison
remain future work. No fixes or re-runs were performed in M4.22.
