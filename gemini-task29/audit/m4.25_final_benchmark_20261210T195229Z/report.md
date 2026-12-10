# Day29 — M4.25 Final Benchmark Results and Configuration Selection

**Scope:** read-only analysis of the completed M4.20 run. No model, matrix,
smoke, tokenizer, evaluator, inference or new benchmark was run. No source,
prompt, config, rubric, test or historical result was modified. No commit/push.

Run directory:
`results/m419_ready_20261210T190107Z/`

Audit:
`audit/m4.25_final_benchmark_20261210T195229Z/`

---

## 1. Data integrity

| Check | Result |
|---|---|
| Journal rows | 120 (120 unique) |
| Planned benchmark runs | **94** |
| `context_overflow` cells | **26** (not completed runs) |
| `completed_valid` | 94 |
| failed / timeout / interrupted / guard | 0 |
| Identity mismatches (plan vs row) | 0 |
| Missing answer/metrics/stdout/stderr | 0 |
| Unparseable metrics | 0 |
| `summary` / `progress` / `runs.jsonl` | consistent |
| Peak RSS / tok/s / TTFT present | 94/94 |

All mandatory artifacts exist for 94 planned cells. The 26 overflow cells are
**not** benchmark runs and are excluded from denominators; all rates below use
the number of planned cells in the group.

`aggregate_metrics.json` contains the full aggregation; `integrity` section in
it is empty (no errors).

---

## 2. Definitions and units

- **Factual correct** = v1 `factual_correctness` (required-fact string match +
  answer-level rules). It is **not** answer usability.
- **Usable** = v1 `quality_usable`. In this run it is only 1/94 and that cell
  is an evidence/question echo (M4.21/M4.21b); do not read it as a good answer.
- **Peak RSS** = peak process RSS from `peak_rss_kb`, converted to MiB. This is
  **not total system RAM**.
- **tok/s** = `generation_tokens_per_s` from `metrics.json`.
- **TTFT** = `ttft_ms` from `metrics.json`; it includes prompt/prefill effects
  and is not a standardized pure-decode latency.
- Means and medians are over the planned cells in each group.

---

## 3. Configuration comparison

All 12 tested combinations (model × quantization × context × prompt):

| Model | Quant | Ctx | Prompt | Factual | Usable | Peak RSS MiB (mean/med) | tok/s (mean/med) | TTFT ms (mean/med) |
|---|---|---|---|---|---|---|---|---|
| Qwen2.5-0.5B | Q4_K_M | 1024 | P1 | 1/8 (12.5%) | 0/8 | 594.0/594.2 | 34.81/34.99 | 3371/3212 |
| Qwen2.5-0.5B | Q4_K_M | 1024 | P2 | **5/8 (62.5%)** | **1/8 (12.5%)** | 592.6/592.3 | 32.18/33.32 | 4519/4644 |
| Qwen2.5-0.5B | Q4_K_M | 2048 | P1 | 1/10 (10.0%) | 0/10 | 603.8/603.2 | 22.83/23.22 | 8852/9286 |
| Qwen2.5-0.5B | Q4_K_M | 2048 | P2 | 4/10 (40.0%) | 0/10 | 603.6/603.4 | 23.16/21.12 | 9900/10116 |
| Qwen2.5-0.5B | Q8_0 | 1024 | P1 | 2/8 (25.0%) | 0/8 | 739.8/740.1 | 33.25/32.67 | 3713/3637 |
| Qwen2.5-0.5B | Q8_0 | 1024 | P2 | 2/8 (25.0%) | 0/8 | 740.5/741.0 | 32.72/32.77 | 4470/4582 |
| Qwen2.5-0.5B | Q8_0 | 2048 | P1 | 2/10 (20.0%) | 0/10 | 752.3/752.7 | 29.98/29.73 | 7127/7351 |
| Qwen2.5-0.5B | Q8_0 | 2048 | P2 | 3/10 (30.0%) | 0/10 | 752.9/752.9 | 27.53/27.70 | 8415/8894 |
| SmolLM2-360M | Q4_K_M | 1024 | P1 | 4/5 (80.0%) | 0/5 | 368.0/368.2 | 32.19/35.85 | 4934/4389 |
| SmolLM2-360M | Q4_K_M | 1024 | P2 | 2/2 (100%)* | 0/2 | 368.1/368.1 | 26.71/26.71 | 7596/7596 |
| SmolLM2-360M | Q4_K_M | 2048 | P1 | 2/9 (22.2%) | 0/9 | 408.1/408.4 | 26.64/26.03 | 12112/11991 |
| SmolLM2-360M | Q4_K_M | 2048 | P2 | 2/6 (33.3%) | 0/6 | 408.1/408.2 | 28.48/28.51 | 11192/11002 |

