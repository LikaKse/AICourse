# Limitations and undetermined conclusions

Read-only analysis. No new benchmark was run; missing measurements are listed,
not estimated.

## Data / scope

1. **26 context_overflow cells are not benchmark runs.** They are plan
   classifications, not completed generations. All rates use 94 planned cells;
   do not report them over 120.
2. **One run per cell.** There are no repeats, seeds, confidence intervals or
   statistical tests. Model/prompt/context differences are descriptive.
3. **Unequal group sizes.** Configs range from n=2 (Smol 1024 P2) to n=10.
   Smol P2 is not a reliable rate. Qwen groups are n=8/10.
4. **Context is confounded.** 1024 has 39 planned/21 overflow; 2048 has
   55 planned/5 overflow. 2048 also uses larger evidence/top-k and a different
   question mix; no context-only ablation.
5. **Prompt is confounded with available cells/context mix.** P1 n=50, P2 n=44;
   not a balanced randomized comparison.
6. **No historical change.** v1 metrics are used as recorded; the v2 evaluator
   is a specification only and was not implemented or used to re-score.

## Measurements

7. **Peak RSS is process peak RSS**, from `peak_rss_kb`; it is not total system
   RAM and does not include OS, other processes or GPU/VRAM.
8. **TTFT is `ttft_ms`** from the run; it includes prompt/prefill effects and is
   not a standardized pure-decode latency. Prompt length/context varies.
9. **tok/s is generation throughput** from `generation_tokens_per_s`; it is not
   an end-to-end throughput, and truncated outputs can affect it.
10. **Wall time** includes model load/startup per cell and is not a pure
    inference benchmark.

## Quality

11. **Factual correctness is v1 string/pattern matching**, not human
    correctness. It can be true for verbatim code/evidence.
12. **Usability is v1 `quality_usable`, only 1/94.** That cell (`C06_q06`) is an
    evidence/question echo and a likely false positive (M4.21b). Do not treat
    “1 usable” as a successful answer.
13. **26 overflow cells have no answer metrics**; their quality is unknown.
14. **No full manual factual adjudication** of 94 answers; only samples were
    manually reviewed in M4.21/M4.21b.
15. **Citation failure** is mostly absence of a canonical marker; numeric/
    Cyrillic variants are a policy question (v2), not a measured quality score.
16. **Copy suspicion is diagnostic**, not proof of plagiarism; sampled cases
    were verbatim, but not all 38 were manually adjudicated.

## Unsupported conclusions

- Qwen Q4 is not proven “better” than Q8 statistically; the difference is
  descriptive for this run.
- Q8 is not proven to improve quality; it has lower factual/usable in this run.
- Smol’s high factual rate on 1024 P1/P2 is not a quality win: 80–100%
  truncation/copy, 0 usable.
- 1024 is not proven causally better than 2048; composition differs.
- P2 is not proven causally better than P1; one run and different cells.
- No configuration is proven acceptable for production/answer quality.

## Missing measurements (not estimated)

- System-wide RAM and GPU/VRAM.
- Repeated runs / variance / confidence intervals.
- Standardized TTFT (fixed prompt length, warm-up, no load).
- Per-question human factual labels.
- Evaluator v2 implementation/re-score.
- Additional context sizes, quantizations or seeds.
- Latency under concurrent load / thermal steady state.

## Submission consequence

The requested comparison table can be completed from real measurements, and a
video can be recorded. The honest result is: **Qwen Q4 1024 P2 is the best
tested compromise; no tested configuration demonstrates acceptable usable
quality.** Missing metrics must not be replaced with approximations.
