# Citation policy v2 — draft

**Draft only; not implemented.** The current evaluator uses one regex:
`\[S[1-5]\]` (case-insensitive) and checks only presence. This document
specifies a richer, versioned policy.

## 1. Citation formats

| Format | Example | Classification | Default strict | Tolerant mode |
|---|---|---|---|---|
| canonical S | `[S1]` | `canonical_s` | accepted | accepted |
| numeric | `[1]` | `numeric` | format error | accepted after normalization if labels valid |
| Cyrillic S | `[С1]` | `cyrillic_s` | format error | accepted after normalization if labels valid |
| mixed | `[S1] [2] [С3]` | `mixed` | accepted only if every part allowed; report components | accepted after normalization |
| source header | `[source: ...]` | `metadata_only` | **not a citation** | **not a citation** |
| none | — | `none` | citation missing | citation missing |

Notes:

- Case-insensitive matching for S/s.
- Cyrillic `С` (U+0421) and Latin `C` should both be considered candidate
  label markers only when followed by 1–5 and enclosed in brackets; normalize
  to `S<n>` for comparison.
- Bare `S1`, `(S1)`, or a source URL are not accepted under either mode.
- A numeric/Cyrillic label is **not** silently canonical; v2 reports
  `citation_format` and `citation_format_accepted` separately.

## 2. Label validity

```
evidence_labels = {S1..Sn} supplied with the answer
cited_labels    = normalized labels from the answer
invalid_labels  = cited_labels - evidence_labels
citation_labels_valid = invalid_labels == []
```

- `C06_q02` cites `[С5] [S1]` but the evidence has only `S1`.
  `citation_labels_valid=false` (`S5` invalid), even though `S1` is present.
- `C11_q01` cites `[1] [2] [3]`; normalized labels `S1,S2,S3` exist in the
  evidence (`S1–S3`), so labels are valid; only the format is non-canonical.
- Label validity does **not** prove claim support.

## 3. Claim support

Format and label checks are not semantic correctness. v2 reports:

```
citation_support = supported | unsupported | unverifiable
citation_support_method = rule | manual | none
```

- **Automatic:** only label validity and format can be checked with the
  current text-only evaluator.
- **Manual:** whether `[S1]` actually supports a sentence.
- **Future:** claim-citation matching could produce `supported/unsupported`;
  until validated, default `unverifiable`.

A `[S1]` attached to a wrong sentence must not be called “correct citation.”
This is exactly why the current presence-only rule is insufficient.

## 4. Citation-only / fragment

```
citation_only_or_fragment =
    citations_present and (not standalone_answer or required_facts_missing)
```

Presence of citations must not turn a list/fragment into an answer. C06_q02 and
other `citation_only` cells are fragments; C06_q09/C12_q03 have factual matches
but are verbatim, not standalone answers.

## 5. Minimum citation requirements

Proposed default for a factual answer:

- at least one accepted citation marker in a standalone answer;
- every cited label must exist in the evidence;
- a citation-only fragment is never usable;
- optional `citation_density` (citations per claim/sentence) is diagnostic,
  not a hard gate until claim segmentation is validated;
- `[source:]` metadata does not satisfy the requirement.

The specification deliberately avoids requiring a citation on every sentence
until a claim segmenter exists; over-counting citations would create a new
false metric.

## 6. Mode decision

Two modes are specified, not chosen:

### Strict (v1-compatible default)

- canonical `[S1]…[S5]` required;
- numeric/Cyrillic are `format_error`;
- `C11_q01` remains unusable (content otherwise mostly correct);
- no behavior change for existing prompt contract.

### Tolerant (explicit opt-in)

- numeric/Cyrillic are normalized if unambiguous and valid;
- `citation_format_warning=true`;
- labels must still be valid;
- `C11_q01` may become usable if the independent fact/placement review passes;
- a new `eval_version` and a new comparison report are required.

The product owner must choose the mode. Do not silently switch strict to
tolerant in place.

## 7. Examples

| Case | Answer citations | Evidence labels | v2 citation decision |
|---|---|---|---|
| `C06_q06` | `[S1]` | `S1` | canonical valid; **but** boilerplate echo → not usable |
| `C06_q02` | `[S1]`, `[С5]` | `S1` | mixed; `S5` invalid; fragment → not usable |
| `C11_q01` | `[1]`, `[2]`, `[3]` | `S1–S3` | numeric valid labels; strict = format error, tolerant = warning + candidate usable |
| `C06_q09` | none | `S1` | citation missing; verbatim copy → not usable |
| `C12_q03` | none | `S1` | citation missing; verbatim copy → not usable |
| `C08_q03` | none | `S1–S3` | no citation but also ungrounded abstention → not usable |

## 8. Fields to add (future implementation)

```
citation_format              canonical_s|numeric|cyrillic_s|mixed|metadata_only|none
citation_format_accepted     bool (mode-dependent)
citation_format_warning      bool
citation_labels_raw          list[str]
citation_labels_normalized   list[str]
citation_invalid_labels      list[str]
citation_labels_valid        bool
citation_support             supported|unsupported|unverifiable
citation_support_method      rule|manual|none
citation_only_or_fragment    bool
```

No field is added to the active evaluator in M4.22.
