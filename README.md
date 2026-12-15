# issuer-benchmark

Benchmarking US bank card issuers against structurally similar peers, from public regulatory
data: FFIEC Call Reports and UBPR, FR Y-9C, and the CFPB Terms of Credit Card Plans survey.

## What public data can and cannot support

The 2025-12-31 quarter: 4,394 banks, 20 bank-level metrics.

* Against the primary peer groups (medoid clusters), **1.0% of institution–metric pairs are
  underpowered**: fewer than 20 contributing peers, so no interval is produced. But that 1%
  is concentrated where this project is aimed:
  * **every metric for all 14 card specialists** (Capital One, Synchrony, American Express,
    Barclays, ...): their cluster holds only 14 banks;
  * **all 25 of 25 `interchange_yield` pairs**: too few disclosers in any one peer group.
* **Nearest-neighbour peer sets make the card specialists testable, not comparable.** The
  20 nearest banks to Synchrony lie 1.7 to 17.6 apart in the standardized feature space; the
  typical bank's 20th neighbour lies 0.30 away. Seven of the 20 come from outside the card
  cluster: First National Bank of Omaha, Lead Bank, Citibank, a bankers' bank, and others.
* **Statistical significance against a large peer group is cheap.** JPMorgan Chase differs
  "significantly" from its 137-bank peer median on 17 of 19 tested metrics. Requiring the
  gap to be at least half the peers' interquartile range as well cuts that to 12, and 5 of
  the 17 are real but economically trivial.

These are findings about what the public data supports, reported rather than engineered
around. Details and every number: [docs/methodology.md](docs/methodology.md), sections 10–11.

## What is here

| Package | What it does |
|---|---|
| `issuer_benchmark.sources` | Loaders for Call Report, UBPR, FR Y-9C, NIC relationships and TCCP, through a vintage-keyed cache |
| `issuer_benchmark.metrics` | 22 metrics with declared, verified source fields, explicit disclosure rules and null reasons |
| `issuer_benchmark.peers` | Structural features, deterministic k-medoids peer groups validated against UBPR's, and nearest-neighbour peer sets |
| `issuer_benchmark.analysis` | Quartile position, institution-axis bootstrap, and the materiality gate: significant AND large, with Benjamini–Hochberg |

Every decision and limitation is recorded in [docs/methodology.md](docs/methodology.md); the
metric dictionary is in [docs/metrics.md](docs/metrics.md).

## Install

Requires Python 3.11 or 3.12.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Data

Raw agency files are cached under `data/raw/` (git-ignored); nothing is committed. CDR files
(Call Report, UBPR) are fetched by `issuer-benchmark load`. NIC (FR Y-9C, relationships) and
the CFPB TCCP file refuse scripted clients, so they are downloaded in a browser and brought
in with `issuer-benchmark import-manual`, which records origin and download time. Tests use
small committed real samples and a synthetic panel, and run with networking disabled.
