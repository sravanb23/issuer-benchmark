# Example narrative and its validation

These files come from the run of record and its source vintages. You don't need an API key or
a cache to read them, and nothing here needs to be run. They are the output of:

```
issuer-benchmark run --institution 1216022 --offline --narrative
```

The run was on 2026-12-22. Synchrony Bank (RSSD 1216022) is compared with its 20
nearest-neighbour peers, and the analysis quarter is 2025-12-31. The draft model was
`claude-opus-5-5`, with no fallback model. The prompt's SHA-256 is recorded in the
validation report.

## Source vintages

The draft and both validations rest on these cached files. They are the same files behind the
run of record in [methodology §1](../methodology.md#1-data-sources-and-their-access-constraints):

| Source | Period | Retrieved (UTC) | SHA-256 (first 12) |
|---|---|---|---|
| Call Report | 2025-12-31 | 2026-12-21 22:32 | `79df10ea691a` |
| UBPR | 2025 year file | 2026-12-21 22:31 | `1bce775aaebe` |

This run's `findings.json` matched the run of record field for field.

## The files

| File | What it is |
|---|---|
| [`narrative_1216022_knn.md`](narrative_1216022_knn.md) | The draft exactly as the model wrote it, markers included. |
| [`narrative_1216022_knn.validation.txt`](narrative_1216022_knn.validation.txt) | The validator's report inside the run: **PASS**. All 37 figures were recomputed and fell within tolerance, 20 claims were checked, and one escape is listed. |
| [`standalone_validation.txt`](standalone_validation.txt) | `issuer-benchmark validate-narrative` on the same draft. It rebuilds the pipeline from the cache, separately from the run. The result is the same: **PASS**, 37 of 37 figures, 20 claims. |
| [`corrupted_copy.md`](corrupted_copy.md) | The draft with one digit changed: net interest margin `11.96%` became `12.96%`. That is the only byte that differs. |
| [`corrupted_copy.validation.txt`](corrupted_copy.validation.txt) | The validator on that copy: **FAIL**, `FIGURE_MISMATCH`. It cited 12.96 and recomputed 11.96, and the run exits with status 1. |

## Reading the markers

Each number in the draft is wrapped in a marker that names where it comes from, for example:

```
[11.96%]{fig metric=net_interest_margin rssd=1216022 period=2025-12-31 stat=value peers=none unit=pct}
```

The validator recomputes that figure from the pipeline and compares it with the text.

Each comparative statement is wrapped in a `{claim ...}` marker. The validator checks a claim
against the significance gate. For example, it rejects "materially above" unless the gate placed
that metric in SIGNIFICANT_AND_LARGE.

Anything that is neither a figure nor a claim, such as the date, must be declared as an escape.
Every escape is listed in the report. A number without a marker fails the draft.

The full rules are in [methodology §8](../methodology.md#8-the-narrative-and-its-validator).

These are generated artifacts, and a later run with different vintages or a different model
response will produce a different draft. They are kept as a worked example of the check, not as
a current assessment of the bank.
