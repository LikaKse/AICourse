# M4.21 disputed-example manual classification

Read-only manual review of 16 representative/disputed cells from the M4.20
run. Machine data: `manual_classification.json`; raw excerpts are in the M4.21
`manual_review_samples.md` and the run directory.

**Caveat:** "human" labels are this review's judgment, not an official second
annotator. They are used to test evaluator alignment, not to redefine the
rubric. No answer was re-scored or modified.

| Cell | Human verdict | Evaluator factual / usable | Alignment |
|---|---|---|---|
| `C06_q06_profile_b` | non-answer echo | ✓ / **✓** | **false positive (probable)** |
| `C11_q01_mcp_servers` | mostly correct, citation format + placement error | ✓ / ✗ | policy gap |
| `C05_q01_mcp_servers` | mostly correct, incomplete, numeric labels | ✓ / ✗ | policy gap |
| `C09_q01_mcp_servers` | mostly correct, incomplete, numeric labels | ✓ / ✗ | policy gap |
| `C05_q02_tool_routing` | truncated evidence echo, missing `no_parse` | ✗ / ✗ | agree |
| `C07_q04_fetched_at` | partial/incorrect (`observed_at` missing) | ✗ / ✗ | agree |
| `C05_q05_memory_layers` | wrong level: paths vs contents | ✗ / ✗ | agree |
| `C06_q09_demo_observations` | correct but verbatim evidence | ✓ / ✗ | agree |
| `C03_q08_content_text` | degenerate repetition, no answer | ✗ / ✗ | agree |
| `C01_q07_intent` | correct code echo, no citation | ✓ / ✗ | agree |
| `C06_q02_tool_routing` | wrong format/echo, empty answer | ✗ / ✗ | agree; copy threshold caveat |
| `C12_q03_task_errors` | correct but verbatim evidence | ✓ / ✗ | agree |
| `C08_q03_task_errors` | incorrect abstention | ✗ / ✗ | agree |
| `C07_q01_mcp_servers` | truncated evidence echo | ✗ / ✗ | agree |
| `C01_q08_content_text` | correct code copy, truncated | ✓ / ✗ | agree |
| `C10_q08_content_text` | correct code copy | ✓ / ✗ | agree |

## Alignment summary

- **11/16** samples: evaluator usability/factual labels agree with the manual
  verdict on usability.
- **1/16** probable **usability false positive**: `C06_q06`.
- **3/16** **citation-policy gaps**: content is mostly correct, but numeric
  `[1]` labels are rejected by the strict `[S1]` rule. This is a rubric/product
  decision, not a proven evaluator defect.
- **1/16** **copy-threshold caveat**: `C06_q02` is an evidence echo with
  coverage 0.4893, just below the 0.50 copy threshold; the answer is still
  correctly unusable because required facts are missing, but the copy flag is
  a likely false negative.
- **Factual-flag caveat:** several verbatim code/evidence copies are
  `factual=true` because required strings are present (`C06_q09`,
  `C12_q03`, `C01_q08`, `C10_q08`, `C01_q07`). This is not a usability error
  (all are `usable=false`), but it shows why factual correctness must not be
  read as answer quality.

## Detailed notes

### 1. `C06_q06` — probable usability false positive

The answer is the evidence header, the `## Профиль B` section, the preference
line and the question; there is no independent answer sentence. The evaluator
marks it usable/complete because:
- all required/additional fact patterns match;
- `[S1]` is present;
- copy coverage is 0.3544 (<0.50), so copy is not flagged;
- no truncation/citation-only flag.

A human reviewer would reject it as a non-answer. **Do not** treat this as a
confirmed evaluator bug yet; it is a concrete case for rubric review
(boilerplate/prompt-echo detection, minimum answer requirement).

### 2. `C11_q01` — content vs strict citation format

A three-server synthesis with `[1]`, `[2]`, `[3]`; the rubric requires
`[S1]…[S5]`. The content is mostly correct but places `read_text_file` under
`catalog` (and also under `filesystem`), which the required-fact patterns do
not catch. Human: mostly correct with a placement error; evaluator: factual
true, unusable (citation format). This is a **policy gap**, not a factual
agreement.

### 3. `C05_q01` / `C09_q01`

Same pattern as C11 with `[1]` labels; `read_text_file` is absent (additional
fact missing). Human: mostly correct but incomplete. Evaluator: factual true,
unusable due citation/additional facts. Strict rubric behavior is reproducible;
whether to accept numeric citations is a policy decision.

### 4. `C05_q02` — truncation + evidence echo

Coverage 0.9015, 192 tokens, `no_parse` missing. The answer is an evidence
table/code copy that stops before the explanatory sentence. Human and evaluator
both reject; this is model/prompt + cap, not evaluator.

### 5. `C07_q04` — partial field

Answer mentions `fetched_at` but not `observed_at`/reason; evidence contains
both. Human partial/incorrect; evaluator factual false. Agreement.

### 6. `C05_q05` — wrong granularity

Answer lists `state/*.json` storage paths; evidence asks what each layer stores
(dialogue, goal/status, facts, separate profile). Human incorrect; evaluator
factual false. Agreement.

### 7. `C06_q09` / `C12_q03` — verbatim evidence, factual true

Coverage 1.0; required strings present; no synthesis/no citation. Human: not a
proper answer. Evaluator: factual true, usable false. Agreement on usability;
factual flag is a string-coverage result, not a quality endorsement.

### 8. `C03_q08` — degenerate repetition

SmolLM2 repeats the question to 192 tokens and gives no explanation. Human and
evaluator both reject. Truncation is a real cap hit, not evaluator.

### 9. `C01_q07` — correct code echo

The Intent fields are correct, but the answer repeats code/question and has no
`[S1]`. Human: not usable; evaluator: factual true, usable false. Agreement.

### 10. `C06_q02` — evidence echo below copy threshold

Coverage 0.4893 (<0.50), so `evidence_copy_suspected=false`, although the
answer copies the evidence format/table and produces wrong
`catalog__search__search` examples; required facts are missing. Human and
evaluator agree it is unusable, but the copy flag is a **near-threshold false
negative** worth reviewing.

### 11. `C08_q03` — wrong abstention

Evidence contains required facts, but the model says "По имеющемуся контексту
ответить нельзя." Human: incorrect abstention; evaluator false/unusable.
Agreement.

### 12. `C07_q01` / `C01_q08` / `C10_q08` — truncated/code copies

`C07_q01` ends mid-output at 192 tokens; `C01_q08`/`C10_q08` are verbatim code
blocks. Human: not proper answers; evaluator: unusable (factual true for code
copies). Agreement on usability; factual flag reflects string presence.

## What this changes in M4.21

- The evaluator is **reproducible**: recomputing all 94 qualities from raw
  answers and evidence gives 0 field mismatches.
- The main disputed metric is `quality_usable`: one concrete evidence/question
  echo passes; copy threshold near 0.49–0.50 has false negatives.
- Citation failures are mostly absent markers; 8 are format variants. Whether
  `[1]`/`[С1]` should count is a rubric decision, not proven evaluator error.
- The manual sample does not overturn the M4.21 conclusion: low quality is
  primarily model behavior (omission/echo/verbosity) plus strict prompt/rubric,
  not a hidden evaluator-wide failure.
