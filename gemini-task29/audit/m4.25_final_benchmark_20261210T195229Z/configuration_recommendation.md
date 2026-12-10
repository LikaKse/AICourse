# Configuration recommendation

**Decision basis:** completed M4.20 measurements only. No model or benchmark was
run for this document. Rates are over planned cells; 26 overflow cells are not
benchmark runs. Peak RSS is process peak RSS, not system RAM.

## 1. Technical best (latency/throughput/RAM)

**Qwen2.5-0.5B-Instruct, Q4_K_M, context 1024, P1**

- Peak RSS: **594.0 MiB mean / 594.2 median** (max 595.5)
- Generation: **34.81 tok/s mean / 34.99 median**
- TTFT: **3371 ms mean / 3212 median**
- Wall: **6.05 s mean**
- Quality: factual **1/8 (12.5%)**, usable **0**, truncation 25%,
  citation failure 25%, copy 12.5%.

It is the fastest tested Qwen configuration and lighter than Q8, but it is
**not** the quality choice.

## 2. Best quality

**Qwen2.5-0.5B-Instruct, Q4_K_M, context 1024, P2**

- Factual: **5/8 (62.5%)** — highest Qwen rate with nontrivial n.
- Usable: **1/8 (12.5%)** — the only usable cell in the whole run.
- Truncation: **0/8**.
- Copy: 50%; citation failure: 62.5%.
- Peak RSS: **592.6 MiB mean / 592.3 median**.
- Generation: **32.18 tok/s mean / 33.32 median**.
- TTFT: **4519 ms mean / 4644 median**; wall 7.42 s mean.

**Caveat:** the sole usable cell is `C06_q06`, an evidence-header + question
echo (M4.21b). It is a likely false positive of v1 `quality_usable`; the
configuration is the best tested, not a proven usable-answer configuration.

## 3. Memory-constrained choice

| Option | Peak RSS mean | Factual | Usable | Trunc | Copy |
|---|---:|---:|---:|---:|---:|
| SmolLM2 Q4, 1024 | **368.0 MiB** | 4/5 (80%) P1; 2/2 P2* | 0 | 80%/50% | 100% |
| Qwen Q8, 1024 | 740.2 MiB | 4/16 (25%) | 0 | 6.2% | 12.5% |

\* Smol P2 n=2, not reliable.

- **If <400 MiB is mandatory:** Smol Q4 1024 is the only tested fit; it is not
  acceptable for quality (80–100% truncation/copy, 0 usable).
- **If ~600 MiB is acceptable:** Qwen Q4 1024 P2 (592.6 MiB) is a better
  compromise and has the only usable cell, albeit questionable.
- **Qwen Q8** costs ~148 MiB more than Q4 with worse factual/usable quality and
  no usable cell; it is not recommended for memory-limited deployment.

## 4. Final selection

**Qwen2.5-0.5B-Instruct — Q4_K_M — context 1024 — P2.**

Why:
- highest factual rate among Qwen configs with meaningful n (5/8);
- only configuration with a usable cell (though questionable);
- 0 truncation in its 8 cells;
- ~592.6 MiB peak RSS, lower than Q8 (~740 MiB) and only ~225 MiB above Smol;
- 32.18 tok/s / 4519 ms TTFT, acceptable relative to Q8 and Smol.

This is **not** a claim of acceptable answer quality. The honest conclusion is:

> No tested configuration demonstrates acceptable answer usability. Qwen Q4
> 1024 P2 is the best tested compromise and the recommended starting point for
> the next iteration; it should not be presented as a successful final model.

If the assignment requires a usable-answer threshold, mark the result as
“no configuration passes” and use the recommendation only as the best
experimental setup.
