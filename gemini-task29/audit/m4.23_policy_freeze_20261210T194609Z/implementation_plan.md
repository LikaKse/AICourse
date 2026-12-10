# Evaluator v2 implementation plan

**Status: BLOCKED on owner conflicts C1–C4. No implementation started.**

This plan is future work only. It does not modify `evaluation.py`,
`eval_rubric.json`, prompts, config, tests, M4.20 results or M4.21/M4.22
artifacts. No dual-evaluation or re-score is performed.

## 1. Preconditions

Do not start implementation until the owner resolves:

1. **C1** additional facts vs completeness (D12).
2. **C2** code/table standalone rule (D11) and affected golden cases.
3. **C3** mode-qualified `quality_complete` in golden cases.
4. **C4** explicit abstention reasons beyond insufficient evidence (D13).

Also update the M4.22 golden cases so they express owner decisions and
mode-specific expectations.

## 2. Versioning

- Keep `day29-m4.6-v1` active and immutable.
- Add a separate v2 module/policy, for example `evaluation_v2.py` and
  `eval_policy_v2.json`.
- New `eval_version` string; never overwrite v1 metrics.
- New reports/sidecars only; historical `runs.jsonl`, `metrics.json`,
  `summary.json` remain untouched.

## 3. Field implementation order

1. Structural fields: `answer_class`, `standalone_answer`, `boilerplate_echo`,
   `evidence_header_echo`, `question_echo`, `content_kind`.
2. Copy fields: `copy_status`, `near_verbatim`, hard `verbatim_copy`.
3. Citation fields: format, normalized labels, invalid labels, label validity,
   support status/method, strict/tolerant mode.
4. Factual split: `required_facts_matched`, `additional_facts_matched`,
   `factual_match`, `factual_correctness`, partial/complete.
5. Abstention: `abstention_reason`, grounded/ungrounded.
6. Decision: `answer_usable`, `quality_complete`.

Keep v1 fields available for comparison.

## 4. Golden and unit tests

After golden updates:

- 17 M4.22 cases with expected v2 fields; no single unqualified
  `quality_complete` where strict/tolerant differ;
- copy boundaries 0.45/0.475/0.50;
- citation formats, invalid labels, source metadata;
- boilerplate/question echo;
- code/table standalone cases under D11;
- factual match vs correctness (C06_q09/C12_q03/C10_q08);
- abstention grounded/ungrounded;
- truncation max_tokens vs trailing `**`;
- no-regression sample of valid answers.

## 5. Offline comparison (future, after implementation)

- Re-score the 94 M4.20 answers with v1 and v2 **read-only**.
- Produce a separate `v2_sidecar.json` and comparison report.
- Do not rewrite M4.20/M4.21 metrics.
- Report every decision flip with reason:
  - usable→not usable (e.g., C06_q06);
  - not usable→usable candidates (C11_q01 tolerant);
  - factual_match/factual_correctness changes;
  - copy near-band and citation format differences.
- Manually adjudicate every usability flip.

## 6. Calibration and anti-tuning

- Use multiple runs/annotators; do not calibrate to one model or one cell.
- Keep 0.50 hard / 0.45–0.50 near unless independent evidence supports a change.
- Do not tune prompts/rubric to make a threshold pass.
- Freeze thresholds before the comparison; report sensitivity, not just a
  single score.

## 7. Rollout

- Product owner chooses strict vs tolerant citation mode.
- Write new `eval_version`; keep v1 reports.
- Update README to describe v1/v2 differences and that history is immutable.
- No commit/push in this planning stage.

## 8. Definition of done (future)

- All acceptance criteria in `acceptance_criteria.md` pass, with C1–C4
  resolved.
- Golden cases and unit tests pass.
- v1/v2 comparison is published as a sidecar; no historical rewrite.
- Independent review signs off the measurement policy.
- No model/matrix run is required for implementation testing.

## 9. Current status

Blocked. The only next action is owner resolution of C1–C4 and a golden-case
update; M4.23 does not implement anything.
