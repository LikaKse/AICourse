# M4.23 — Policy Freeze Attempt / Owner Decisions

**Status: NOT FROZEN — NOT READY FOR IMPLEMENTATION.**

Owner decisions were recorded and a final-target specification was drafted, but
M4.22 draft/golden cases contain contradictions that M4.23 must not resolve
autonomously. No evaluator, rubric, prompt, config, test, historical result or
M4.22 artifact was modified. No model/matrix/smoke/inference ran. No commit or
push.

Audit directory:
`gemini-task29/audit/m4.23_policy_freeze_20261210T194609Z/`

---

## 1. Owner decisions recorded

D1–D14 are in `owner_decisions.md`. They are authoritative as intent:

- canonical `[S1]`–`[S5]`; numeric/Cyrillic tolerant-only; `[source:]` not a
  citation;
- standalone mandatory; boilerplate/evidence-header/question echo not answers;
- copy ≥0.50 hard; 0.45–0.50 near warning/manual; threshold does not replace
  standalone detection;
- separate factual match/correctness;
- separate citation format/label validity/claim support;
- code/table allowed if standalone and complete;
- additional facts not mandatory for completeness unless required;
- abstention only with insufficient evidence or another explicit reason;
- historical v1 metrics immutable.

## 2. Consistency result

Consistent with M4.22 draft:

- citation formats and tolerant mode;
- `[source:]` metadata;
- standalone/boilerplate requirement;
- copy 0.50/0.45–0.50/standalone independence;
- factual split;
- citation dimensions;
- historical immutability.

**Contradictions / gaps (not resolved):**

### C1 — Additional facts vs completeness (D12)

M4.22 draft defines:

- `complete_answer` = standalone + required + **all additional** facts
  (`evaluator_policy_v2_draft.md:138`);
- `quality_complete = answer_usable and additional_facts_matched` (`:195`).

D12 says additional facts are not required for completeness unless explicitly
required. Affected golden cases:

- `C05_q01_mcp_servers` — missing additional `read_text_file`, golden
  `quality_complete=false`, tolerant candidate true;
- `C09_q01_mcp_servers` — same.

Under D12 these should not be incomplete solely for an additional fact.

### C2 — Code/table standalone rule (D11)

M4.22 draft requires prose (`prose_token_count >= 8`) and says code/table “may
supplement, not replace” (`:48`); `code_or_table_only` is non-standalone
(`:49`). D11 explicitly allows code/table answers if they independently and
completely answer.

Golden `C01_q08` and `C10_q08` are verbatim code blocks with
`standalone=false`; they remain hard-fail because of verbatim copy, not because
code is inherently non-standalone. Their `standalone` labels need re-review.

### C3 — Golden mode ambiguity

`C11_q01` golden has:

```
strict_usable: false
tolerant_candidate: true
quality_complete: true
```

`quality_complete` cannot be both strict-false and true without a mode
qualifier. `C05_q01`/`C09_q01` have tolerant_candidate=true but
`quality_complete=false` (C1). The golden schema needs
`strict_quality_complete` / `tolerant_quality_complete` or explicit per-mode
decisions.

### C4 — Abstention reasons (D13)

M4.22 draft models only evidence-insufficiency; D13 allows “another explicitly
specified reason.” No `abstention_reason` / allowed-reason field exists. This
is a gap, not a resolved rule.

## 3. Documents produced

- `owner_decisions.md` — 14 decisions + consistency table + C1–C4.
- `evaluator_policy_v2_final.md` — owner-mandated target spec; marked
  provisional/not frozen; D11/D12/D13 included but conflicts flagged.
- `citation_policy_final.md` — canonical/tolerant/source/label/support policy.
- `acceptance_criteria.md` — hard acceptance cases and blocked items.
- `implementation_plan.md` — future phases; blocked.
- `checksums.txt` — source and new-file hashes.

The required example decisions are preserved:

| Case | Intended decision |
|---|---|
| C06_q06 | boilerplate echo; not usable |
| C06_q02 | near-copy 0.4893 + invalid `[С5]`; not usable |
| C06_q05 | near-copy 0.4903 + wrong granularity; not usable |
| C10_q05 | near-copy 0.478 + wrong granularity; not usable |
| C06_q09 / C12_q03 | factual_match true, verbatim, factual_correctness false, not usable |
| C11_q01 | numeric format; strict not usable; tolerant candidate; manual placement |
| C08_q03 | ungrounded abstention; not usable |

## 4. Ready for implementation?

**No.** The target spec is drafted, but C1–C4 require owner resolution and
golden-case updates. Implementing now would silently choose:

- whether additional facts affect completeness;
- whether prose is required for code/table answers;
- how strict/tolerant completeness is reported;
- which abstention reasons are allowed.

Those are product decisions, not implementation details.

## 5. Required owner resolutions

1. C1: confirm `quality_complete=true` for otherwise-usable
   `C05_q01`/`C09_q01` under D12, or define a different rule.
2. C2: state the exact self-contained code/table test; re-annotate
   `C01_q08`/`C10_q08` standalone labels.
3. C3: split golden completeness into strict/tolerant fields.
4. C4: list allowed abstention reasons and add `abstention_reason`.

After that, update M4.22 golden cases (a future task) and re-run the consistency
check before implementation.

## 6. Preservation

`checksums_before.txt` / `checksums_after.txt` and `checksums.txt` record the
source/evaluator/rubric, M4.22 draft and M4.20 results. No active evaluator,
rubric, prompt, config, test, M4.20 or M4.22 file was changed.

## 7. Conclusion

Owner decisions are recorded; the final-target policy is drafted; **no code or
historical re-score was performed.** The spec is **not frozen** and **not ready
for implementation** until C1–C4 are resolved by the owner and the golden
cases are updated.
