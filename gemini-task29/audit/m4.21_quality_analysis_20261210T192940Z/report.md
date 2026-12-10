# Day29 — M4.21 Read-only Quality Analysis

**Scope:** completed M4.20 matrix, 94 planned cells + 26 overflow.

**Read-only:** no matrix/model/tokenizer/inference was run; no result, rubric,
plan, manifest, code, test or config was modified. Analysis ran only on
`runs.jsonl`, `summary.json`, per-cell artifacts, `eval_rubric.json`,
`evaluation.py` and prompt files.

Audit directory:
`gemini-task29/audit/m4.21_quality_analysis_20261210T192940Z/`

---

## 1. Integrity of the 94 results

| Check | Result |
|---|---|
| Journal rows | 120 (120 unique) |
| Planned rows | 94 |
| Overflow rows | 26 |
| `completed_valid` | 94 |
| `failed` / `timeout` / `interrupted` / `guard_interrupted` | 0 / 0 / 0 / 0 |
| Planned cells with all four artifacts | 94/94 |
| Missing artifacts | none |
| `summary.json` / `progress.json` / `runs.jsonl` consistent | yes |
| Symlinks / hard links / `.tmp` in run dir | 0 / 0 / 0 |
| Source plan / run_meta hashes | unchanged (`a69ab73f…`, `4679e6fd…`) |

All 94 planned cells have `answer.txt`, `metrics.json`, `stdout.txt`,
`stderr.txt`; all metrics parse. The run is complete and internally consistent.
Machine-readable: `integrity.json`, `source_run_files.sha256`.

---

## 2. Headline metrics

| Metric | Value |
|---|---:|
| Factual correctness | **30/94 = 31.9%** |
| `quality_usable` | **1/94 = 1.06%** |
| `quality_complete` | **1/94 = 1.06%** |
| `quality_not_computed` | 0 |
| `quality_accuracy` (usable rate) | **0.0106** |
| Truncated (`max_tokens`) | **38/94 = 40.4%** |
| Citation failure | **56/94 = 59.6%** |
| Evidence-copy suspected | **38/94 = 40.4%** |
| Citation-only/fragment | **28/94** |
| Manual-review flag | **93/94** |
| Missing required facts (any) | **64/94** |
| Missing additional facts (any) | **74/94** |
| Abstained | 1 |
| Evidence insufficient | **0** |

**Important:** `quality_accuracy` is `quality_usable / quality_evaluated`
(1/94), **not** factual accuracy. Factual correctness is 30/94 = 31.9%.
`factual_correct` and `quality_usable` are different: 29 cells are factually
correct but unusable.

Data: `quality_summary.json`.

---

## 3. Model comparison

| Model | Planned n | Factual | Usable | Truncated | Citation fail | Copy | Avg completion tokens |
|---|---:|---:|---:|---:|---:|---:|---:|
| SmolLM2-360M Q4_K_M | 22 | 10 (45.5%) | 0 | **20 (90.9%)** | **18 (81.8%)** | **16 (72.7%)** | 181.1 |
| Qwen2.5-0.5B Q4_K_M | 36 | 11 (30.6%) | **1 (2.8%)** | 11 (30.6%) | **18 (50.0%)** | 15 (41.7%) | 99.6 |
| Qwen2.5-0.5B Q8_0 | 36 | 9 (25.0%) | 0 | 7 (19.4%) | 20 (55.6%) | 7 (19.4%) | 84.0 |

Planned counts are unequal because 26 overflow cells are distributed
unevenly; rates are descriptive, not a balanced comparison.

- **SmolLM2** has the highest factual rate but is unusable: 91% truncation, 82%
  citation failure, 73% copy. It often emits long evidence echoes until the
  192-token cap.
- **Qwen Q4** has the only usable cell and the lowest truncation among Qwen
  models; its citation failure is 50% and copy 42%.
- **Qwen Q8** has the lowest factual rate and no usable cell. It truncates less
  and copies less, but misses required facts/citations more often. More
  quantization is **not** associated with better quality here.

Full model × question data: `model_comparison.json`.

### Most problematic model/question combinations

- SmolLM2 + q05/q10/q01: factual strings sometimes present, but answers are
  evidence/code echoes, heavily truncated and without citations.