\* n=2: not a reliable rate.

Full precision and additional columns (truncation, citation, copy, wall) are in
`comparison_table.csv`.

### Model-level view

| Model | n | Factual | Usable | Trunc | Cite fail | Copy | Peak RSS MiB mean/med | tok/s mean/med | TTFT ms mean/med |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| Qwen Q4 | 36 | 11 (30.6%) | 1 (2.8%) | 11 (30.6%) | 18 (50.0%) | 15 (41.7%) | 599.1/602.4 | 27.66/29.18 | 6962/5796 |
| Qwen Q8 | 36 | 9 (25.0%) | 0 | 7 (19.4%) | 20 (55.6%) | 7 (19.4%) | 747.1/750.2 | 30.64/31.44 | 6136/5565 |
| Smol Q4 | 22 | 10 (45.5%) | 0 | 20 (90.9%) | 18 (81.8%) | 16 (72.7%) | 395.4/407.7 | 28.41/28.51 | 9819/8936 |

---

## 4. Answers to the teacher's questions

### 4.1 Qwen Q4 → Q8 quality drop

- Factual: **30.6% → 25.0%**, −5.6 percentage points (−18.2% relative).
- Usable: **1 → 0**.
- Truncation: 30.6% → 19.4% (Q8 better).
- Citation failure: 50.0% → 55.6% (Q8 worse).
- Copy suspected: 41.7% → 19.4% (Q8 better).
- Peak RSS: 599.1 → 747.1 MiB mean (+148.0 MiB, +24.7%).
- tok/s: 27.66 → 30.64 mean (+10.8%).
- TTFT: 6962 → 6136 ms mean (−11.9%); wall 11.07 → 9.25 s.

**Interpretation:** Q8 is faster/lower-truncation/lower-copy but uses ~25% more
peak RSS and has lower factual/usable quality in this single run. It is not a
quality upgrade.

### 4.2 Limited memory: Qwen Q8 or SmolLM2 Q4?

- Smol Q4: 395.4 MiB mean peak RSS; Qwen Q8: 747.1 MiB (Smol is **351.7 MiB
  lower**, −47.1%).
- Smol factual 45.5% vs Q8 25.0%, but Smol truncation **90.9%**, copy 72.7%,
  citation failure 81.8%; usable 0. Q8: trunc 19.4%, copy 19.4%, citation
  55.6%; usable 0.
- Smol 1024 P1 has 80% factual on 5 cells but 80% truncation/100% copy.
- Smol 1024 P2 100% factual on only **2** cells, 50% truncation/100% copy.

**Interpretation:** for a hard ~400 MiB cap, Smol is the only tested fit, but
its answers are not usable. Qwen Q8 consumes nearly Q4-level memory without
usable quality. If ~600 MiB is allowed, **Qwen Q4 1024 P2** is the better
memory/quality compromise.

### 4.3 Which prompt improved factual correctness?

P2 improved factual correctness overall: **24.0% → 40.9%** (+16.9 pp).
By model:
- Qwen Q4: 11.1% → 50.0% (**+38.9 pp**);
- Qwen Q8: 22.2% → 27.8% (+5.6 pp);
- Smol: 42.9% → 50.0% (+7.1 pp, small/uneven n).

P2 is the factual-correctness prompt in this run. This is descriptive, not a
causal claim.

### 4.4 Which prompt affected usability, truncation, copy?

- Usable: P1 **0/50**, P2 **1/44** (the one is the questionable `C06_q06` echo).
- Truncation: P1 44.0% → P2 36.4% (P2 lower).
- Copy suspected: P1 34.0% → P2 **47.7%** (P2 higher).
- Citation failure: P1 58.0% → P2 61.4% (slightly higher).
- Peak RSS: P1 594.9 → P2 623.0 MiB mean (composition differs).
- tok/s: P1 29.47 → P2 28.42; TTFT 7003 → 7668 ms (P2 slower).

P2 improves factual and truncation, but increases copying and citation failure;
its usability gain is one questionable cell. P1 is slightly faster/lower copy
but much lower factual.

### 4.5 Context window effect

| Context | n planned | Factual | Usable | Trunc | Cite fail | Copy | Peak RSS mean/med | tok/s mean/med | TTFT mean/med | Wall mean |
|---:|---:|---:|---:|---:|---:|---:|---|---|---|---:|
| 1024 | 39 | 41.0% | 1 (2.6%) | 20.5% | 53.8% | 35.9% | 613.1/594.9 | 32.77/33.19 | 4319/4142 | 7.49 s |
| 2048 | 55 | 25.5% | 0 | 54.5% | 63.6% | 43.6% | 604.5/603.4 | 26.29/27.48 | 9438/9154 | 14.78 s |

