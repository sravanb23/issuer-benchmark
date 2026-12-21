# issuer-benchmark

Benchmarking US bank card issuers against structurally similar peers, from public regulatory
data: FFIEC Call Reports and UBPR, FR Y-9C, and the CFPB Terms of Credit Card Plans survey.

## What public data can and cannot support

The 2025-12-31 quarter: 4,394 banks, 20 bank-level metrics.

* Against the primary peer groups (medoid clusters), **1.3% of gated institution–metric
  pairs are underpowered**: fewer than 20 contributing peers, so no interval is produced. But
  that 1.3% is concentrated where this project is aimed:
  * **every gated metric for all 14 card specialists** (Capital One, Synchrony, American
    Express, Barclays, ...): their cluster holds only 14 banks;
  * **all 25 of 25 `interchange_yield` pairs**: too few disclosers in any one peer group.
* **Nearest-neighbour peer sets make the card specialists testable, not comparable.** The
  20 nearest banks to Synchrony lie 1.7 to 17.6 apart in the standardized feature space; the
  typical bank's 20th neighbour lies 0.30 away. Seven of the 20 come from outside the card
  cluster: First National Bank of Omaha, Lead Bank, Citibank, a bankers' bank, and others.
* **Statistical significance against a large peer group is cheap.** JPMorgan Chase differs
  "significantly" from its 137-bank peer median on 12 of its 14 tested performance metrics.
  Requiring the gap to be at least half the peers' interquartile range as well cuts that to
  7; the other 5 are real but economically trivial.
* **Descriptors are reported, not gated.** Metrics with no meaningful direction (total
  assets, card loans, card share, deposits / assets, allowance coverage) show value, peer
  median and percentile position, and read `DESCRIPTOR` in every gate column. Being 65 IQRs
  larger than one's peers is a description, not a finding.
* **Every figure in a narrative is recomputed before it is believed.** Narrative text cites
  each number and each comparison with peers in a machine-readable marker.
  `issuer-benchmark validate-narrative` recomputes every figure from the pipeline. It
  fails on any mismatch beyond a per-unit tolerance, on any uncited numeral, and on any
  claim the gate does not support, such as calling an underpowered comparison "below
  peers".

These are findings about what the public data supports, reported rather than engineered
around. Details and every number: [docs/methodology.md](docs/methodology.md), sections 10–14.

## What is here

| Package | What it does |
|---|---|
| `issuer_benchmark.sources` | Loaders for Call Report, UBPR, FR Y-9C, NIC relationships and TCCP, through a vintage-keyed cache |
| `issuer_benchmark.metrics` | 22 metrics with declared, verified source fields, explicit disclosure rules and null reasons |
| `issuer_benchmark.peers` | Structural features, deterministic k-medoids peer groups validated against UBPR's, and nearest-neighbour peer sets |
| `issuer_benchmark.analysis` | Quartile position, institution-axis bootstrap, and the materiality gate: significant AND large, with Benjamini–Hochberg; DuPont and Oaxaca–Blinder decompositions |
| `issuer_benchmark.narrative` | Citation markers, the narrative validator, and draft generation behind a swappable model interface |
| `issuer_benchmark.exhibits` | The exhibit set (one renderer), the Streamlit workbench and the PowerPoint deck, over a computed bundle |

Every decision and limitation is recorded in [docs/methodology.md](docs/methodology.md); the
metric dictionary is in [docs/metrics.md](docs/metrics.md).

## Install

Requires Python 3.11 or 3.12.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pip install -e ".[narrative]"    # only to generate drafts (Anthropic SDK); never needed to validate
pip install -e ".[exhibits]"     # the exhibits, the dashboard and the deck
```

## One command: deck and dashboard

```bash
issuer-benchmark run --institution <RSSD>
```

This loads the twelve quarters 2023-03-31 to 2025-12-31 (Call Report and UBPR from FFIEC CDR,
cached), computes the exhibit bundle, writes `data/processed/m9/deck_<RSSD>.pptx`, and starts
the dashboard on http://127.0.0.1:8501. It needs the manual FR Y-9C and NIC relationship
files for 2025-12-31 (see Data). Without them it stops before loading anything, lists what
it cannot do, and writes nothing. `--offline` uses the cache only; `--check-dashboard`
confirms the dashboard answers, then stops it.

## Data

Raw agency files are cached under `data/raw/` (git-ignored); nothing is committed. CDR files
(Call Report, UBPR) are fetched by `issuer-benchmark load`. NIC (FR Y-9C, relationships) and
the CFPB TCCP file refuse scripted clients, so they are downloaded in a browser and brought
in with `issuer-benchmark import-manual`, which records origin and download time. Tests use
small committed real samples and a synthetic panel, and run with networking disabled.