- SmolLM2 q06/q08: 4/4 and 3/3 truncated, copy 4/4 and 2/3.
- Qwen Q4 q02: 0/4 factual, 3/4 truncated, 4/4 citation-only/fragment.
- Qwen Q4 q04/q05: 0 factual; q04 misses `observed_at`, q05 answers storage
  paths instead of contents.
- Qwen Q8 q02/q04/q05/q07: 0 factual in the available cells; q08 factual 3/4
  but 3/4 copy.
- q06 is the only question with a usable cell (Qwen Q4, P2) — and that cell is
  an evidence/question echo (see manual review S1), not a clean answer.

---

## 4. Prompt comparison

| Prompt | n | Factual | Usable | Truncated | Citation fail | Copy | Avg chars |
|---|---:|---:|---:|---:|---:|---:|---:|
| P1 | 50 | 12 (24.0%) | 0 | 22 (44.0%) | 29 (58.0%) | 17 (34.0%) | 261.8 |
| P2 | 44 | 18 (40.9%) | 1 (2.3%) | 16 (36.4%) | 27 (61.4%) | 21 (47.7%) | 309.6 |

P2 − P1: factual **+16.9 pp**, usable **+2.3 pp**, truncation **−7.6 pp**,
copy **+13.7 pp**, citation failure **+3.4 pp**.

**Confirmed (descriptive):** P2 is associated with more factual matches and
less truncation, but also more evidence copying; the only usable cell is P2.
**Hypothesis:** P2's "use only evidence" wording encourages verbatim reuse,
while P1's "own words" wording reduces copy but also factuality. This is a
prompt-design trade-off; one run cannot establish causality.
Data: `prompt_comparison.json`.

---

## 5. Question-level results

| Question | n | Factual | Usable | Trunc | Citation fail | Copy | Citation-only |
|---|---:|---:|---:|---:|---:|---:|---:|
| q01 mcp_servers | 9 | 5 (55.6%) | 0 | 3 | 7 (77.8%) | 4 | 2 |
| q02 tool_routing | 8 | **0** | 0 | 4 | 3 | 2 | 5 |
| q03 task_errors | 6 | 2 (33.3%) | 0 | 4 | **6 (100%)** | 3 | 0 |
| q04 fetched_at | 5 | **0** | 0 | 1 | **5 (100%)** | 1 | 0 |
| q05 memory_layers | 9 | **0** | 0 | 2 | 4 | 3 | 5 |
| q06 profile_b | 12 | 5 (41.7%) | **1** | 8 (66.7%) | 4 | 7 (58.3%) | 5 |
| q07 intent | 12 | 3 (25.0%) | 0 | 2 | 8 (66.7%) | 3 | 3 |
| q08 content_text | 11 | 7 (63.6%) | 0 | 5 | 5 | 7 (63.6%) | 3 |
| q09 demo_observations | 11 | 3 (27.3%) | 0 | 6 | 4 | 4 | 5 |
| q10 model_payload | 11 | 5 (45.5%) | 0 | 3 | 10 (90.9%) | 4 | 0 |

**Most problematic:** q02, q04, q05 have **0 factual cells**; q03/q04/q10 have
citation failure ≥90–100%; q06/q08/q09 are dominated by truncation/copy.
**Best factual rate:** q08 (63.6%) and q01 (55.6%), but neither has a usable
cell because of copy/citation/truncation.

---

## 6. Truncation analysis

- **38/38 truncated cells have `stop_reason=max_tokens` and exactly
  `completion_tokens=192`** (`config.MAX_OUTPUT_TOKENS`).
- No planned cell exceeded its prompt budget: `prompt_tokens` 250–1808, all
  within plan budget; no context overflow. Truncation is an **output-cap /
  verbosity** issue, not an input/context failure.
- Truncated answers average **445.6 chars** vs **174.7** for non-truncated;
  average completion 192 vs 58.9.
- Distribution: Smol **20/22**, Qwen Q4 11/36, Qwen Q8 7/36; P1 22/50,
  P2 16/44; C03/C04 (Smol 2048) **100%**.
- Truncated cells are factually correct 15/38 (39.5%) vs 15/56 (26.8%) among
  non-truncated: truncation often happens after enough facts/code were copied,
  which makes factual matching look better while the answer is still unusable.