1024 is better on factual, usability, truncation, citation, tok/s and TTFT in
this run, but the comparison is **confounded**: 2048 had more planned cells
(55 vs 39; 5 vs 21 overflow), larger evidence/top-k, and different question
mix. Do not claim context causality.

### 4.6 Best compromise

**Qwen2.5-0.5B-Instruct Q4_K_M, context 1024, P2** is the best tested
compromise:
- 5/8 factual (62.5%);
- 1/8 usable (12.5%) — but that one is the evidence/question echo C06_q06;
- 0/8 truncated;
- 50% copy, 62.5% citation failure;
- 592.6 MiB mean peak RSS;
- 32.18 tok/s mean;
- 4519 ms mean TTFT.

It is the only tested configuration with a usable cell, but **no configuration
demonstrates acceptable answer quality**. This is “least bad / best for further
work”, not a success.

### 4.7 What cannot be concluded

- One run per cell; no repeats or confidence intervals.
- 26 overflow cells are not runs; rates are not over all 120 cells.
- Context and prompt are confounded with evidence/top-k/question mix; no
  ablation.
- Smol P2 n=2; many configs n=8–10.
- `factual_correctness` is string/fact matching, not human correctness.
- `quality_usable` has only one cell, likely a false positive (M4.21b); no
  configuration has demonstrated usable quality.
- Peak RSS is process RSS, not total system RAM; no whole-device memory.
- TTFT is not a standardized pure-latency benchmark.
- Q4/Q8 differences are descriptive, not statistically established.

---

## 5. Configuration selection

### Technically best (latency/throughput/RAM)

**Qwen Q4, 1024, P1**: 594.0 MiB mean, 34.81 tok/s mean, 3371 ms mean TTFT,
6.05 s wall. It is faster than Q8 and Smol in TTFT/tok/s and lighter than Q8,
but heavier than Smol; factual is only 1/8 (12.5%) and usable 0. Technical
winner on latency/throughput, not quality or absolute memory.

### Best quality

**Qwen Q4, 1024, P2**: 5/8 factual (62.5%), 1/8 usable, 0 truncation. It has
the highest factual rate among the Qwen configurations with a nontrivial cell
count and the only usable cell. Caveat: that cell is an evidence/question echo;
quality is still not acceptable.

### Recommended for limited memory

- **If ~600 MiB is acceptable:** Qwen Q4 1024 P2 (592.6 MiB mean), the best
  tested compromise.
- **If <400 MiB is mandatory:** Smol Q4 1024 (368 MiB) is the only tested fit,
  but 80–100% truncation/copy and 0 usable; not recommended for quality.
- Qwen Q8 (747 MiB) costs more than Q4 with worse factual/usable and no
  demonstrated benefit; not recommended for a memory-limited choice.

### Final selection

**Qwen2.5-0.5B-Instruct, Q4_K_M, context 1024, P2** — selected as the best
tested configuration for further work, **not** as a quality success. If the
teacher requires a usable-answer threshold, no tested configuration passes.

---

## 6. Missing or insufficient measurements

- No repeated runs / variance / confidence intervals.
- No system-wide RAM; only process peak RSS.
- No standardized TTFT benchmark; prompt length/context vary.
- No evaluator-v2 implementation or re-score; v1 usability is not answer
  quality and the sole usable cell is questionable.
- 26 overflow cells are not benchmark runs; no answer metrics for them.
- Smol P2 n=2; Qwen configs n=8–10; small samples.
- No context/prompt ablation holding evidence/top-k/question mix constant.
- No human factual adjudication of all 94; `factual_correctness` is automated.

No experiment was run to fill these gaps.

---

## 7. Submission readiness

- The assignment’s requested table is available (`comparison_table.csv` and
  report section 3).
- The recommendation and caveats are explicit.
- A 3–5 minute video can be recorded from `video_outline.md`; no new
  experiment is needed for the data.
- Materials still to prepare: slides/screen recording, and a decision on
  whether to present v1 usability (with the C06_q06 caveat) or wait for v2.
- Do not claim a successful model configuration: the honest result is
  “Qwen Q4 1024 P2 is the best tested compromise; quality is low; no config
  is proven acceptable.”

**Final status: analysis complete; no new benchmark; submission materials
prepared with limitations explicit.**
