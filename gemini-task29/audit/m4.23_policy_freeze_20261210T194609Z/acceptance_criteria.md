# Evaluator v2 acceptance criteria

**Status: draft acceptance oracle; BLOCKED on owner conflicts C1–C4.**
No test or re-score was executed.

## 1. Hard acceptance rules

A v2 implementation is not acceptable unless all of these hold:

1. **C06_q06** is **not usable**; classified as `boilerplate_echo` /
   non-answer. Its `[S1]` and 0.3544 copy coverage cannot make it usable.
2. **C06_q02** is **not usable**; near-verbatim (0.4893) + evidence header +
   invalid `S5` + missing `route`/`no_parse` are reported.
3. **C06_q05** and **C10_q05** are **not usable**; near-verbatim warnings
   (0.4903, 0.4780) are reported, and the q05 content error is decisive.
4. **C06_q09** and **C12_q03** have `factual_match=true` but
   `factual_correctness=false`, `answer_usable=false`, `copy_status=verbatim_copy`.
5. **C11_q01** reports `citation_format=numeric`, valid S1–S3 labels,
   `citation_support=unverifiable`; strict mode is not usable; tolerant mode is
   a candidate pending manual placement review.
6. **C08_q03** is `ungrounded_abstention` and not usable.
7. A standalone answer is mandatory; boilerplate/evidence-header/question echo
   is never standalone.
8. Copy coverage ≥0.50 is hard verbatim; 0.45–0.50 is `near_verbatim` warning,
   not a hard fail by itself.
9. `factual_match` and `factual_correctness` are distinct fields.
10. Citation format, label validity and claim support are distinct fields.
11. `[source:]` never satisfies a citation.
12. Historical v1 metrics are not overwritten; v2 is a sidecar/version.

## 2. Exact required example table

| Case | Must be | Must not be |
|---|---|---|
| `C06_q06` | boilerplate_echo, standalone=false, usable=false | usable because facts/citation match |
| `C06_q02` | near_verbatim, citation fragment, invalid S5, usable=false | usable |
| `C06_q05` | near_verbatim warning, partial/incorrect, usable=false | usable |
| `C10_q05` | near_verbatim warning, partial/incorrect, usable=false | usable |
| `C06_q09` | verbatim_copy, factual_match=true, factual_correctness=false, usable=false | factual_correctness=true |
| `C12_q03` | verbatim_copy, factual_match=true, factual_correctness=false, usable=false | factual_correctness=true |
| `C11_q01` | numeric format, labels valid, strict usable=false, tolerant candidate | silently reclassified canonical |
| `C08_q03` | ungrounded_abstention, usable=false | grounded abstention |

## 3. Case details and current evidence

| Case | Current signal | Expected v2 |
|---|---|---|
| C06_q06 | factual ✓, usable ✓, copy 0.3544, citation ✓ | boilerplate echo; **not usable** |
| C06_q02 | copy 0.4893, `[S1]` + `[С5]`, missing route/no_parse | near-copy + invalid label + fragment; **not usable** |
| C06_q05 | copy 0.4903, storage paths | near warning; wrong granularity; **not usable** |
| C10_q05 | copy 0.4780, storage paths | near warning; wrong granularity; **not usable** |
| C06_q09 | factual ✓, copy 1.0, no citation | verbatim; factual_match only; **not usable** |
| C12_q03 | factual ✓, copy 1.0, no citation | verbatim; factual_match only; **not usable** |
| C11_q01 | factual ✓, numeric `[1]`, strict citation fail | strict fail; tolerant candidate; manual placement |
| C08_q03 | abstained, factual ✗ | ungrounded abstention; **not usable** |

## 4. Threshold acceptance

- 0.50 hard copy: exactly 38 cells in the reference run (for information, not
  a target).
- 0.475 and 0.45 would add `C06_q02`, `C06_q05`, `C10_q05`; those additions
  are already unusable for other reasons. The hard threshold remains **0.50**.
- 0.45–0.50 is a warning band, not a hard fail.
- No threshold may be tuned to a single model or to the sole usable cell.

## 5. Acceptance tests to add later

- Golden cases (17) with expected fields and mode-qualified completeness.
- Citation format/label tests:
  - `[S1]` canonical pass;
  - `[1]` strict fail / tolerant pass if valid;
  - `[С1]` strict fail / tolerant pass if valid;
  - `[source:]` never a citation;
  - `[S5]` invalid when evidence has only S1.
- Copy tests: 0.45, 0.475, 0.50 boundaries, hard vs near.
- Standalone/boilerplate tests: C06_q06, C06_q02, code/table cases.
- Factual split tests: C06_q09, C12_q03, C10_q08.
- Abstention tests: C08_q03, grounded examples when available.
- Truncation tests: max_tokens vs trailing `**`.
- No-regression tests on valid standalone answers (manual sample).

## 6. Blocking conflicts before these criteria can be final

- **C1:** D12 (additional facts not required) vs M4.22 draft/golden:
  `C05_q01`/`C09_q01` have `quality_complete=false` although only an
  additional fact is missing. Under D12 they would be complete in tolerant
  mode. Owner must confirm the golden expectation.
- **C2:** D11 (code/table allowed) vs M4.22 draft prose-only standalone and
  golden `C01_q08`/`C10_q08` `standalone=false`. Code/table cases must be
  re-annotated; they remain non-usable only because they are verbatim.
- **C3:** `C11_q01` golden has `strict_usable=false` but
  `quality_complete=true`; completeness must be mode-qualified.
- **C4:** D13 allows “other explicitly specified reason” for abstention; no
  `abstention_reason` field exists in the draft/golden schema.

**Acceptance is not signed off until C1–C4 are resolved by the owner.** No
historical metrics were changed.
