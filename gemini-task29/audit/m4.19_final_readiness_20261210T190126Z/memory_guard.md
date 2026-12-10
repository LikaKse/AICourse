# M4.19 Memory Guard readiness

## Scope

M4.19 did **not** start a model, matrix, smoke or llama process. One read-only
`memory_guard.preflight()` call was made (safe: it reads `vm_stat`, `sysctl`,
`ps`, disk usage and process list). It is a snapshot only; the preflight must be
repeated immediately before the real experiment.

Snapshot: `preflight_snapshot.json`.

## Current snapshot (2026-12-10 ~19:01 UTC)

| Check | Result |
|---|---|
| `ok` | **True** |
| Violations | none |
| Observability | all critical metrics present |
| Pressure level | 1 (start requires 1) |
| Available memory | 7994.664 MiB (start reserve 1536 MiB) |
| Swap free | 905.0 MiB (start minimum 512 MiB) |
| Swap used | 119.0 MiB (baseline) |
| llama processes | none |
| Disk free | ~648.2 GiB (required 3.585 GB) |

This is only a point-in-time result. **Do not treat it as a permanent pass.**

## Implementation review

`memory_guard.py` and `config.py` were read, not modified:

- `preflight()` is read-only and fail-closed: missing/corrupt critical metrics,
  `vm_stat`/`sysctl`/`ps` errors, active llama processes, low available memory,
  low swap, pressure or disk shortfall produce `ok=False` and violations.
- `run_matrix()` performs a full preflight before the run, again before every
  cell (`matrix.py` per-cell guard), and `smoke.run_one()` performs its own
  pre/post sampling and process scan.
- Thresholds (unchanged):
  - start reserve: **1536 MiB**
  - runtime floor: **512 MiB**
  - max swap growth: **512 MiB**
  - min swap free at start: **512 MiB**
  - min swap free runtime: **128 MiB**
  - start pressure level: **1**
  - critical pressure level: **2**
  - disk reserve: **2 GiB** + model sizes
- `config.ALLOW_MODEL_RUNS = False` remains; matrix execution is gated by the
  explicit `--approved` flag.
- No Guard limit, threshold, sampling interval or termination policy was
  changed in M4.17/M4.18/M4.19.

## Mandatory pre-run gate

Immediately before executing the proposed command, the operator must:

1. ensure no `llama-*` process is running;
2. run the same preflight (the matrix will do it automatically) and require
   `ok=True`;
3. if `ok=False`, **do not start** and do not bypass/relax the Guard;
4. note that swap/memory state at 19:01 is not a guarantee for a later run.

## Result

Guard implementation and thresholds are intact; current snapshot passes.
**PASS for preparation**, with mandatory re-check at execution time.
