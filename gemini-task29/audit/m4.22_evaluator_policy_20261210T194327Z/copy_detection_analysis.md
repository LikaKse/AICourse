# Copy-detection policy analysis

Read-only analysis of existing M4.20 copy diagnostics. No answer was re-scored
under a new policy and no historical metric was changed.

## 1. Current diagnostic

Current evaluator:

- normalize whitespace/case;
- scan 24-character n-grams of the answer against all evidence texts;
- `coverage = matched_chars / answer_chars`;
- `evidence_copy_suspected = coverage >= 0.50 AND matched_chars >= 40 AND answer_chars >= 40`;
- also report `longest_true_run`.

This is a **verbatim-overlap** measure, not a plagiarism conclusion.

## 2. Threshold sensitivity on the 94 planned cells

Using stored `evidence_copy_coverage` / matched chars, and keeping the
`matched>=40`, `length>=40` guards:

| Coverage threshold | Cells flagged | New vs 0.50 |
|---:|---:|---|
| **0.50** (current) | **38** | — |
| **0.475** | **41** | `C06_q02` (0.4893), `C06_q05` (0.4903), `C10_q05` (0.4780) |
| **0.45** | **41** | same three cells |

0.45 and 0.475 produce the same set in this run because no additional cell
falls in 0.45–0.475. The next candidate below is `C05_q05` at 0.4420, which is
not flagged even at 0.45.

The three added cells are already unusable for other reasons:

| Cell | Coverage | Longest run | Facts | Citation | Trunc | Why unusable independent of copy |
|---|---:|---:|---|---|---|---|
| `C06_q02` | 0.4893 | 89 | false | canonical `[S1]` + invalid `[С5]` | no | empty answer/echo, missing `route`/`no_parse`, wrong examples |
| `C06_q05` | 0.4903 | 28 | false | `[S1]` | no | storage paths vs layer contents |
| `C10_q05` | 0.4780 | 28 | false | yes | no | same q05 content error |

So lowering the **hard** threshold from 0.50 to 0.475 would change the copy
flag for three already-unusable cells, but not the usable count.

## 3. Required examples

| Cell | Coverage | Current copy | Human observation | Policy implication |
|---|---:|---|---|---|
| `C06_q06` | **0.3544** | false | evidence header + section + question echo; no answer | copy threshold cannot catch this; needs boilerplate/standalone detection |
| `C06_q02` | **0.4893** | false (near) | evidence echo, source header, wrong examples, empty `Ответ:` | near-copy + boilerplate + missing facts; should be flagged by structure, not threshold alone |
| `C06_q05` | **0.4903** | false (near) | storage paths, not contents | near warning; factual failure already decides |
| `C10_q05` | **0.4780** | false (near) | storage paths, not contents | near warning; factual failure already decides |
| `C05_q05` | **0.4420** | false | storage paths, not contents | below near band; factual failure decides |
| `C06_q09` | **1.0000** | true | verbatim evidence bullet list; factual string match | hard copy; separate factual_match from answer quality |
| `C12_q03` | **1.0000** | true | two-line verbatim evidence; factual match | hard copy; not a standalone answer |
| `C01_q08` | 0.8311 | true | verbatim code; factual strings present; truncated | hard copy + code-only + truncation |
| `C10_q08` | 0.9665 | true | verbatim code block; factual strings present | hard copy + code-only |
| `C01_q07` | 0.7130 | true | code echo + question; no citation | hard copy + no citation |
| `C07_q01` | 0.6328 | true | evidence fragments/code, 192 tokens | hard copy + truncation |

## 4. Recommendation

Do **not** simply lower the hard threshold to 0.45/0.475. Use a three-part
policy:

1. **Hard verbatim:** keep `coverage >= 0.50 && matched >= 40` → hard fail
   (`verbatim_copy`).
2. **Near-verbatim band:** `0.45 <= coverage < 0.50 && matched >= 40` →
   `near_verbatim=true`, manual-review warning; not a hard fail by itself.
3. **Boilerplate / standalone:** detect evidence headers, question echo,
   role markers, code/table-only answers; these are independent hard failures
   of `standalone_answer` even at low copy coverage.

Why:

- `C06_q06` (0.354) is the critical false positive; no copy threshold catches
  it. Boilerplate + minimum standalone answer does.
- `C06_q02` (0.4893) is caught by near-verbatim **and** boilerplate/header,
  not by lowering the hard threshold alone.
- `C06_q05`/`C10_q05` near-copy warnings are useful diagnostics, but their
  factual failure is the actual reason they are unusable.
- 0.475 is not a natural boundary in this data; 0.45 and 0.475 are identical.
  Keeping 0.50 hard and 0.45 near avoids arbitrary tuning to one cell/model.
- Do not tune to a single model or the sole usable cell; the structural
  rules must be justified independently and validated by a second annotator.

## 5. New fields to report

```
copy_coverage
copy_matched_chars
copy_longest_run
copy_status = none | near_verbatim | verbatim_copy
copy_near_threshold = bool
boilerplate_echo = bool
standalone_answer = bool
```

`factual_match` may remain true for a verbatim copy; `factual_correctness`
must be false for `verbatim_copy`/`boilerplate_echo` under the v2 answer-level
definition.

## 6. What this analysis does not do

- It does not re-score or rewrite 94 historical results.
- It does not change `evaluation.py` or the rubric.
- It does not claim every near-copy is unacceptable; only that the flag
  warrants review.
- It does not use the one usable cell to set a threshold.
