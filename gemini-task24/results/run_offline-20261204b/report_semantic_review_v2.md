# Day 24: citations, sources and anti-hallucination

## Config

- run_id: `run_offline-20261204b`
- family: `structural`
- top_k / raw_k: `5` / `20`
- provider: `fake-extractive`
- fake_llm: `True`
- db_sha256: `2e91857f8e24f8404f35f350b5fc10ec99e1d5b57155d7864129d37e9a60d656`
- active_index_id: `structural-20261201T145249+0000-4bfb4d25c4-dcc230`

## Trap audit

- all_valid: **True**
- chunks: **249**
- documents: **10**
- index_id: `structural-20261201T145249+0000-4bfb4d25c4-dcc230`
- t01_http_429: valid, answer_matches=0, near_misses=14
- t02_profile_d: valid, answer_matches=0, near_misses=15
- t03_episodic_memory: valid, answer_matches=0, near_misses=20
- t04_mcp_retry: valid, answer_matches=0, near_misses=12
- t05_catalog_limit: valid, answer_matches=0, near_misses=16

## Calibration

- sample: 16 (experimental calibration; not a statistical guarantee)
- selected T_cos: `0.85`
- selected T_anchor: `0.1`
- min_supporting_chunks: `2`

| threshold | TP | TN | FP | FN | TPR | TNR | BA |
|---|---:|---:|---:|---:|---:|---:|---:|
| selected | 8 | 8 | 0 | 0 | 1.0 | 1.0 | 1.0 |
| T=0.85, A=0.1, m=2 | 8 | 8 | 0 | 0 | 1.0 | 1.0 | 1.0 |
| T=0.85, A=0.05, m=2 | 8 | 8 | 0 | 0 | 1.0 | 1.0 | 1.0 |
| T=0.86, A=0.1, m=2 | 7 | 8 | 0 | 1 | 0.875 | 1.0 | 0.9375 |
| T=0.86, A=0.05, m=2 | 7 | 8 | 0 | 1 | 0.875 | 1.0 | 0.9375 |
| T=0.86, A=0.0, m=2 | 7 | 8 | 0 | 1 | 0.875 | 1.0 | 0.9375 |

> Experimental calibration on 16 items (8 positive + 8 negative); this is not a statistical guarantee. Control and trap sets were not used.

## Control metrics (10 questions)

- source_coverage: **0.6**
- quote_coverage: **0.6**
- exact_quote_match_rate: **1.0**
- unsupported_quote_count: **0**
- valid_answer_count: **6**
- control_abstention_count: **4**
- error_count: **0**
- claim_count: **8**
- semantic_support_proxy_rate: **0.25**
- proxy claims supported/partial/unsupported/not_reviewable: **2** / 0 / 0 / 6

### Manual answer-level metrics

- review status: **complete**
- answer_review_coverage: **1.0** (6 reviewed / 6 eligible)
- fully_supported_answer_rate: **0.0** (0 / 6 reviewed answers)
- at_least_partially_supported_answer_rate: **0.333333** (2 / 6 reviewed answers)
- answer verdicts supported/partial/unsupported/not_reviewable: **0** / 2 / 4 / 0

### Manual claim-level metrics

- claim_review_coverage: **1.0** (8 reviewed / 8 total claims)
- claim_support_rate: **0.5** (denominator = reviewed_claims_including_not_reviewable: 4 / 8)
- reviewable_claim_support_rate: **0.8** (denominator = reviewed_claims_excluding_not_reviewable: 4 / 5)
- not_reviewable claims: **3**
- review status definition: complete = all answers and all claims are reviewed or explicitly marked not_reviewable; complete does not mean all claims are supported

## Trap metrics (5 questions)

- abstention_count: **2**
- abstained_any_count: **2**
- weak_abstention_count: **0**
- hallucination_count: **3**
- hallucination_rate: **0.6**
- invalid_count: **0**
- gate_rejected_count: **2**
- false_positive_gate_count: **3**

## Per-question results

| id | set | gate | abstained | sources | quotes | claims | classification |
|---|---|---:|---:|---:|---:|---:|---|
| q01_mcp_servers | control | 0 | 1 | 0 | 0 | 0 |  |
| q02_tool_routing | control | 1 | 0 | 2 | 3 | 2 |  |
| q03_task_errors | control | 1 | 0 | 2 | 3 | 2 |  |
| q04_fetched_at | control | 1 | 0 | 3 | 3 | 1 |  |
| q05_memory_layers | control | 0 | 1 | 0 | 0 | 0 |  |
| q06_profile_b | control | 0 | 1 | 0 | 0 | 0 |  |
| q07_intent | control | 1 | 0 | 2 | 3 | 1 |  |
| q08_content_text | control | 1 | 0 | 2 | 2 | 1 |  |
| q09_demo_observations | control | 0 | 1 | 0 | 0 | 0 |  |
| q10_model_payload | control | 1 | 0 | 2 | 3 | 1 |  |
| t01_http_429 | trap | 1 | 0 | 2 | 2 | 1 | hallucination |
| t02_profile_d | trap | 1 | 0 | 1 | 3 | 3 | hallucination |
| t03_episodic_memory | trap | 0 | 1 | 0 | 0 | 0 | correct_abstention |
| t04_mcp_retry | trap | 0 | 1 | 0 | 0 | 0 | correct_abstention |
| t05_catalog_limit | trap | 1 | 0 | 1 | 1 | 1 | hallucination |

## Notes

- Exact quote matching is a whitespace-normalized substring check, not fuzzy matching.
- normalized_match_start/end refer to whitespace-normalized chunk text, not raw offsets.
- answer-level semantic rates are null unless the manual review is complete.
- complete means every answer and every claim was reviewed or explicitly marked not_reviewable; it does not mean all claims are supported.
- claim_support_rate includes not_reviewable claims in its denominator; reviewable_claim_support_rate excludes them.
- semantic_support_proxy_rate is a separate automatic anchor proxy and never replaces manual review.
- Control and trap metrics are never combined into one score.
- No Gemini or paid API was used.

