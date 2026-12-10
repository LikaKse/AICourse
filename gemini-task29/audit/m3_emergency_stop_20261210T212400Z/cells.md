| run_id | model | ctx | prompt | question | status | attempts | valid | reason |
|---|---|---|---|---|---|---|---|---|
| C01_q01_mcp_servers | smollm-q4 | 1024 | P1 | q01_mcp_servers | completed_valid | 2 | yes | attempt guard=low_free_pages; later attempt valid |
| C01_q02_tool_routing | smollm-q4 | 1024 | P1 | q02_tool_routing | completed_valid | 2 | yes | attempt guard=low_free_pages; later attempt valid |
| C01_q03_task_errors | smollm-q4 | 1024 | P1 | q03_task_errors | completed_valid | 1 | yes |  |
| C01_q04_fetched_at | smollm-q4 | 1024 | P1 | q04_fetched_at | completed_valid | 1 | yes |  |
| C01_q05_memory_layers | smollm-q4 | 1024 | P1 | q05_memory_layers | completed_valid | 1 | yes |  |
| C01_q06_profile_b | smollm-q4 | 1024 | P1 | q06_profile_b | completed_valid | 1 | yes |  |
| C01_q07_intent | smollm-q4 | 1024 | P1 | q07_intent | completed_valid | 1 | yes |  |
| C01_q08_content_text | smollm-q4 | 1024 | P1 | q08_content_text | completed_valid | 1 | yes |  |
| C01_q09_demo_observations | smollm-q4 | 1024 | P1 | q09_demo_observations | completed_valid | 1 | yes |  |
| C01_q10_model_payload | smollm-q4 | 1024 | P1 | q10_model_payload | completed_valid | 1 | yes |  |
| C02_q01_mcp_servers | smollm-q4 | 1024 | P2 | q01_mcp_servers | context_overflow | 0 | no | prompt 979 > budget 832 |
| C02_q02_tool_routing | smollm-q4 | 1024 | P2 | q02_tool_routing | context_overflow | 0 | no | prompt 977 > budget 832 |
| C02_q03_task_errors | smollm-q4 | 1024 | P2 | q03_task_errors | context_overflow | 0 | no | prompt 944 > budget 832 |
| C02_q04_fetched_at | smollm-q4 | 1024 | P2 | q04_fetched_at | completed_valid | 1 | yes |  |
| C02_q05_memory_layers | smollm-q4 | 1024 | P2 | q05_memory_layers | context_overflow | 0 | no | prompt 1098 > budget 832 |
| C02_q06_profile_b | smollm-q4 | 1024 | P2 | q06_profile_b | completed_valid | 1 | yes |  |
| C02_q07_intent | smollm-q4 | 1024 | P2 | q07_intent | completed_valid | 1 | yes |  |
| C02_q08_content_text | smollm-q4 | 1024 | P2 | q08_content_text | completed_valid | 1 | yes |  |
| C02_q09_demo_observations | smollm-q4 | 1024 | P2 | q09_demo_observations | interrupted | 1 | no | stopped by SIGTERM 21:24; partial artifacts, no runs.jsonl row |
| C02_q10_model_payload | smollm-q4 | 1024 | P2 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C03_q01_mcp_servers | smollm-q4 | 2048 | P1 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C03_q02_tool_routing | smollm-q4 | 2048 | P1 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C03_q03_task_errors | smollm-q4 | 2048 | P1 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C03_q04_fetched_at | smollm-q4 | 2048 | P1 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C03_q05_memory_layers | smollm-q4 | 2048 | P1 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C03_q06_profile_b | smollm-q4 | 2048 | P1 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C03_q07_intent | smollm-q4 | 2048 | P1 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C03_q08_content_text | smollm-q4 | 2048 | P1 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C03_q09_demo_observations | smollm-q4 | 2048 | P1 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C03_q10_model_payload | smollm-q4 | 2048 | P1 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C04_q01_mcp_servers | smollm-q4 | 2048 | P2 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C04_q02_tool_routing | smollm-q4 | 2048 | P2 | q02_tool_routing | context_overflow | 0 | no | prompt 1983 > budget 1856 |
| C04_q03_task_errors | smollm-q4 | 2048 | P2 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C04_q04_fetched_at | smollm-q4 | 2048 | P2 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C04_q05_memory_layers | smollm-q4 | 2048 | P2 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C04_q06_profile_b | smollm-q4 | 2048 | P2 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C04_q07_intent | smollm-q4 | 2048 | P2 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C04_q08_content_text | smollm-q4 | 2048 | P2 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C04_q09_demo_observations | smollm-q4 | 2048 | P2 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C04_q10_model_payload | smollm-q4 | 2048 | P2 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C05_q01_mcp_servers | qwen-q4 | 1024 | P1 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C05_q02_tool_routing | qwen-q4 | 1024 | P1 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C05_q03_task_errors | qwen-q4 | 1024 | P1 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C05_q04_fetched_at | qwen-q4 | 1024 | P1 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C05_q05_memory_layers | qwen-q4 | 1024 | P1 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C05_q06_profile_b | qwen-q4 | 1024 | P1 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C05_q07_intent | qwen-q4 | 1024 | P1 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C05_q08_content_text | qwen-q4 | 1024 | P1 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C05_q09_demo_observations | qwen-q4 | 1024 | P1 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C05_q10_model_payload | qwen-q4 | 1024 | P1 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C06_q01_mcp_servers | qwen-q4 | 1024 | P2 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C06_q02_tool_routing | qwen-q4 | 1024 | P2 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C06_q03_task_errors | qwen-q4 | 1024 | P2 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C06_q04_fetched_at | qwen-q4 | 1024 | P2 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C06_q05_memory_layers | qwen-q4 | 1024 | P2 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C06_q06_profile_b | qwen-q4 | 1024 | P2 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C06_q07_intent | qwen-q4 | 1024 | P2 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C06_q08_content_text | qwen-q4 | 1024 | P2 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C06_q09_demo_observations | qwen-q4 | 1024 | P2 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C06_q10_model_payload | qwen-q4 | 1024 | P2 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C07_q01_mcp_servers | qwen-q4 | 2048 | P1 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C07_q02_tool_routing | qwen-q4 | 2048 | P1 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C07_q03_task_errors | qwen-q4 | 2048 | P1 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C07_q04_fetched_at | qwen-q4 | 2048 | P1 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C07_q05_memory_layers | qwen-q4 | 2048 | P1 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C07_q06_profile_b | qwen-q4 | 2048 | P1 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C07_q07_intent | qwen-q4 | 2048 | P1 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C07_q08_content_text | qwen-q4 | 2048 | P1 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C07_q09_demo_observations | qwen-q4 | 2048 | P1 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C07_q10_model_payload | qwen-q4 | 2048 | P1 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C08_q01_mcp_servers | qwen-q4 | 2048 | P2 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C08_q02_tool_routing | qwen-q4 | 2048 | P2 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C08_q03_task_errors | qwen-q4 | 2048 | P2 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C08_q04_fetched_at | qwen-q4 | 2048 | P2 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C08_q05_memory_layers | qwen-q4 | 2048 | P2 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C08_q06_profile_b | qwen-q4 | 2048 | P2 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C08_q07_intent | qwen-q4 | 2048 | P2 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C08_q08_content_text | qwen-q4 | 2048 | P2 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C08_q09_demo_observations | qwen-q4 | 2048 | P2 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C08_q10_model_payload | qwen-q4 | 2048 | P2 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C09_q01_mcp_servers | qwen-q8 | 1024 | P1 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C09_q02_tool_routing | qwen-q8 | 1024 | P1 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C09_q03_task_errors | qwen-q8 | 1024 | P1 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C09_q04_fetched_at | qwen-q8 | 1024 | P1 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C09_q05_memory_layers | qwen-q8 | 1024 | P1 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C09_q06_profile_b | qwen-q8 | 1024 | P1 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C09_q07_intent | qwen-q8 | 1024 | P1 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C09_q08_content_text | qwen-q8 | 1024 | P1 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C09_q09_demo_observations | qwen-q8 | 1024 | P1 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C09_q10_model_payload | qwen-q8 | 1024 | P1 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C10_q01_mcp_servers | qwen-q8 | 1024 | P2 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C10_q02_tool_routing | qwen-q8 | 1024 | P2 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C10_q03_task_errors | qwen-q8 | 1024 | P2 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C10_q04_fetched_at | qwen-q8 | 1024 | P2 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C10_q05_memory_layers | qwen-q8 | 1024 | P2 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C10_q06_profile_b | qwen-q8 | 1024 | P2 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C10_q07_intent | qwen-q8 | 1024 | P2 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C10_q08_content_text | qwen-q8 | 1024 | P2 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C10_q09_demo_observations | qwen-q8 | 1024 | P2 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C10_q10_model_payload | qwen-q8 | 1024 | P2 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C11_q01_mcp_servers | qwen-q8 | 2048 | P1 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C11_q02_tool_routing | qwen-q8 | 2048 | P1 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C11_q03_task_errors | qwen-q8 | 2048 | P1 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C11_q04_fetched_at | qwen-q8 | 2048 | P1 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C11_q05_memory_layers | qwen-q8 | 2048 | P1 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C11_q06_profile_b | qwen-q8 | 2048 | P1 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C11_q07_intent | qwen-q8 | 2048 | P1 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C11_q08_content_text | qwen-q8 | 2048 | P1 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C11_q09_demo_observations | qwen-q8 | 2048 | P1 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C11_q10_model_payload | qwen-q8 | 2048 | P1 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
| C12_q01_mcp_servers | qwen-q8 | 2048 | P2 | q01_mcp_servers | not_started | 0 | no | not reached before emergency stop |
| C12_q02_tool_routing | qwen-q8 | 2048 | P2 | q02_tool_routing | not_started | 0 | no | not reached before emergency stop |
| C12_q03_task_errors | qwen-q8 | 2048 | P2 | q03_task_errors | not_started | 0 | no | not reached before emergency stop |
| C12_q04_fetched_at | qwen-q8 | 2048 | P2 | q04_fetched_at | not_started | 0 | no | not reached before emergency stop |
| C12_q05_memory_layers | qwen-q8 | 2048 | P2 | q05_memory_layers | not_started | 0 | no | not reached before emergency stop |
| C12_q06_profile_b | qwen-q8 | 2048 | P2 | q06_profile_b | not_started | 0 | no | not reached before emergency stop |
| C12_q07_intent | qwen-q8 | 2048 | P2 | q07_intent | not_started | 0 | no | not reached before emergency stop |
| C12_q08_content_text | qwen-q8 | 2048 | P2 | q08_content_text | not_started | 0 | no | not reached before emergency stop |
| C12_q09_demo_observations | qwen-q8 | 2048 | P2 | q09_demo_observations | not_started | 0 | no | not reached before emergency stop |
| C12_q10_model_payload | qwen-q8 | 2048 | P2 | q10_model_payload | not_started | 0 | no | not reached before emergency stop |
