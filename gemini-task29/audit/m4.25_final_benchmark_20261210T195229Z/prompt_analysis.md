# P1 vs P2 prompt analysis

Read-only aggregation of the M4.20 run. `n` counts planned cells only; 26
overflow cells are excluded. Means/medians are over planned cells.

## 1. Overall

| Prompt | n | Factual | Usable | Trunc | Cite fail | Copy | Peak RSS MiB mean/med | tok/s mean/med | TTFT ms mean/med | Wall s mean |
|---|---:|---:|---:|---:|---:|---:|---|---|---|---:|
| P1 | 50 | 12 (24.0%) | 0 | 22 (44.0%) | 29 (58.0%) | 17 (34.0%) | 594.9/602.7 | 29.47/31.21 | 7003/6169 | 11.42 |
| P2 | 44 | 18 (40.9%) | 1 (2.3%) | 16 (36.4%) | 27 (61.4%) | 21 (47.7%) | 623.0/603.6 | 28.42/30.03 | 7668/7487 | 12.13 |

P2 − P1: factual **+16.9 pp**, usable **+2.3 pp**, truncation **−7.6 pp**,
citation failure **+3.4 pp**, copy **+13.7 pp**, TTFT **+665 ms**, tok/s
**−1.05**, wall **+0.71 s**.

## 2. By model

| Model | Prompt | n | Factual | Usable | Trunc | Copy | Cite fail |
|---|---|---:|---:|---:|---:|---:|---:|
| Qwen Q4 | P1 | 18 | 2 (11.1%) | 0 | 38.9% | 22.2% | 44.4% |
| Qwen Q4 | P2 | 18 | **9 (50.0%)** | **1** | 22.2% | 61.1% | 55.6% |
| Qwen Q8 | P1 | 18 | 4 (22.2%) | 0 | 11.1% | 11.1% | 61.1% |
| Qwen Q8 | P2 | 18 | 5 (27.8%) | 0 | 27.8% | 27.8% | 50.0% |
| Smol Q4 | P1 | 14 | 6 (42.9%) | 0 | 92.9% | 78.6% | 71.4% |
| Smol Q4 | P2 | 8 | 4 (50.0%) | 0 | 87.5% | 62.5% | 100% |

- Qwen Q4 has the largest P2 gain: **+38.9 pp** factual (2/18 → 9/18).
- Qwen Q8 gains only **+5.6 pp** (4/18 → 5/18).
- Smol gains **+7.1 pp** (6/14 → 4/8), but sample sizes differ.

## 3. By context

| Context | Prompt | n | Factual | Usable | Trunc | Cite fail | Copy |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1024 | P1 | 21 | 33.3% | 0 | 28.6% | 42.9% | 33.3% |
| 1024 | P2 | 18 | 50.0% | 1 (5.6%) | 11.1% | 66.7% | 38.9% |
| 2048 | P1 | 29 | 17.2% | 0 | 55.2% | 69.0% | 34.5% |
| 2048 | P2 | 26 | 34.6% | 0 | 53.8% | 57.7% | 53.8% |

P2 improves factual correctness at both contexts, but at 2048 truncation remains
≥53.8% and there is no usable cell.

## 4. Interpretation

- **Factual correctness:** P2 is consistently higher in this run, most strongly
  for Qwen Q4.
- **Usability:** P2 has the only usable cell; P1 has none. This is one cell and
  is the questionable `C06_q06` evidence echo, so it is not a robust usability
  win.
- **Truncation:** P2 is lower overall (36.4% vs 44.0%), but at 2048 both prompts
  truncate heavily.
- **Copy:** P2 is higher (47.7% vs 34.0%), especially Qwen Q4 (61.1% vs 22.2%).
  The “use only evidence” wording is a plausible contributor; this is a
  hypothesis, not proven by one run.
- **Cost:** P2 is slightly slower/lower tok/s and higher wall time in the
  aggregate; prompt/context composition differs, so not a controlled latency
  comparison.

## 5. Recommendation

For factual quality, choose **P2** with Qwen Q4 1024. For raw latency/throughput,
P1 is slightly faster, but its factual rate is much lower. Neither prompt solves
copy/citation/truncation; P2 must be paired with anti-copy and citation work.

No causal claim is made: P1/P2 cells are not repeated and evidence/top-k
composition differs by context/question.
