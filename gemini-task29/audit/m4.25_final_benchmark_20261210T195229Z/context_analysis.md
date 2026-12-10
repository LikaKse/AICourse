# Context-size analysis (1024 vs 2048)

Read-only aggregation. `n` = planned cells; 26 overflow cells are not runs.
All rates are per planned cell in the group. Context is **not** a controlled
ablation: larger contexts also change top-k/evidence and the question mix.

## 1. Overall

| Context | n planned | Factual | Usable | Trunc | Cite fail | Copy | Peak RSS MiB mean/med | tok/s mean/med | TTFT ms mean/med | Wall s mean |
|---:|---:|---:|---:|---:|---:|---:|---|---|---|---:|
| 1024 | 39 | 16 (41.0%) | 1 (2.6%) | 8 (20.5%) | 21 (53.8%) | 14 (35.9%) | 613.1/594.9 | 32.77/33.19 | 4319/4142 | 7.49 |
| 2048 | 55 | 14 (25.5%) | 0 | 30 (54.5%) | 35 (63.6%) | 24 (43.6%) | 604.5/603.4 | 26.29/27.48 | 9438/9154 | 14.78 |

1024 is better on factual, usability, truncation, citation, tok/s, TTFT and wall
in this run. 2048 has a slightly lower mean RSS but a similar median.

## 2. By model

| Model | Context | n | Factual | Usable | Trunc | Cite fail | Copy | Peak RSS mean/med | tok/s mean/med | TTFT mean/med |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| Qwen Q4 | 1024 | 16 | 6 (37.5%) | 1 | 12.5% | 43.8% | 31.2% | 593.3/593.7 | 33.49/33.76 | 3945/4013 |
| Qwen Q4 | 2048 | 20 | 5 (25.0%) | 0 | 45.0% | 55.0% | 50.0% | 603.7/603.4 | 22.99/21.83 | 9376/9286 |
| Qwen Q8 | 1024 | 16 | 4 (25.0%) | 0 | 6.2% | 56.2% | 12.5% | 740.2/740.4 | 32.98/32.67 | 4092/3973 |
| Qwen Q8 | 2048 | 20 | 5 (25.0%) | 0 | 30.0% | 55.0% | 25.0% | 752.6/752.7 | 28.76/29.13 | 7771/7681 |
| Smol Q4 | 1024 | 7 | 6 (85.7%) | 0 | 71.4% | 71.4% | 100% | 368.0/368.2 | 30.62/33.19 | 5695/5172 |
| Smol Q4 | 2048 | 15 | 4 (26.7%) | 0 | 100% | 86.7% | 60.0% | 408.1/408.2 | 27.38/27.78 | 11744/11436 |

The 1024 advantage is largest for Qwen Q4 and Smol; Qwen Q8 has the same factual
rate at both contexts and no usable cell at either.

## 3. By prompt

| Context | Prompt | n | Factual | Usable | Trunc | Cite fail | Copy |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1024 | P1 | 21 | 33.3% | 0 | 28.6% | 42.9% | 33.3% |
| 1024 | P2 | 18 | 50.0% | 1 (5.6%) | 11.1% | 66.7% | 38.9% |
| 2048 | P1 | 29 | 17.2% | 0 | 55.2% | 69.0% | 34.5% |
| 2048 | P2 | 26 | 34.6% | 0 | 53.8% | 57.7% | 53.8% |

P2 is better than P1 at both contexts on factual correctness, but 2048 remains
truncation-heavy and has no usable cell.

## 4. Caveats

- 2048 has 55 planned cells and 5 overflow; 1024 has 39 planned and 21 overflow.
  The groups are not balanced.
- 2048 cells use larger evidence/top-k; longer prompts and TTFT are expected.
- Question/model mix affects rates; this is not a controlled “context size only”
  experiment.
- No repeated runs; differences are descriptive.

## 5. Conclusion

For the tested matrix, **1024** is the better context setting: higher factual
and usability, lower truncation/copy/citation failure, faster TTFT and tok/s.
Do not claim that context alone causes the difference; the experiment did not
hold evidence/top-k/question composition constant. 2048 is not supported by this
run for a final configuration.
