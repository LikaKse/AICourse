# M4.19 prepared run directory

**Run directory:**

```
results/m419_ready_20261210T190107Z
```

Absolute:
`/Users/ksevskayanzela/work/AICourse/gemini-task29/results/m419_ready_20261210T190107Z`

## Safety checks

| Check | Result |
|---|---|
| Location | inside `gemini-task29/results/` (expected workspace) |
| Path symlink components | none; `safeio.assert_safe_dir()` passed; `gemini-task29`, `AICourse` and `results` are real directories |
| `run_dir.is_symlink()` | false |
| Parent `results/` symlink | false |
| Mode | `0700` (`drwx------`) |
| Owner / group | uid 501 / gid 20; effective uid 501 |
| Entries | exactly `plan.json`, `run_meta.json`, `runs.jsonl` |
| File symlinks | none |
| File hard links | all `st_nlink == 1` |
| File modes | `0600` each |
| Foreign/unexpected files | none |
| Historical directory reuse | none; directory did not exist before M4.19 and is a new name |

## Contents

| File | SHA-256 | Size | Purpose |
|---|---|---:|---|
| `plan.json` | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` | 73290 | exact copy of the approved M4.9 plan (same bytes) |
| `run_meta.json` | `4679e6fd38c7c29c42cba19c538084e77f4d59c93ce3a0253e5bc155bec6b68c` | 387 | plan binding for `--resume` |
| `runs.jsonl` | `f7ace2c91d7dc4c97c8f985785506a739e9a79408ce6630cd7f3dc84edac18a1` | 12386 | 26 deterministic `context_overflow` rows |

`run_meta.json`:

```json
{
  "schema_version": "day29-m3-run-meta",
  "created_at_utc": "2026-12-10T19:01:12Z",
  "plan_sha256": "b5ef957290beab3cc959dd05a2d36bd9eaa57126180c9df11af2b7e35ade544b",
  "plan_file_sha256": "a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651",
  "source_plan_sha256": "a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651",
  "plan_version": "day29-m4.9"
}
```

## Why this directory is initialized

`matrix.py` has no `--run-dir` option; a plain `--run` selects
`results/m3_matrix_<execution UTC>` at runtime, so a pre-prepared directory
cannot be targeted. The only supported way to bind a specific run directory is
`--run --approved --resume <dir>` after the offline binding exists.

M4.19 created the binding **offline**, without calling `matrix.run_matrix`,
without starting a cell, and without loading any model:

- copied the approved plan bytes;
- wrote `run_meta.json` with the canonical and file hashes;
- wrote the 26 deterministic `context_overflow` rows that a fresh run would
  create (status/reason/prompt hash only, no answers);
- left `preflight.json`, `summary.json`, `stopped.json`, `resume_meta.json` and
  `.m4.lock` to the real run.

No real run directory, historical result or audit artifact was modified.

## Validation without execution

A temporary **copy** of this directory was used with mocked
`models.verify_model`, mocked `memory_guard.preflight` and a mocked
`smoke.run_one` (no model):

- `matrix.run_matrix(..., resume=True)` returned **0**;
- 94 mocked cells spawned, 26 overflow cells skipped;
- journal: **120 rows** (26 overflow + 94 mocked completed);
- summary: `completed_valid=94`, `context_overflow=26`;
- `resume_meta.json` created; no real artifact written to the prepared dir.

This proves the binding and command path; it is not an experimental result.
Machine-readable summary: `run_binding_validation.json`.
