# Day 23 retrieval report

## Config

- family: `both`
- raw_k / top_k: `20` / `5`
- RRF k / weights: `60` / `1.0:1.0`
- MMR lambda: `0.7`
- rewrite: `fake`

## Main matrix

| index | strategy | hit@1 | hit@3 | hit@5 | MRR | hit_count | avg_context | avg_irrelevant | before | after | improved | worsened | unchanged |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| fixed | A | 0.5 | 0.8 | 0.9 | 0.641667 | 9 | 5.0 | 2.5 | 20.0 | 5.0 | 0 | 0 | 0 |
| fixed | A-R | 0.3 | 0.7 | 0.8 | 0.486667 | 8 | 5.0 | 2.6 | 20.0 | 5.0 | 0 | 4 | 6 |
| fixed | B | 0.5 | 0.6 | 0.8 | 0.59 | 8 | 5.0 | 3.1 | 20.0 | 5.0 | 1 | 3 | 6 |
| fixed | C | 0.4 | 0.9 | 0.9 | 0.65 | 9 | 5.0 | 2.3 | 31.5 | 5.0 | 3 | 1 | 6 |
| fixed | D | 0.4 | 0.8 | 0.9 | 0.603333 | 9 | 5.0 | 2.4 | 31.3 | 5.0 | 3 | 2 | 5 |
| structural | A | 0.8 | 0.8 | 1.0 | 0.85 | 10 | 5.0 | 2.9 | 19.1 | 5.0 | 0 | 0 | 0 |
| structural | A-R | 0.7 | 0.7 | 1.0 | 0.765 | 10 | 5.0 | 2.6 | 19.0 | 5.0 | 0 | 2 | 8 |
| structural | B | 0.8 | 0.8 | 1.0 | 0.85 | 10 | 5.0 | 3.0 | 19.1 | 5.0 | 0 | 0 | 10 |
| structural | C | 0.6 | 0.8 | 1.0 | 0.728333 | 10 | 5.0 | 2.7 | 31.4 | 5.0 | 0 | 3 | 7 |
| structural | D | 0.6 | 0.8 | 1.0 | 0.728333 | 10 | 5.0 | 2.6 | 31.0 | 5.0 | 1 | 3 | 6 |

## Rewrite ablation

| index | vector original hit@5 | vector rewritten hit@5 | hybrid original hit@5 | hybrid rewritten hit@5 |
|---|---:|---:|---:|---:|
| fixed | 0.9 | 0.8 | 0.9 | 0.9 |
| structural | 1.0 | 1.0 | 1.0 | 1.0 |

## Threshold sensitivity

| index | rule | raw avg/range | unique avg/range | retained raw avg/range | retained unique avg/range | final avg/range | hit@5 | MRR | avg_irrelevant |
|---|---|---|---|---|---|---|---:|---:|---:|
| fixed | absolute_0.55 | 20.0 (20–20) | 20.0 (20–20) | 20.0 (20–20) | 20.0 (20–20) | 5.0 (5–5) | 0.9 | 0.641667 | 2.5 |
| fixed | absolute_0.65 | 20.0 (20–20) | 20.0 (20–20) | 20.0 (20–20) | 20.0 (20–20) | 5.0 (5–5) | 0.9 | 0.641667 | 2.5 |
| fixed | top1_minus_0.01 | 20.0 (20–20) | 20.0 (20–20) | 2.3 (1–4) | 2.3 (1–4) | 2.3 (1–4) | 0.7 | 0.566667 | 0.7 |
| fixed | top1_minus_0.02 | 20.0 (20–20) | 20.0 (20–20) | 5.8 (1–11) | 5.8 (1–11) | 4.0 (1–5) | 0.9 | 0.641667 | 1.9 |
| fixed | top1_minus_0.03 | 20.0 (20–20) | 20.0 (20–20) | 12.7 (3–20) | 12.7 (3–20) | 4.8 (3–5) | 0.9 | 0.641667 | 2.3 |
| fixed | top1_minus_0.05 | 20.0 (20–20) | 20.0 (20–20) | 20.0 (20–20) | 20.0 (20–20) | 5.0 (5–5) | 0.9 | 0.641667 | 2.5 |
| structural | absolute_0.55 | 20.0 (20–20) | 19.1 (12–20) | 20.0 (20–20) | 19.1 (12–20) | 5.0 (5–5) | 1.0 | 0.85 | 2.9 |
| structural | absolute_0.65 | 20.0 (20–20) | 19.1 (12–20) | 20.0 (20–20) | 19.1 (12–20) | 5.0 (5–5) | 1.0 | 0.85 | 2.9 |
| structural | top1_minus_0.01 | 20.0 (20–20) | 19.1 (12–20) | 2.7 (1–10) | 2.7 (1–10) | 2.2 (1–5) | 1.0 | 0.85 | 0.7 |
| structural | top1_minus_0.02 | 20.0 (20–20) | 19.1 (12–20) | 8.0 (1–20) | 7.2 (1–20) | 3.4 (1–5) | 1.0 | 0.85 | 1.8 |
| structural | top1_minus_0.03 | 20.0 (20–20) | 19.1 (12–20) | 11.4 (3–20) | 10.6 (3–20) | 4.5 (3–5) | 1.0 | 0.85 | 2.6 |
| structural | top1_minus_0.05 | 20.0 (20–20) | 19.1 (12–20) | 19.5 (16–20) | 18.6 (12–20) | 5.0 (5–5) | 1.0 | 0.85 | 2.9 |

## Q11 version stress (separate)

- fixed/vector/q11_filesystem_version: hit=True, rank=1, irrelevant=2
- fixed/lexical/q11_filesystem_version: hit=True, rank=1, irrelevant=1
- fixed/hybrid/q11_filesystem_version: hit=True, rank=1, irrelevant=1
- structural/vector/q11_filesystem_version: hit=True, rank=1, irrelevant=2
- structural/lexical/q11_filesystem_version: hit=True, rank=1, irrelevant=2
- structural/hybrid/q11_filesystem_version: hit=True, rank=1, irrelevant=2

## Notes

- MMR is diversity reranking, not a relevance filter.
- Hit@k requires all evidence groups, not only expected source.
- Threshold variants are sensitivity analysis only.
- Q11 is not part of the main 10.
