# M4.21b — Independent evaluator verification and disputed-example classification

**Mode:** read-only. No matrix/model/tokenizer/inference was run. No result,
rubric, code, plan, manifest or previous audit file was modified. Only new
files were created in this audit directory.

Audit directory:
`gemini-task29/audit/m4.21_independent_evaluator_check_20261210T193953Z/`

Source run:
`gemini-task29/results/m419_ready_20261210T190107Z/`

---

## 1. Question

The M4.21 analysis reported 30/94 factual, 1/94 usable, 38 truncations, 56
citation failures and 38 copy-suspected cells. This follow-up asks:

1. Can the evaluator output be reproduced independently from raw answers +
   evidence?
2. Are the citation, truncation, copy and usability rules implemented and
   applied consistently?
3. Do human classifications of disputed examples agree with the evaluator, or
   reveal concrete measurement gaps?

---

## 2. Reproduction result

I re-ran `evaluation.evaluate_answer()` for all 94 planned cells using:
- the raw `answer.txt`;
- the same question/prompt/stop reason/completion tokens;
- evidence loaded from the pinned Day28 retrieval with the cell's `top_k`;
- the unchanged `eval_rubric.json`.

Result: **94/94 cells reproduced, 0 field mismatches** across the full quality
object (all 36 fields per cell). `quality_usable` and `quality_complete` are
identical; no stale or hand-edited metrics.

Independent checks:

| Check | Result |
|---|---|
| Reproduction of stored `quality` | **0 mismatches / 94 cells** |
| Citation-compliance rule | 0 mismatches |
| Truncation rule (`max_tokens` or trailing `**`) | 0 mismatches |
| Copy metrics (independent 24-char n-gram implementation) | 0 mismatches / 94 |
| `quality_usable` logical recomputation from stored fields | 0 mismatches |
| `quality_complete` logical recomputation | 0 mismatches |
| Aggregate counts/rates vs M4.21 `quality_summary.json` | match |
| `summary.json` factual=30, usable rate=0.0106 | match |

Data: `evaluator_reproduction.json`, `copy_metric_verification.json`,
`evaluator_edge_cases.json`, `aggregate_verification.json`.

**Conclusion:** the evaluator is deterministic and the M4.21 numbers are not
an aggregation/reporting error. `quality_accuracy = 0.0106` is indeed the
usable rate (1/94), not factual accuracy (30/94 = 31.9%).

---

## 3. Evaluator edge cases found

### 3.1 Citation matching is presence-only and strict

`CITATION_RE = re.compile(r"\[S[1-5]\]", re.IGNORECASE)` accepts only
`[S1]…[S5]`-shaped markers. It does **not** verify that the cited label
supports the claim. In 28 cells a citation is present but required facts are
missing; citation compliance alone does not make an answer grounded.

56 citation failures decompose as:

| State | Cells |
|---|---:|
| No marker at all | **48** |
| Numeric `[1]` only | **5** |
| Cyrillic `[С1]`-style only | **2** |
| `[source:]` header only | **1** |

Eight failures are therefore **format variants**, not necessarily absent
citations. Whether to accept them is a rubric/product decision; the current
prompt explicitly requires `[S1]…[S5]`, so this is model non-compliance under
the current rule, not a proven evaluator defect.

### 3.2 Copy threshold near-misses

The copy rule is 24-char n-grams, ≥50% coverage, ≥40 matched chars. It
reproduces exactly. The manual sample found:

- `C06_q06` — the only `quality_usable` cell — has coverage **0.354** and is an
  evidence-header + question echo; below threshold, so not flagged. This is a
  **probable usability false positive**.
- `C06_q02` — evidence echo with coverage **0.4893**, just below 0.50; it is
  correctly unusable for missing facts, but the copy flag is a near-threshold
  **false negative**.
- `C06_q05` coverage 0.4903, `C10_q05` 0.478: also near threshold, but both
  factual=false and unusable for missing facts.

The copy metric is diagnostic; it should not be read as proof of misconduct
without manual review. Sampled high-coverage cases are verbatim evidence.

### 3.3 Truncation heuristic

`truncated = stop_reason == "max_tokens" or answer.rstrip().endswith("**")`.
All 38 stored truncations are real `stop_reason=max_tokens` with
`completion_tokens=192`; the trailing-`**` branch fires on only one answer
(`C07_q01`), which is also a real max-token truncation. No false positive from
this heuristic was found in the run.

### 3.4 Abstention

Only one abstention (`C08_q03`) and it is incorrect: evidence contains the
required facts, but the model refused. The evaluator flags it; human review
agrees.

### 3.5 Factual matching can count code/evidence, not answers

Several verbatim code/evidence copies have `factual_correctness=true`
(`C06_q09`, `C12_q03`, `C01_q08`, `C10_q08`, `C01_q07`) because required strings
are present; all are `usable=false`. This is not a usability error, but it
shows why `factual_correctness` is not answer quality.