- Examples: Smol q08 repeats the question to the cap; Qwen q02 stops in the
  middle of an evidence table.

**Attribution:** model verbosity/evidence echo + output cap and prompt
("short") not being followed. Not Guard/infrastructure.

---

## 7. Citation failure analysis

All 94 cells require citations (`citations_required=true`). 56 fail:

| Citation state | Cells |
|---|---:|
| No citation marker at all | **48** |
| Numeric label `[1]`/`[2]` only (no `S`) | 5 |
| Cyrillic `[С1]`-style label | 2 |
| Source header only, no `[Sx]` | 1 |

- 38 cells have at least one canonical `[S1]…[S5]`; all pass citation
  compliance.
- 28 cells are `citation_only_or_fragment`: they contain a citation or source
  header but miss required facts; they are fragments, not complete answers.
- **Evidence insufficiency: 0.** `evidence_support=false` and
  `evidence_required_missing` occur in no cell; the supplied context contains
  the required terms. Citation failures are not retrieval failures.
- 8/56 failures are **format variants** (`[1]`, `[С1]`, source header) that a
  tolerant parser might accept; 48 have no marker. This is a model/prompt
  compliance issue under the current explicit `[S1]` instruction. Whether the
  evaluator should accept alternatives is a rubric/product decision, **not** a
  proven evaluator bug.
- Three near-usable q01 cells (`C05`, `C09`, `C11`) are factual and have no
  truncation/copy/required-fact failure; their only blocker is numeric `[1]`
  citation format. They would likely become usable under a tolerant citation
  parser; this needs manual/rubric review (see S2).

---

## 8. Evidence-copy analysis

- 38 cells flagged; coverage 0.546–1.0 (median 0.81); 12 cells ≥0.90.
- 25/38 are also factually correct; copy often preserves required strings and
  code, which is why factual correctness alone is misleading.
- Manual samples confirm verbatim reuse:
  - `C06_q09` = evidence bullet list, coverage 1.0, factual ✓, unusable;
  - `C10_q08` = code block copied verbatim, coverage 0.9665;
  - `C12_q03` = two-line evidence summary, coverage 1.0;
  - `C03_q05` = one sentence repeated, coverage 0.9831, factual ✗.
- The **only** `quality_usable` cell (`C06_q06`) has copy coverage 0.354,
  below the 0.50 threshold, and is an evidence-header + question echo. This is
  a likely **false negative of copy detection / false positive of usability**
  (manual review S1), not a proven bug in all cases.
- `evidence_copy_suspected` is a diagnostic, not proof of misconduct; sampled
  cases support it, but not all 38 were manually adjudicated.

---

## 9. Confirmed facts, hypotheses, and manual-review items

### Confirmed by data

1. Execution is complete and clean: 94/94, no failed/timeout/guard/evidence
   failures.
2. Factual correctness 30/94 and usability 1/94; 29 factual cells are unusable.
3. 38 cells hit the 192-token output cap; all are `max_tokens`, none context
   overflow.
4. 56 cells fail citation compliance; 48 have no citation marker, 5 numeric
   labels, 2 Cyrillic labels, 1 source header.
5. 38 cells are evidence-copy suspected; sampled cells are verbatim evidence
   lists/code, not synthesis.
6. q02, q04, q05 have zero factual cells; q03/q04/q10 have ≥90–100% citation
   failure.
7. SmolLM2 has the highest truncation/copy/citation-failure rates; Qwen Q4 has
   the only usable cell.

### Hypotheses (need a controlled follow-up or manual review)

1. P2's evidence-only wording increases factual matching but also copying;
   P1's "own words" reduces copying but reduces factual matching. Single run,
   no ablation.
2. q05 failures reflect prompt/question comprehension ("what is stored" vs
   "where stored"), not missing evidence; a question-specific instruction
   could help.
3. The `quality_usable` metric has a false positive in `C06_q06`: evidence/
   question echo passes because copy coverage is below 0.50. Needs rubric
   review; not established for other cells.
4. Numeric/Cyrillic citation variants (`[1]`, `[С1]`) could be accepted by a
   tolerant parser; the current rubric rejects them. Product decision.
5. Q8 vs Q4 differences are descriptive; no repeated runs, so no stable
   quantization conclusion.

### Requires manual review

