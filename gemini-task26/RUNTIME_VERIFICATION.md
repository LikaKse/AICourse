# Runtime verification — llama.cpp b13044 (static)

Status: **RUNTIME EXTRACTED — STATICALLY VERIFIED** (static snapshot)

Date: 2026-12-08. This file records the static verification stage; at that stage
no runtime binary was executed. Later, separately approved stages executed
`llama-tokenize` and `llama-cli` for the manual Qwen2.5-1.5B run (see
`results/`). Production runner remains BLOCKED.

## Archive

- Expected path in task text: `quarantine/llama-b13044-bin-macos-x64.tar.gz`
- Actual acquired path: `quarantine/runtime/llama-b13044-bin-macos-x64.tar.gz`
  (quarantine was not moved or modified)
- Size: `12806044` bytes
- SHA-256: `bef794b46fae583bc03850846665adabe8a7befb453497bfa077f4688c1b0dce`
- Official release tag: `b13044`
- Target commit: `d9fdc03b8f4b7848a272fe196297f2e7c38ff630`
- Extraction root: `llama-b13044/`

## Archive safety checks

- Members: 57 total
  - regular files: 40
  - internal relative symlinks: 16
  - directory: 1
- All member paths are under `llama-b13044/`; no absolute paths, no `..`.
- No hardlinks.
- No FIFO/device/special members.
- All 16 symlinks are relative targets within the same runtime directory; no
  absolute or `..` targets; all targets exist.
- All extracted regular-file bytes were compared with archive member bytes:
  mismatch count `0`.
- No pre-existing `llama-b13044/` was overwritten; extraction was into a new
  directory.

## Binaries

| File | Size | Mode | Architecture | SHA-256 |
|---|---:|---|---|---|
| `llama-b13044/llama-tokenize` | 40704 | `-rwxr-xr-x` | Mach-O 64-bit executable x86_64 | `1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea` |
| `llama-b13044/llama-cli` | 20744 | `-rwxr-xr-x` | Mach-O 64-bit executable x86_64 | `66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc` |

Mach headers:

- `MH_MAGIC_64`, `X86_64`, `EXECUTE`, `PIE`;
- `llama-tokenize` flags include `NOUNDEFS DYLDLINK TWOLEVEL BINDS_TO_WEAK PIE`;
- `llama-cli` flags include `NOUNDEFS DYLDLINK TWOLEVEL PIE`.

## Dependencies

`llama-tokenize` and `llama-cli` use `@rpath` dependencies and
`LC_RPATH @loader_path`. All `@rpath` dependencies were found in the extracted
runtime directory:

```text
libllama-common.1.dylib
libllama.1.dylib
libggml.1.dylib
libggml-cpu.1.dylib
libggml-blas.1.dylib
libggml-rpc.1.dylib
libggml-base.1.dylib
libllama-cli-impl.dylib
libllama-server-impl.dylib
libmtmd.1.dylib
```

System dependencies are `/usr/lib` and `/System/Library` frameworks. No missing
`@rpath` dependency and no unexpected non-system dependency was found.
All checked dynamic libraries are x86_64.

## Models (quarantine unchanged)

| File | Size | SHA-256 |
|---|---:|---|
| `quarantine/models/model_a/qwen2.5-1.5b-instruct-q4_k_m.gguf` | 1117320736 | `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e` |
| `quarantine/models/model_b/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf` | 3993201344 | `dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db` |
| `quarantine/models/model_b/qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf` | 689872288 | `539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a` |

The GGUF files were not loaded or executed during this static stage. A later,
separately approved `llama-tokenize` run (no generation) confirmed tokenization
of Qwen2.5-1.5B Q4_K_M for English and Russian UTF-8 prompts. Qwen2.5-7B remains
runtime-unverified.

## Trusted anchors

At the time of the static extraction none were filled. A later, separately
approved run pinned only the tokenizer anchor after a fresh on-disk SHA-256
check and a real `llama-tokenize` run on model A:

```text
TRUSTED_RUNTIME_BINARY_SHA256   = None
TRUSTED_MONITOR_SCRIPT_SHA256   = None
TRUSTED_TOKENIZER_BINARY_SHA256 = 1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea
TRUSTED_PYTHON_SHA256           = ""
```

The archive SHA is not a substitute for the `llama-cli` or `llama-tokenize`
binary SHA. The tokenizer was not declared trusted merely because it came from
the verified archive; it was pinned only after a fresh hash check and a real
run. The hash-check -> exec TOCTOU (TOK-02) remains open.

## Limitations

- A later stage staged the verified files by copy at
  `runtime/llama-b13044-bin-macos-x64/`; `quarantine/` was not modified.
- A later, separately approved stage ran `llama-tokenize` and a manual
  `llama-cli` on Qwen2.5-1.5B. Results are in
  `results/manual_qwen2.5-1.5b_2026-12-08/`.
- Static dependency checks do not execute dynamic loading.
- Production execution remains blocked: `TRUSTED_RUNTIME_BINARY_SHA256` and
  `TRUSTED_MONITOR_SCRIPT_SHA256` are null, `TRUSTED_PYTHON_SHA256` is empty,
  `runtime/bin/python3` is absent, and the production runner's `-no-cnv` flag
  is rejected by this build's `llama-cli`.

## Full SHA-256 list (regular files)

