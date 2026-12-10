# Evaluator v2 — implementation plan

**Status: specification resolved; implementation NOT started.**

No evaluator code, rubric, prompts, config, tests, M4.20 results or M4.21–M4.23
artifacts were modified. No model/matrix/smoke/inference/dual-evaluation was
run. No commit/push.

Golden oracle: `golden_cases_v2.json`.

## 1. Preconditions (all resolved)

- C1: additional facts do not gate completeness.
- C2: code/table allowed; no prose-token minimum; structure and copy separate.
- C3: four mode-specific usability/completeness fields.
- C4: explicit `abstention_reason` with allowed reasons.

## 2. Versioning

- Keep active `day29-m4.6-v1` untouched.
- Add a separate v2 implementation, e.g. `evaluation_v2.py` and
  `eval_policy_v2.json`.
- New `eval_version = day29-eval-policy-v2`.
- v2 writes a sidecar; never rewrites historical `runs.jsonl`, `metrics.json`,
  `summary.json` or audit reports.

## 3. Field sequence

1. `answer_class`, `standalone_structure`, `standalone_answer`,
   `boilerplate_echo`, `evidence_header_echo`, `question_echo`.
2. `copy_status` (`none`/`near_verbatim`/`verbatim_copy`), coverage/matched/longest.
3. citation: `citation_format`, normalized labels, invalid labels, validity,
   support, strict/tolerant acceptance.
4. factual: required/additional matched, `factual_match`, `factual_correctness`,
   partial/complete.
5. abstention: claimed/verified reason, source, grounded.
6. decisions: four mode fields; no unqualified completeness.

## 4. Implementation rules

- `standalone_structure` is structural and copy-independent.
- `standalone_answer` = structure AND not boilerplate/echo AND not verbatim.
- Code/table is allowed; it is not rejected for being code.
- `verbatim_copy` (≥0.50) hard-fails standalone/usable.
- `near_verbatim` (0.45–0.50) is a warning/manual flag, not a hard fail alone.
- Additional facts are diagnostics; completeness = mode-specific usable.
- Strict/tolerant citation mode is explicit; never silent.
- `citation_support` default `unverifiable`; presence is not support.
- Abstention requires an allowed/verified reason.

## 5. Tests (future)

- All 17 golden cases, including:
  - C06_q06 boilerplate false positive;
  - C06_q02 near 0.4893 + invalid S5;
  - C06_q05 0.4903 / C10_q05 0.478 near warnings;
  - C06_q09 / C12_q03 factual_match vs factual_correctness;
  - C11_q01 strict false / tolerant pending;
  - C08_q03 ungrounded abstention.
- Boundary tests at 0.45/0.475/0.50.
- Citation format/label/source tests.
- Code/table structure vs copy tests (C10_q08).
- Strict/tolerant mode tests; no unqualified quality_complete.
- Abstention reason tests.
- Truncation `max_tokens` vs `**` heuristic.
- No-regression sample of valid answers.

## 6. Offline comparison (future)

- Re-score M4.20 answers with v1 and v2 read-only.
- Sidecar only; v1 metrics remain immutable.
- Report every strict/tolerant decision change, copy near-band additions,
  citation format changes, and factual_match/correctness splits.
- Manually adjudicate every usability flip, including C11 tolerant pending.

## 7. Calibration / anti-tuning

- Validate on multiple runs and independent annotations, not one model or cell.
- Keep 0.50 hard / 0.45–0.50 near unless independent evidence changes it.
- Do not tune prompts/rubric to pass a threshold.
- Freeze thresholds before comparison; report sensitivity.

## 8. Rollout

- Product owner chooses default mode (strict or tolerant).
- Versioned reports; no history rewrite.
- README updated to describe v1/v2 and immutable history.
- Independent sign-off before activating v2.

## 9. Definition of done

- All acceptance criteria pass.
- Golden + unit tests pass.
- Dual comparison sidecar published, no history rewrite.
- Manual adjudication complete for all usability flips.
- Independent review approves the measurement policy.

## 10. Start condition

Implementation may start only under a separate approved task after this spec is
accepted. M4.24 does not implement or re-score.