- All 38 copy-suspected answers (sample only reviewed).
- All 93 manual-review-flagged cells, especially the only "usable" cell and
  the three near-usable numeric-citation q01 cells.
- Whether copied code blocks (q08/q10) that match required facts should count
  as factual even when not usable.
- Whether q04 "period_start/period_end" wording is a factual error or only
  incomplete; whether q01's `read_text_file` placement under `catalog` is an
  error not covered by required facts.

---

## 10. Attribution: model vs prompt vs evaluator vs infrastructure

| Layer | Evidence |
|---|---|
| **Infrastructure** | No failures: all 94 executed, 0 guard/timeout/errors, all artifacts complete, no evidence insufficiency. Not the cause. |
| **Model** | Fact omissions (q02/q04/q05), verbatim evidence/code echo, citation-format noncompliance, degenerate repetition/verbosity (Smol q08), empty/echo "answers" (C06_q06/C06_q02). Primary driver. |
| **Prompt design** | Both prompts demand `[S1]` and "short", but no answer skeleton/anti-echo example; P2 increases copy; 192-token cap interacts with verbose evidence. q05 wording may invite "where stored"; q04 requires two fields + reason. Contributing driver. |
| **Evaluator/rubric** | Strict `[S1]` regex; copy threshold 0.50 misses the 0.354 evidence/question echo; phrase matching can reward copied code. These are candidate measurement issues, not proven bugs. Secondary driver; manual review needed. |

The dominant story is model behavior under prompts/decoding, not retrieval or
execution. The rubric amplifies the gap by requiring citations, synthesis and
completeness.

---

## 11. Recommendations before the next experiment (no execution now)

1. **Decide citation policy:** keep strict `[S1]` (then add few-shot examples
   and fail model output that uses `[1]`), or explicitly accept `[1]`/`[С1]`.
   Do not change the rubric silently.
2. **Add an answer-shape requirement:** one-to-three sentence synthesis first,
   then citations; explicitly forbid copying headers, the question, or whole
   evidence/code blocks; reject answers containing `source:`, `section:` or
   `Вопрос:` boilerplate.
3. **Review the 192-token cap and stop conditions:** 38 truncations are
   output-cap hits. A controlled follow-up could test a larger cap or stronger
   brevity instruction; this changes experiment parameters and needs approval.
4. **Question-specific prompts:** q02 require format + `ToolRoute` + "не
   парсит"; q04 require both `fetched_at` and `observed_at` + reason; q05 ask
   "what is stored, not the file path"; q06/q08/q10 require prose/code
   explanation rather than pasted code.
5. **Prompt comparison:** test P1/P2 with an anti-copy + answer-skeleton
   variant; keep factual and copy metrics separate.
6. **Evaluator review (decision, not change here):** consider tolerant citation
   variants, prompt/evidence-boilerplate detection, and a minimum standalone
   answer check. Re-score only after a versioned rubric decision.
7. **Manual-review protocol:** adjudicate all copy-flagged and near-usable
   cells, including `C06_q06`, before treating `quality_usable` as an outcome
   measure.
8. **Model choice:** Smol is factually competitive but operationally unusable
   here (trunc/copy/citation); Qwen Q4 is the best current compromise; Q8 did
   not improve quality in this run.
9. **Repeatability:** one sample per cell cannot separate model variance from
   prompt effects; a controlled repeat is needed before firm model rankings.

---

## 12. What cannot be resolved from this run

1. Whether the low factual rate is model capability or prompt/evidence
   presentation; no ablation.
2. Whether the evaluator has a reproducible defect: only one strong
   false-positive candidate (`C06_q06`); no re-score or rubric change was made.
3. Whether all 38 copy flags are semantically unacceptable vs acceptable
   evidence reuse; only a sample was read manually.
4. Whether numeric/Cyrillic citations should count; a product/rubric decision.
5. Whether Q4 vs Q8 differences are stable; single run, no repeats.
6. Whether a larger output cap improves quality or only increases copying.

**Conclusion:** execution success is confirmed; answer quality is low. The
primary confirmed causes are model evidence-echo/omission and citation-format
compliance under strict prompts, amplified by the 192-token cap. The largest
measurement uncertainty is the usability/copy/citation boundary, especially
the sole "usable" evidence echo. No fixes or re-runs were performed in M4.21.
