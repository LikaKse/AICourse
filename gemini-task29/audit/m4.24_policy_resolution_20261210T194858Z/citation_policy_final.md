# Citation Policy v2 — final

**Status: consistent specification; not implemented.** No evaluator/rubric code
changed.

## 1. Formats

| Format | Example | Strict | Tolerant |
|---|---|---|---|
| canonical | `[S1]` | accepted | accepted |
| numeric | `[1]` | format failure | accepted after normalization if labels valid |
| Cyrillic | `[С1]` | format failure | accepted after normalization if labels valid |
| mixed | `[S1] [2]` | only if every component allowed | accepted after normalization |
| metadata | `[source: ...]` | **not a citation** | **not a citation** |
| none | — | missing | missing |

Normalization: numeric/Cyrillic labels map to `S<n>` only when the bracket form
is unambiguous and the evidence has the corresponding label. Format warnings
are always retained.

## 2. Label validity

```
evidence_labels = {S1..Sn}
cited_labels = normalized labels
invalid_labels = cited_labels - evidence_labels
citation_labels_valid = invalid_labels == []
```

Examples:

- `C06_q02`: evidence `S1`; answer `[S1]` + `[С5]`; `S5` invalid.
- `C11_q01`: evidence `S1–S3`; answer `[1]/[2]/[3]`; normalized labels valid;
  strict format failure, tolerant accepted with warning.
- `C06_q09`/`C12_q03`: no citation marker.

## 3. Claim support

```
citation_support = supported | unsupported | unverifiable
citation_support_method = rule | manual | none
```

Format and label validity do not prove semantic support. Presence-only
`[S1]` is not support. Current default is `unverifiable` unless a future
validated claim matcher exists; manual review may set supported/unsupported.
A citation-only fragment is never usable.

## 4. Mode semantics

### Strict (v1-compatible default)

- canonical only;
- numeric/Cyrillic are `citation_format_accepted=false`;
- `C11_q01` strict usable/complete false.

### Tolerant (versioned opt-in)

- numeric/Cyrillic normalized and accepted if valid;
- `citation_format_warning=true`;
- `C11_q01` tolerant usable/complete is **pending** until its
  `read_text_file` placement is manually adjudicated;
- `C05_q01`/`C09_q01` tolerant usable/complete true (numeric labels valid;
  `read_text_file` is additional, not required).

Mode is recorded in `eval_version`; no silent switch.

## 5. Fields

```
citation_format
citation_format_accepted
citation_format_warning
citation_labels_raw
citation_labels_normalized
citation_invalid_labels
citation_labels_valid
citation_support
citation_support_method
citation_only_or_fragment
```

## 6. Required examples

| Case | Format | Labels valid | Support | Strict | Tolerant |
|---|---|---|---|---|---|
| C06_q06 | canonical | true | unverifiable | not usable (boilerplate) | not usable |
| C06_q02 | mixed | false (`S5`) | unverifiable | not usable | not usable |
| C11_q01 | numeric | true | unverifiable | not usable | pending manual placement |
| C06_q09 | none | false | none | not usable | not usable |
| C12_q03 | none | false | none | not usable | not usable |
| C08_q03 | none | false | none | not usable | not usable |

`[source:]` never satisfies any mode. No citation decision overrides
standalone/copy/factual rules.