---

## 4. Manual classification of disputed examples

16 cells were manually classified (details in `manual_classification.md` /
`manual_classification.json`):

| Alignment | Count | Examples |
|---|---:|---|
| Agree with evaluator usability/quality | **11** | C05_q02, C07_q04, C05_q05, C06_q09, C03_q08, C01_q07, C12_q03, C08_q03, C07_q01, C01_q08, C10_q08 |
| Probable usability false positive | **1** | C06_q06 |
| Citation-policy gap (content mostly correct, strict `[S1]`) | **3** | C11_q01, C05_q01, C09_q01 |
| Copy-threshold caveat (usable verdict still correct) | **1** | C06_q02 |

Key examples:

- **`C06_q06`** — only usable cell. It repeats the evidence header, the
  `## Профиль B` section, the preference line and the question; no independent
  answer. Human: non-answer; evaluator: usable/complete. **Probable false
  positive**, needs rubric review.
- **`C11_q01` / `C05_q01` / `C09_q01`** — mostly correct three-server
  summaries, but citations use `[1]`/`[2]`/`[3]`; strict rubric rejects.
  `C11` additionally places `read_text_file` under `catalog`. Human: mostly
  correct/incomplete; evaluator: factual true, unusable. This is a **policy
  gap**, not a data error.
- **`C06_q09` / `C12_q03` / `C01_q08` / `C10_q08`** — verbatim evidence/code,
  factual=true due string matching, usable=false. Human agrees unusable.
- **`C05_q02` / `C07_q01`** — truncated evidence/code echoes; human and
  evaluator agree.
- **`C07_q04`** — mentions `fetched_at` but omits `observed_at`; human partial/
  incorrect, evaluator false.
- **`C05_q05`** — answers storage paths, not layer contents; human incorrect,
  evaluator false.
- **`C08_q03`** — incorrect abstention; both reject.
- **`C03_q08`** — degenerate repetition to cap; both reject.

**Sampling limitation:** 16 cells, not all 94; human labels are this review's
judgment, not a second independent annotator. High-coverage copy flags were
sampled, not fully adjudicated.

---

## 5. What this confirms / what remains

### Confirmed

1. The M4.21 evaluator output is exactly reproducible; no aggregation or
   stale-metric bug.
2. Aggregate counts and `quality_accuracy=0.0106` are correct and mean usable
   rate, not factual accuracy.
3. The main low-quality drivers remain model behavior (omission, evidence/code
   echo, verbosity/truncation, citation-format noncompliance) under strict
   prompts and a 192-token cap — not evidence-insufficiency or infrastructure.
4. Citation failures are mostly no marker (48/56); 8 are format variants.
5. Copy detection is mostly correct; sampled high-coverage cases are verbatim.
6. `quality_usable` has at least one concrete false-positive candidate
   (`C06_q06`) and copy threshold near-miss cases around 0.48–0.49.

### Not proven / unresolved

- Is `C06_q06` an evaluator bug or an accepted rubric limitation? Needs a
  documented rubric decision and a second reviewer.
- Should `[1]`/`[С1]` count as citations? Product/rubric decision; no change
  made.
- Are all 38 copy flags semantically unacceptable? Only a sample was reviewed.
- How many other usability false positives exist outside the 16-sample set?
  Unknown without full manual review.
- Whether factual string matching on copied code is desirable; value is
  limited for answer quality.
- Statistical stability of model/prompt differences; still one run per cell.

---

## 6. Recommendations for evaluator verification (no changes now)

1. Add a **versioned** evaluator decision for citation formats; if tolerant,
   accept `[1]`/`[С1]` and re-score under a new `eval_version`.
2. Add **boilerplate/prompt-echo detection** (`source:`, `section:`,
   `Вопрос:`, `Ответ:` and evidence header repeats) or a minimum standalone
   answer check; review `C06_q06`.
3. Lower/examine the copy threshold sensitivity around 0.45–0.50; `C06_q02`/
   `C06_q05` are near-misses.
4. Keep factual correctness separate from usability; label copied code as
   “required strings present” rather than implying answer quality.
5. Perform a **second independent manual annotation** of at least all
   `quality_usable` and near-usable cells before treating usability as an
   outcome metric.
6. Verify citation **correctness** (does `[Sx]` actually support the claim),
   not only presence, if the rubric requires grounded citations.

---

## 7. Preservation

`checksums_before.txt` and `checksums_after.txt` show:

- source run, plan/manifest, rubric, evaluator/prompts: **0 changes**;
- M4.21 artifacts: **0 changes**;
- only new files in this audit directory.

No answers or metrics were rewritten; no commit/push.

## 8. Status

**Verification complete.** Evaluator reproduction is exact; one probable
usability false positive and several policy/threshold caveats are documented.
No evaluator-wide failure is proven; the low-quality conclusion of M4.21
stands, with a narrower measurement caveat around citations, copy threshold and
the sole usable cell.
