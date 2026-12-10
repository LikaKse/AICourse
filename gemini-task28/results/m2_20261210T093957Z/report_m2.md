# Day28 M2 — retrieval + token dry run

Run: `m2_20261210T093957Z`

## Conditions

| context/top-k | fit | overflow | truncated | dropped tokens | prompt min/max |
|---|---:|---:|---:|---:|---:|
| 1024/top1 | 15/15 | 0 | 0 | 0 | 287/552 |
| 1024/top3 | 15/15 | 0 | 11 | 3279 | 396/699 |
| 1024/top5 | 15/15 | 0 | 14 | 8219 | 495/699 |
| 2048/top1 | 15/15 | 0 | 0 | 0 | 287/552 |
| 2048/top3 | 15/15 | 0 | 0 | 0 | 396/1088 |
| 2048/top5 | 15/15 | 0 | 0 | 0 | 558/1508 |

## Overflow questions

- none

## Questions that can lose evidence / correct answer

- q03_task_errors, q04_fetched_at

## Notes

- Token counts are measured by the pinned `llama-tokenize` with `-m -f --ids`.
- Whole chunks only; no mid-chunk truncation.
- No Qwen generation or llama-cli was run.
