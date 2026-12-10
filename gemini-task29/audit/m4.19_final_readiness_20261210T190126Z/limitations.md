# M4.19 limitations and conditions

1. **No authorization.** M4.19 is preparation only. Even with `READY_FOR_APPROVAL`,
   the matrix must not start without a separate explicit user approval for the
   exact command and plan SHA in `proposed_command.txt`.
2. **P3 risks are not accepted.** `risk_acceptance.md` is a form only; the user
   has not yet accepted O1–O8. Those risks require same-user access or a crash
   window and are documented there.
3. **Prepared run directory is offline-initialized.** Because `matrix.py` has no
   `--run-dir` option, M4.19 prepared the directory binding manually (plan bytes,
   `run_meta.json`, 26 deterministic overflow rows) and proposes `--resume`.
   No cell, model, tokenizer or GGUF was executed. The temporary mocked copy
   validation is not an experimental result.
4. **Memory preflight is a snapshot.** The 19:01 UTC pass is informational.
   Memory/swap/pressure/disk state must be re-checked immediately before the
   run; a FAIL must stop the run and must not be bypassed or relaxed.
5. **Same-user trust boundary.** The advisory lock, rename-after-open, and
   symlinked run-dir observations assume a trusted same-user environment. Do not
   run the matrix alongside unrelated writers to the run directory.
6. **No automatic retry/cleanup.** A hard kill can leave a stale `.tmp`; the
   target is old/new complete. The prepared directory must be inspected before
   resuming after a crash.
7. **Frozen audit artifacts.** M4.14/M4.15/M4.16 originals remain unchanged and
   contain obsolete/flaky tests or vulnerability characterisation tests.
   Corrected copies and M4.18 probes are authoritative.
8. **Any code/test/README/plan/Guard change invalidates this packet.** A new
   independent audit is required after any such change.
9. **No commit/push.** The repository state is unchanged; `gemini-task29/` is
   untracked and the new prepared run directory is a local results artifact.
