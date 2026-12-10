# Migration and comparison plan for evaluator policy v2

**Draft only.** No implementation, no historical re-score, no rubric change in
M4.22.

## 1. Versioning

- Current active evaluator: `day29-m4.6-v1` (`evaluation.py`,
  `eval_rubric.json`).
- Proposed next: `day29-eval-policy-v2` (or a later patch number after review).
- Keep v1 reports and metrics immutable. v2 must write a new sidecar/report,
  never overwrite `runs.jsonl`, `metrics.json`, `summary.json` or historical
  audit files.
- The rubric facts may remain the same; v2 changes the **decision policy** and
  adds fields. If rubric facts ever change, that is a separate version.

## 2. Proposed fields (migration table)

| v1 field | v2 replacement/addition | Notes |
|---|---|---|
| `factual_correctness` (string match mixed with answer-level) | `factual_match` (string) + `factual_correctness` (standalone answer) | the key separation |
| `quality_usable` | `answer_usable` | same purpose, stricter structural checks |
| `quality_complete` | `quality_complete` | usable + additional facts |
| `evidence_copy_suspected` | `copy_status` (`none`/`near_verbatim`/`verbatim_copy`) | near band 0.45–0.50 |
| `citation_compliance` | `citation_format`, `citation_format_accepted`, `citation_labels_valid`, `citation_support` | format vs validity vs semantics |
| `citation_only_or_fragment` | keep + `standalone_answer` | fragments cannot be usable |
| `truncation` | `truncated` (hard) + `truncation_suspected` | trailing `**` is not sufficient alone |
| `abstained` | `abstention_grounded` / `ungrounded_abstention` | explicit distinction |
| — | `answer_class`, `standalone_answer`, `boilerplate_echo` | new structural classification |
| — | `prose_token_count`, `code_or_table_only` | minimum standalone answer |

## 3. Implementation phases (future)

### Phase 0 — freeze and annotate

- Freeze v1 hashes and the 94 per-cell artifacts.
- Independent annotators label at least all `quality_usable`/near-usable,
  copy-flagged and required golden cases. No model is run.

### Phase 1 — implement in a separate module

- New policy module (for example `evaluation_v2.py`) and a new policy config
  (for example `eval_policy_v2.json`).
- No edits to the active `evaluation.py` until the new version is accepted.
- Reuse the existing rubric facts; add only policy fields.

### Phase 2 — unit and golden tests

- Golden cases in `golden_cases.json`.
- Unit tests for citation formats, label validity, boilerplate, near/hard copy,
  abstention, truncation, partial/full classification.
- Tests must assert **both** the new decision and the preserved
  `factual_match` diagnostic.

### Phase 3 — dual evaluation (offline)

- Re-score the 94 historical answers with v1 and v2 **read-only**.
- Produce a comparison sidecar; do not overwrite v1 metrics.
- Report:
  - v1→v2 confusion matrix for `usable`;
  - factual match vs answer-level correctness deltas;
  - citation format/label differences;
  - copy near-band additions;
  - abstention classifications;
  - every changed cell with a reason.
- Manually adjudicate all `usable` changes, not just aggregate counts.

### Phase 4 — calibration

- Compare thresholds 0.45/0.475/0.50 on multiple runs and independent
  annotations, not one model or one cell.
- Keep 0.50 as hard-copy default and 0.45–0.50 as near-band unless evidence
  justifies a change.
- No model/prompt tuning to make a threshold pass.

### Phase 5 — rollout decision

- Product owner chooses strict vs tolerant citation mode.
- New `eval_version` is written into new metrics.
- Old reports remain labeled v1; README describes both.
- No historical `runs.jsonl`/`summary.json` rewrite.

## 4. Acceptance criteria for v2

The following must hold on the golden set and a broader manual sample:

1. `C06_q06` is **not usable** and classified as boilerplate/non-answer.
2. `C06_q02` is not usable; near-copy/header/invalid `[С5]` are reported.
3. `C06_q05` and `C10_q05` are not usable; near-copy is a warning, not the
   sole reason.
4. `C06_q09` and `C12_q03` have `factual_match=true` but
   `factual_correctness=false` and `answer_usable=false` (verbatim).
5. `C11_q01` reports numeric citation format + valid labels; strict mode
   rejects, tolerant mode is an explicit candidate pending placement review.
6. `C08_q03` is `ungrounded_abstention`, not a grounded refusal.
7. Valid standalone answers are not penalized by boilerplate/copy heuristics.
8. No regression on the 94 execution/artifact integrity fields.

## 5. Comparison/report artifacts

A future comparison report should include:

- v1 vs v2 per-cell sidecar with `changed: true/false` and reason;
- macro counts/rates with confidence intervals where sample sizes allow;
- a manual-review queue sorted by decision flips;
- a separate “policy sensitivity” table for citation mode and copy near-band;
- no rewritten historical summary.

## 6. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Boilerplate detector rejects legitimate quoting/headings | require a minimum independent sentence; unit tests; manual review |
| Citation tolerant mode masks wrong labels | label validity always required; `citation_support` separate |
| Near-copy band over-flags technical repetition | warning only; hard copy at 0.50; manual adjudication |
| Factual string matching still counts code | `factual_correctness` requires standalone; report `factual_match` separately |
| Tuning to one model/cell | calibrate on multiple runs/annotators; freeze thresholds before comparison |
| Historical re-score becomes a rewrite | v2 sidecar only; v1 files immutable |
| Abstention false positives from phrase matching | classify grounded vs ungrounded; manual review |
| Short valid answers fail prose minimum | calibrate minimum; allow code/table supplement when a prose answer exists |

## 7. Non-goals and constraints

- Do not change M4.20 results or M4.21 reports.
- Do not re-run models/matrix/smoke.
- Do not alter `eval_rubric.json` facts in this migration.
- Do not silently replace v1; v1 remains reproducible.
- Do not claim v2 is validated until the dual comparison and manual
  adjudication are complete.

## 8. Status

Migration plan only. **No v2 evaluator has been implemented; no historical
result has been re-scored.** The next action is product review of
`evaluator_policy_v2_draft.md` and the open decisions in its section 12.
