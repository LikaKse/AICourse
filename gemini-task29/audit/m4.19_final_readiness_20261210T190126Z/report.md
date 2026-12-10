# Day29 — M4.19 Final Run Readiness & Approval

**Status: `READY_FOR_APPROVAL`**

Preparation only. No experimental matrix, `matrix.run_matrix`, real model,
`llama-cli`, `llama-tokenize`, GGUF load, E5, evaluator or smoke was executed.
Memory Guard and its limits were not changed. M4.9 plan/manifest and historical
results are unchanged. No commit/push was performed.

Audit directory:
`gemini-task29/audit/m4.19_final_readiness_20261210T190126Z/`

This is **not** an authorization. See section 9.

---

## 1. Baseline

- Branch: `main`; `git status` remains `?? gemini-task29/`; `git diff --check`
  exit 0. The project is untracked in git; no M4.19 source change occurred.
- Current code/docs/tests SHA-256 exactly match the M4.17 post-state and the
  M4.18 audited state (33/33 entries); M4.18's 6 protected artifacts are
  unchanged.
- No P0/P1/P2 remained after M4.18. The 8 P3 observations are documented for
  explicit user decision.

## 2. Approved plan

| Item | Value |
|---|---|
| Path | `results/m4.9_plan_20261210T170825Z/plan.json` |
| File SHA-256 | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| Canonical SHA-256 | `b5ef957290beab3cc959dd05a2d36bd9eaa57126180c9df11af2b7e35ade544b` |
| Cells | 120 (94 planned / 26 overflow) |
| Duplicate run_id | 0 |
| Manifest | matches path, SHA and counts |
| Models | 3/3 VERIFIED (read-only hash, no inference) |
| Tokenizer | local SHA/build/commit match |

Multiple plan-like files exist (historical `m3_plan.json`, m3 matrix snapshot,
emergency snapshots, M4.9). Only M4.9 has a `manifest.json`, and only M4.9 is
identified by M4.16–M4.18 and the explicit `--plan-path` in DEMO. Selection is
evidence-based, not automatic. Details: `plan_verification.md`.

## 3. Prepared run directory

```
results/m419_ready_20261210T190107Z
```

- inside `gemini-task29/results/`, no symlink components;
- mode **0700**, owner uid 501 (effective uid 501);
- exactly `plan.json` (`a69ab73f…`), `run_meta.json`, `runs.jsonl`;
- all files regular, `nlink == 1`, mode 0600, no foreign files;
- `run_meta.json` binds canonical/file/source SHA and `plan_version`;
- `runs.jsonl` contains the 26 deterministic `context_overflow` rows.

`matrix.py` has no `--run-dir`; M4.19 therefore created the binding offline (no
cell/model execution) and proposes `--resume`. A temporary **copy** validated
with mocked model/preflight/run_one produced 94 mocked spawns, 120 journal rows
and summary 94/26, proving the binding without touching the prepared dir.
Details: `run_directory.md`.

## 4. Memory Guard

One read-only `memory_guard.preflight()` snapshot was taken:

- `ok=True`, no violations;
- available 7994.664 MiB (reserve 1536 MiB), swap free 905 MiB (start min 512),
  pressure 1, no llama processes, disk ~648 GiB free;
- thresholds unchanged; per-cell guard intact; `ALLOW_MODEL_RUNS=False`.

This snapshot is **not** a permanent pass. The preflight must be repeated
immediately before the real run; FAIL must stop the run and must never be
bypassed. Details: `memory_guard.md`, `preflight_snapshot.json`.

## 5. P3 risk acceptance

All 8 M4.18 P3 observations are listed with description, impact, exploitation
constraints, mitigation, residual risk and a user decision checkbox in
`risk_acceptance.md`:

1. advisory lock unlink;
2. rename of an open directory;
3. stale `.tmp`;
4. symlinked `run_dir` resolution;
5. historical guard not applied to `run_dir`;
6. best-effort directory `fsync`;
7. rare second hard link on temp unlink failure;
8. theoretical zero-byte `os.write`.

**Status: NOT YET ACCEPTED.** The user must explicitly accept or reject them.

## 6. Proposed command (not executed)

```
cd /Users/ksevskayanzela/work/AICourse/gemini-task29

PYTHONDONTWRITEBYTECODE=1 python3 -B matrix.py --run --approved \
  --plan-path results/m4.9_plan_20261210T170825Z/plan.json \
  --plan-sha256 a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651 \
  --resume results/m419_ready_20261210T190107Z
```

Exact text: `proposed_command.txt`. Additional confirmation: `--approved` is
mandatory (`matrix.py:1816-1817`), `--plan-sha256` must match the manifest,
`config.ALLOW_MODEL_RUNS` remains False, and the Memory Guard gates the start
and every cell.

## 7. Checks performed

| Check | Result |
|---|---|
| Git branch/status/diff | clean/expected; no source change |
| M4.18 post-state hashes | match |
| M4.9 plan JSON/schema/SHA/counts | PASS |
| Manifest path/SHA/counts | PASS |
| Duplicate/unsafe plan paths | none |
| Model files and hashes | 3/3 VERIFIED |
| Tokenizer path/hash/build | PASS |
| Run directory location/symlink/mode/owner/nlink/files | PASS |
| Run binding (plan/run_meta/journal) | PASS, mocked-resume validated |
| Memory Guard implementation/thresholds | unchanged; snapshot PASS |
| Proposed command | formed, not executed |
| Historical artifacts / M4.9 plan / audit artifacts | unchanged |
| Secrets / env / cloud clients | none (`tests.test_security`) |

## 8. What M4.19 did not do

No matrix, run/resume, smoke, model, tokenizer, GGUF load, E5, evaluator,
aggregate or Guard-limit change. No historical result or M4.9 plan/manifest
change. No commit/push. The prepared run directory contains only offline
binding data; no answers or experimental metrics.

## 9. What is still required from the user

1. Read and explicitly accept/reject O1–O8 in `risk_acceptance.md`.
2. Review and approve the exact command and plan SHA above.
3. Re-run Memory Guard immediately before execution and require `ok=True`
   (no bypass/relaxation).
4. Keep the run directory `0700` and avoid unrelated same-user writers.
5. Give a separate, explicit written approval for this specific run.
6. Any code/test/README/plan/Guard change invalidates this packet and requires
   a new independent audit.

## 10. Status

`READY_FOR_APPROVAL` — all preparation checks pass, the plan is unambiguous,
its SHA is fixed, the run directory is safe, the command is formed, and no real
model was run.

**M4.19 is not an authorization.** Waiting for separate explicit user approval
for the exact run above.
