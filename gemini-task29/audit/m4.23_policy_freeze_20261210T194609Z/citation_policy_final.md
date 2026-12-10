# Citation policy v2 — final target

**Status: owner decisions recorded; tied to the not-frozen parent policy.**
No evaluator/rubric code was changed.

Owner decisions:
- D1 canonical `[S1]`–`[S5]`;
- D2 numeric `[1]` and Cyrillic `[С1]` are a separate tolerant mode, not
  canonical;
- D3 `[source:]` is not a citation;
- D10 citation format, label validity and claim support are separate
  measurements.

## 1. Accepted formats

| Format | Example | Classification | Strict | Tolerant |
|---|---|---|---|---|
| canonical | `[S1]` | `canonical_s` | accepted | accepted |
| numeric | `[1]` | `numeric` | format error | accepted after normalization if labels valid |
| Cyrillic | `[С1]` | `cyrillic_s` | format error | accepted after normalization if labels valid |
| mixed | `[S1] [2]` | `mixed` | accepted only if every component is allowed; report all | accepted after normalization |
| metadata | `[source: ...]` | `metadata_only` | **not a citation** | **not a citation** |
| none | — | `none` | missing | missing |

Rules:

- Matching is case-insensitive for S/s.
- Numeric/Cyrillic labels are normalized to `S<n>` only when 1–5 and brackets
  are unambiguous.
- A format variant is reported even if accepted in tolerant mode; it is not
  relabeled canonical.
- Bare `S1`, `(S1)`, URLs and `[source:]` never satisfy citation requirements.

## 2. Label validity

```
evidence_labels = {S1, ..., Sn} from the supplied evidence
cited_labels = normalized labels in the answer
invalid_labels = cited_labels - evidence_labels
citation_labels_valid = invalid_labels == []
```

Examples:

- `C06_q02`: evidence has only `S1`; answer cites `[S1]` and `[С5]`.
  `S5` is invalid → `citation_labels_valid=false`, even though `S1` exists.
- `C11_q01`: answer uses `[1]`, `[2]`, `[3]`; evidence has `S1–S3`.
  Strict: format error; tolerant: labels valid.
- `C06_q09`, `C12_q03`: no citation → `citation_format=none`,
  `citation_labels_valid=false`.

## 3. Claim support

`citation_support` is independent of format/labels:

- `supported`: a validated claim-citation matcher has established support;
- `unsupported`: the cited label contradicts/lacks the claim;
- `unverifiable`: no automatic semantic matcher (current default).

`citation_support_method` records `rule`, `manual` or `none`.

Presence of `[S1]` is not proof of support. A wrong `[S1]` is
`citation_labels_valid=true` but `citation_support` may be
`unverified/unsupported` by manual or future rule check.

## 4. Strict vs tolerant mode

### Strict (default)

- only canonical `[S1]`–`[S5]` satisfies citation policy;
- numeric/Cyrillic → `citation_format_accepted=false`;
- `C11_q01` remains not usable in strict mode (unless content issues are also
  resolved and the mode is changed).

### Tolerant (explicit, versioned opt-in)

- numeric/Cyrillic accepted only after normalization and label validation;
- `citation_format_warning=true`;
- `C11_q01` is a candidate for usable if the independent placement/content
  review passes;
- `C05_q01`/`C09_q01` remain incomplete on `read_text_file` only if that fact
  is designated required; under owner D12 it is additional, so it does not
  block completeness by itself (contested C1).

The mode must be recorded in the evaluator version; switching modes requires a
new comparison report, not an in-place change.

## 5. Citation-only/fragment

```
citation_only_or_fragment =
    citations_present and (not standalone_answer or required_facts_missing)
```

- C06_q02 is a citation-only fragment: it has `[S1]` but no answer/facts.
- C06_q09/C12_q03 have no citation and are verbatim evidence.
- A citation does not convert a fragment into a standalone answer.

## 6. Minimum requirements

For a factual standalone answer:

- at least one accepted citation marker;
- all cited labels valid;
- not citation-only/fragment;
- `[source:]` excluded;
- `citation_support` reported; if `unverifiable`, that is not proof of support.

Claim-level density is diagnostic until a claim segmenter is validated; it is
not a hard gate in the final target.

## 7. Required example decisions

| Case | Format | Labels | Support | Decision |
|---|---|---|---|---|
| `C06_q06` | canonical | valid | unverifiable | citation alone does not make it an answer; boilerplate echo → not usable |
| `C06_q02` | mixed | invalid `S5` | unverifiable | not usable |
| `C11_q01` | numeric | valid S1–S3 | unverifiable | strict not usable; tolerant candidate + manual placement check |
| `C06_q09` | none | — | none | not usable |
| `C12_q03` | none | — | none | not usable |
| `C08_q03` | none | — | none | ungrounded abstention, not usable |

No citation decision can override the unresolved C1–C4 issues in
`owner_decisions.md`.
