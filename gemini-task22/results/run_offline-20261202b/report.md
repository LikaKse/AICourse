# Day 22 RAG report

## Summary

- questions: **10**
- planned requests: **20**
- used requests: **20**
- no-rag correct: **0**
- rag correct: **8**
- delta correct: **8**
- retrieval misses: **0**
- generation misses: **11**
- manual review: **1**
- llm errors: **0**

## Retrieval by family

| family | hit rate | doc hit rate | hit@1 | hit@3 | hit@5 | MRR |
|---|---:|---:|---:|---:|---:|---:|
| structural | 1.0 | 1.0 | 0.8 | 0.8 | 1.0 | 0.85 |

## Questions

| id | mode | family | retrieval | rank | answer | error | citation |
|---|---|---|---:|---:|---|---|---:|
| q01_mcp_servers | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q01_mcp_servers | rag | structural | hit | 1 | correct | correct | 1 |
| q02_tool_routing | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q02_tool_routing | rag | structural | hit | 1 | correct | correct | 1 |
| q03_task_errors | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q03_task_errors | rag | structural | hit | 4 | correct | correct | 1 |
| q04_fetched_at | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q04_fetched_at | rag | structural | hit | 4 | correct | correct | 1 |
| q05_memory_layers | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q05_memory_layers | rag | structural | hit | 1 | correct | correct | 1 |
| q06_profile_b | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q06_profile_b | rag | structural | hit | 1 | correct | correct | 1 |
| q07_intent | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q07_intent | rag | structural | hit | 1 | correct | correct | 1 |
| q08_content_text | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q08_content_text | rag | structural | hit | 1 | correct | correct | 1 |
| q09_demo_observations | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q09_demo_observations | rag | structural | hit | 1 | incorrect | generation_miss | 1 |
| q10_model_payload | no-rag | none | n/a |  | incorrect | generation_miss | 1 |
| q10_model_payload | rag | structural | hit | 1 | manual_review | manual_review | 1 |

## Notes

- Retrieval hit requires expected source plus evidence anchors; document hit is diagnostic only.
- Expected answers and evaluation criteria are never placed in prompts.
- Q09 is a scripted generation miss; Q10 is a scripted partial answer for manual_review in the offline FakeLLM run.
- No Gemini request was made while producing this offline report.