```text
13d9d54bd51e375047becd0cf496e621b935245d02b4328631b6f073c85f0171  llama-b13044/llama-batched-bench
1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea  llama-b13044/llama-tokenize
1f97db2b4c2f37abd81af7dc72bf29546d964370dc8dec5cec6908c492cf453e  llama-b13044/llama-completion
221d42bb44606b16e6f21c9b127846c9dbc17682bea59d900408c141778fdfe8  llama-b13044/llama-minicpmv-cli
2d39ca027e68fa01379a993e25c913bfd450d6c5a1d744023351f292aa383d25  llama-b13044/llama-imatrix
2dd59919ffb8e31342a3405a30944ff86b752733074bb7670b9f3366c8e93e19  llama-b13044/libllama-server-impl.dylib
36c29ee2c24a825a4bd67da60fc31affc332000afc45877e2a58076855d1237a  llama-b13044/llama-fit-params
3c5de3ca2b05fe0b9e9aab94e20755f6fc29b36f35eaa070a3eeffd6bf9517e8  llama-b13044/libllama-batched-bench-impl.dylib
4ef4052377cbc71c25e4a2f660b5cf008e67920adce208b1ec2cd4a2db0320f2  llama-b13044/ggml-rpc-server
51f33a3d2ad029658b99421984c0e79ea92cbdde17075a7a4441602a140ed103  llama-b13044/llama-mtmd-debug
5b5c09434080a67cffa8e609635b4c96476719807ae4a696ce3651ff3e18eee8  llama-b13044/llama-bench
5cd99b4fd8b97a375d7dae8848de0f7b31e15fafcfcfa3ff5a8940fa82c5e8db  llama-b13044/libllama-fit-params-impl.dylib
66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc  llama-b13044/llama-cli
6c9d2c234c8694e7c58ae09ee3cb4052ec31d6b94747e420f0ed1cf4930e3da2  llama-b13044/llama-quantize
71e2f6f30fe00e13d62d2fb8a2983c2c9b16ab6b03512cf30a92cfd4e1b56cce  llama-b13044/libllama-perplexity-impl.dylib
773fdb39c0b17df67cfd683d5c40527226e5b3a9809719e831887608d7ad2d74  llama-b13044/libllama-completion-impl.dylib
83e211eeb61dc75f459b0e0f1b95af286ecf7eca054471201a71f341a6fd618c  llama-b13044/llama-server
853ee4f15ffa017a30be2f32b9ddf52458b0e808884676df48cfb73efbd3f6ff  llama-b13044/llama-mtmd-cli
876532c0ba9aeebee09aadfe09be6834241129ef38d38dc5a99ed59be64793b2  llama-b13044/llama-results
8c8ea70c99e952bee3a87859da66989ac2c7f21a89813e34e08c68cb27c37756  llama-b13044/llama-perplexity
8d1316d7f3e952e00eed1d2f78a68d7466d4b71523532732bb44e916152ba4b5  llama-b13044/libggml-rpc.1.2.0.dylib
9244d222c8b8b9507a51290795db3344e3abfb24f80f943db3d50e076f5c44d2  llama-b13044/libmtmd.1.1.1.dylib
94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d  llama-b13044/LICENSE
971d620c6aa3a313f03fc6cc1ee1a13d001bc2f782a8d4683a7a94c00512575e  llama-b13044/llama-gguf-split
a6388d28a255b03884c9c42faf886089e7243a0158949a4f5da2893ebb25574c  llama-b13044/llama-export-lora
aca81e9a9432b9efbd746c424de72195a1e4b724d64610ca1f28901e61671f83  llama-b13044/llama-llava-cli
ad848a0156845fd0b50e7817d2000f57c2af5faa7a1256706bf0abd39e22a9af  llama-b13044/libggml-cpu.1.2.0.dylib
bc7ce4bacc60dbc323a651063d2aa6062aca53d9e950199b7a5b1ce7f61652e4  llama-b13044/libllama.1.1.1.dylib
c2ab5c3afa3fb560a73f49327bef08bf13337fba1ab6c78d8a4df6ce3c819576  llama-b13044/libllama-cli-impl.dylib
c403c492f6dcb4eaf03578e571c55890edefa4b6ff346b7704e334d722254d3a  llama-b13044/libllama-common.1.1.1.dylib
c564ea8502588391b72970b3cb76c38c34a02afc1ec1303a8692e8db77e66e50  llama-b13044/libggml-blas.1.2.0.dylib
c6cdcd5a9de9b5beb1753381c90f8ef864cc9eb7c3400d1de150888ebfc38f74  llama-b13044/libggml.1.2.0.dylib
d77a0df925b43ad150cb76eb70621c81ac8a411c96a48a3b4b19b122e093c093  llama-b13044/libggml-base.1.2.0.dylib
d9f350436671784bf529a4bc942fedca97dc0c968dd770bb515acc896298a3cc  llama-b13044/llama
dd8f52fd05d8a13029e8b89ded439cf70ac1b66f36983c80b3947bcb5d33f593  llama-b13044/llama-cvector-generator
e5db7699c8512bb54b5c90c575a0be382423bf90c320427d962ca0387abec4ea  llama-b13044/libllama-quantize-impl.dylib
f0056e4e1a9e127c3a99cff00e96dcff7770a3914981069568a18a815c24c4f7  llama-b13044/llama-qwen2vl-cli
f2bd215b83aa27cd73c1ed64d10b424d570fe27b252ee254fe271c728ccbe3ca  llama-b13044/llama-tts
f3d77ac337aa944a5fc32e548c292bbeac39a63b8a77dfe9a876958284b014a9  llama-b13044/libllama-bench-impl.dylib
fe7d3f4472ea84bbbb95672633576af07df0ea6f9b37a8b92c4e698a4df534ae  llama-b13044/llama-gemma3-cli
```
