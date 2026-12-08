# Day26 controlled acquisition record

Date: 2026-12-08  
Mode: quarantine only. No runtime extraction, no binary execution, no
production state, no trusted-anchor update.

## Runtime archive

- Official URL: https://github.com/ggml-org/llama.cpp/releases/download/b13044/llama-b13044-bin-macos-x64.tar.gz
- Repository: `ggml-org/llama.cpp`
- Release tag: `b13044`
- Release target commit: `d9fdc03b8f4b7848a272fe196297f2e7c38ff630`
- Asset name: `llama-b13044-bin-macos-x64.tar.gz`
- Asset size: `12806044` bytes
- Published asset digest (GitHub API): `sha256:bef794b46fae583bc03850846665adabe8a7befb453497bfa077f4688c1b0dce`
- Expected SHA-256: `bef794b46fae583bc03850846665adabe8a7befb453497bfa077f4688c1b0dce`
- Computed SHA-256: `bef794b46fae583bc03850846665adabe8a7befb453497bfa077f4688c1b0dce`
- Verification: PASS
- Quarantine path: `quarantine/runtime/llama-b13044-bin-macos-x64.tar.gz`

Archive metadata was inspected with `tar -tzf` / `tar -tvzf`; it was **not**
extracted. The archive contains `llama-b13044/llama-cli`,
`llama-b13044/llama-server` and `llama-b13044/llama-tokenize` (tokenizer size
`40704` bytes according to archive metadata).

## Model A

- Official URL: https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/dd26da440ef0330c47919d1ecae0966d24022222/qwen2.5-1.5b-instruct-q4_k_m.gguf
- Repository: `Qwen/Qwen2.5-1.5B-Instruct-GGUF`
- Revision: `dd26da440ef0330c47919d1ecae0966d24022222`
- File: `qwen2.5-1.5b-instruct-q4_k_m.gguf`
- Size: `1117320736` bytes
- Expected SHA-256: `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`
- Computed SHA-256: `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`
- Verification: PASS
- Quarantine path: `quarantine/models/model_a/qwen2.5-1.5b-instruct-q4_k_m.gguf`

## Model B — part 1

- Official URL: https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/293ca9a10157b0e5fc5cb32af8b636a88bede891/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf
- Repository: `Qwen/Qwen2.5-7B-Instruct-GGUF`
- Revision: `293ca9a10157b0e5fc5cb32af8b636a88bede891`
- File: `qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf`
- Size: `3993201344` bytes
- Expected SHA-256: `dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db`
- Computed SHA-256: `dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db`
- Verification: PASS
- Quarantine path: `quarantine/models/model_b/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf`

## Model B — part 2

- Official URL: https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/293ca9a10157b0e5fc5cb32af8b636a88bede891/qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf
- Repository: `Qwen/Qwen2.5-7B-Instruct-GGUF`
- Revision: `293ca9a10157b0e5fc5cb32af8b636a88bede891`
- File: `qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf`
- Size: `689872288` bytes
- Expected SHA-256: `539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a`
- Computed SHA-256: `539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a`
- Verification: PASS
- Quarantine path: `quarantine/models/model_b/qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf`

## Tokenizer

No separate tokenizer artifact was downloaded. The runtime archive contains
`llama-b13044/llama-tokenize`, but its official CLI usage is based on
`-m`, `-f`/`--file`, `--ids`, `--stdin`, and `--show-count`; it does not expose
the JSON contract required by `day26_tokenizer.py`
(`--prompt-file`, `--output-json`, JSON with `token_ids` or `count`). The
tokenizer is therefore **not confirmed** for production token counting.

## Disk

- Quarantine size: approximately `5.4G`.
- Free space after acquisition: approximately `633Gi`.
