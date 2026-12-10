# Day29 — M4.20 Authorized Matrix Run

**Execution status: `PASS` (completed)**

The authorized matrix completed in full: **94/94 planned cells `completed_valid`,
26/26 overflow cells skipped, 0 failed, 0 timeout, 0 interrupted, 0 guard
stops.** Quality is an experimental result and is reported separately below;
it is not an execution failure.

Audit directory:
`gemini-task29/audit/m4.20_authorized_run_20261210T190543Z/`

Run directory:
`gemini-task29/results/m419_ready_20261210T190107Z/`

---

## 1. Authorized parameters

| Item | Value |
|---|---|
| Plan | `results/m4.9_plan_20261210T170825Z/plan.json` |
| Plan file SHA-256 | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| Canonical `matrix.plan_sha256` | `b5ef957290beab3cc959dd05a2d36bd9eaa57126180c9df11af2b7e35ade544b` |
| Run directory | `results/m419_ready_20261210T190107Z` |
| Cells | 120 (94 planned / 26 overflow) |
| Command start | `2026-12-10T19:06:14Z` |
| Matrix start | `2026-12-10T19:06:20Z` |
| Matrix finish | `2026-12-10T19:25:12Z` |
| Wall duration | 18m52s |
| Exit code | **0** |

Exact command (unchanged from approval):

```bash
cd /Users/ksevskayanzela/work/AICourse/gemini-task29

PYTHONDONTWRITEBYTECODE=1 python3 -B matrix.py --run --approved \
  --plan-path results/m4.9_plan_20261210T170825Z/plan.json \
  --plan-sha256 a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651 \
  --resume results/m419_ready_20261210T190107Z
```

## 2. Final preflight (immediately before launch)

`last_preflight.json` — all checks PASS:

- Git `main`, only `?? gemini-task29/`, `git diff --check` exit 0.
- Code/docs/tests and Guard hashes match M4.18/M4.19; plan/manifest and
  historical artifacts unchanged.
- Plan file SHA `a69ab73f…bcba651`, canonical `b5ef9572…0e544b`, manifest path/
  SHA/counts match; 120 unique cells / 94 planned / 26 overflow.
- CLI `--plan-sha256` verified: it is compared with the **file** SHA after
  hashing the exact byte snapshot; the canonical digest is checked separately
  in `run_matrix`.
- Run directory: real directory, no symlink components, mode `0700`, owner
  uid 501, only `plan.json`/`run_meta.json`/`runs.jsonl`, all regular
  `nlink=1`.
- No llama, matrix or smoke process; no competing writer.
- All 3 models VERIFIED read-only; tokenizer hash matches.
- Fresh Memory Guard preflight: **PASS**, no violations, no llama processes,
  available 7835.8 MiB (reserve 1536), swap free ≥512 MiB, disk ~648 GiB.

## 3. Execution result

| Metric | Value |
|---|---:|
| Journal rows | **120** (120 unique) |
| Planned rows | **94** |
| Overflow rows | **26** |
| `completed_valid` | **94** |
| `failed` | **0** |
| `timeout` | **0** |
| `interrupted` | **0** |
| `guard_interrupted` | **0** |
| `data_integrity_error` | **0** |
| `not_started` | **0** |
| attempts total | **94** |
| termination_failed | **0** |
| guard_stopped | **False** |
| `stopped_reason` | `None` |
| `stopped.json` | `{}` |
| exit codes | 94 × `0` |
| stop reasons | `eos`: 56, `max_tokens`: 38 |

`summary.json`, `progress.json` and `runs.jsonl` agree: 120 cells total,
94 completed, 26 overflow.

## 4. Guard

- Fresh preflight: `ok=True`, violations `[]`, no llama processes/zombies.
- Per-cell `pre_sample_ok`: **94/94 true**.
- Per-cell `post_sample_ok`: **94/94 true**.
- Rows with guard violations: **0**.
- Rows with `stop_requested`: **0**.
- Rows with `termination`: **0**.
- Guard did not stop the matrix; no limit was changed or bypassed.

See `guard_events.json`.

## 5. Quality outcome (experimental result, not execution failure)

| Metric | Value |
|---|---:|
| Quality evaluated | 94 |
| `quality_usable` | **1** |
| `quality_complete` | **1** |
| `quality_not_computed` | 0 |
| `quality_accuracy` (usable rate, not factual accuracy) | **0.0106** |
| Factual correct (`factual_correct`) | **30 / 94 = 31.9%** |
| Needs manual review | 93 |
| Truncated | 38 |
| Citation compliance failure | 56 |
| Evidence-copy suspected | 38 |

**Interpretation:** `quality_accuracy = 0.0106` is
`quality_usable / quality_evaluated` (1/94), not factual accuracy. Factual
correctness is 30/94 = 31.9%. The low usability is driven by citation failures,
truncation and evidence-copy flags. This is a substantive experimental result
requiring analysis; it does not indicate a run failure and is not a Guard or
infrastructure failure.

## 6. Artifacts and safety

- Run directory: 667 files, **0 symlinks, 0 hard links, 0 non-regular files,
  0 `.tmp` files**.
- Run directory mode `0700`, owner uid 501.
- Key files:
  - `runs.jsonl` 1.28 MB, `summary.json` 1.94 MB, `preflight.json`,
    `progress.json`, `resume_meta.json`, `stopped.json`.
  - 94 cell directories with `answer.txt`, `metrics.json`, `stdout.txt`,
    `stderr.txt` (+ prompt/system/command files).
- All 94 cell artifact sets are complete; all `metrics.json` parse; no empty
  answers; matrix-level `run.stderr` is empty. Per-cell llama `stderr.txt`
  contains informational logs (including llama.cpp's generic local-server
  "no API key / CORS" warning); a scan for `error|failed|exception|abort|assert`
  matched **0** files.
- No llama/matrix/smoke processes remain.

Key hashes: `checksums.txt`; full per-cell status: `per_cell_status.json`;
aggregate analysis: `run_analysis.txt`; safety: `run_dir_safety.txt`.

## 7. Preservation

`preservation_check.txt`: **0 changes** in 33 code/docs/tests and 6 protected
artifacts. M4.9 plan/manifest, historical `m3_plan.json`, historical
`runs.jsonl`, `progress.json`, `resume_meta.json` are unchanged. The prepared
run's `plan.json` and `run_meta.json` are unchanged; only the authorized run
artifacts were added/modified. No commit/push.

## 8. Errors

- Matrix exit code: **0**.
- Matrix-level stderr: **empty**.
- Cell failures/timeouts/interruptions/guard stops: **0**.
- No unexplained errors.

The only non-clean aspects are the experimental quality metrics in section 5,
which are outcomes to analyze, not execution errors.

## 9. Status

`PASS` — the authorized matrix completed fully (94/94 planned cells valid,
26 overflow skipped, no failures, no Guard stops), with all preflight checks
passed and historical/protected artifacts preserved.

Quality analysis is the next scientific step; this report does not reinterpret
the low usability/citation results as a successful model evaluation.
