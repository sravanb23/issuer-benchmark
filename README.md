# issuer-benchmark

It compares a US bank with banks that are structurally like it, using only public regulatory
data (FFIEC Call Report and UBPR, FR Y-9C, CFPB TCCP), and reports each metric's gap as real
and large, real but small, not significant, or untestable. Every number it shows, including
every number in its model-drafted narrative, is recomputed from the pipeline before it is shown.

## Finding: fixed-threshold peer groups misclassify card specialists, and the largest issuers have no comparable peers in public data

At 2025-12-31, 4,303 banks were clustered on structure alone (log assets, deposits/assets, card
share of loans, loans/assets) with k-medoids at UBPR's own granularity, k = 21:

* **One 14-bank cluster holds all 10 of UBPR's credit card specialty banks.** It is the same 14
  banks at every k from 8 to 23. At k = 7 it depends on the data vintage: it held on FFIEC's
  2026-12-14 file, but not on the 2026-12-21 file, in which two small banks had amended their
  total assets.
* **It also holds four banks UBPR classifies elsewhere**:
  * **TD Bank USA** holds 97.7% of its loans in cards, but UBPR places it in C2, the $10–100
    billion commercial banks. Its loans are 28% of assets, and UBPR's test requires loans plus
    securitized cards to exceed 50% of assets.
  * **USAA FSB** (40.6% cards, UBPR group S101), **Varo** (40.2%, C6) and **1st Financial Bank
    USA** (37.4%, C4) fall under UBPR's 50% card-share bar.
* **Overall agreement with UBPR is low** at matched granularity: ARI 0.129. Mean silhouette is
  0.19–0.27 at every k from 2 to 30. US banks form a continuum, and the card specialists are the
  one clear exception.
* **No member of that cluster can be tested against it.** Each member has 13 peers against a
  minimum of 20, so all 15 gated metrics are underpowered for all 14 banks.
* **Nearest-neighbour peers make the specialists testable, not comparable.** In the standardized
  feature space, a typical bank's 20th-nearest neighbour is 0.31 away. Synchrony's *nearest* is
  1.71 away, 5.6 times as far, and its 20th is 17.56 away, 57 times as far.

**What was not found.** The original hypothesis was that mid-size card issuers' efficiency
disadvantage against large issuers is mix rather than cost discipline. **It was not testable.**
Of 29 card issuers, 5 are mid-size ($10–100 billion) and 10 are large ($100 billion and over),
against a minimum of 20 per group, so no decomposition is produced.

The same decomposition over all banks on those size boundaries is well powered: 124 mid-size
banks against 31 large. Mid-size banks' mean efficiency ratio is 55.77% against 53.05%, a gap of
+2.72 pp. **The gap's 95% bootstrap interval, −2.77 to +8.49 pp, includes zero**, so none of it is
attributed to mix or to cost.

![Peer grouping, 2025-12-31](docs/img/peer_grouping_2025-12-31.png)

Every figure above is in `findings.json`, which `issuer-benchmark run` writes on each run. Two
come from scripts instead: the range of k (`scripts/card_cluster_stability.py`) and the
silhouette range (`scripts/peer_diagnostics.py`).

### Descriptive exhibit: what the card cluster charges

> **Descriptive only. Not gated.** 12 of the 14 specialists are surveyed, which is below the
> minimum of 20 for any peer test. These values support no comparison and appear in no
> scorecard.

Regulatory financials report balances and income, never the price of a card, so pricing
posture is the one thing they cannot show. CFPB's TCCP survey, joined through the reviewed RSSD
crosswalk, fills that gap for these banks:

| Card-cluster bank | Median purchase APR | Share of products with an annual fee |
|---|---|---|
| Comenity Bank | 35.99% | 10.0% |
| Comenity Capital Bank | 31.24% | 4.2% |
| Credit One Bank | 29.99% | 63.6% |
| Synchrony Bank | 29.78% | 12.5% |
| Merrick Bank | 29.49% | 50.0% |
| TD Bank USA | 28.70% | 0.0% |
| Capital One | 27.24% | 9.4% |
| American Express National Bank | 27.12% | 80.0% |
| Barclays Bank Delaware | 25.24% | 40.0% |
| USAA FSB | 24.65% | 12.5% |
| TCM Bank | 21.74% | 0.0% |
| Stride Bank | 20.49% | 0.0% |
| Varo Bank | not surveyed | not surveyed |
| 1st Financial Bank USA | not surveyed | not surveyed |

Source: TCCP 2025-12-31, values as filed, from `findings.json` (`pricing.metrics.*.card_cluster`).
Varo and 1st Financial do not appear in that release.

## Why the method holds up

Each point below can be checked in a minute.

1. **Peer groups use structure, never outcomes.** The four features are `FEATURES` in
   [peers/features.py](src/issuer_benchmark/peers/features.py). Cost of funds, noninterest
   income and interchange yield were rejected as outcomes
   ([methodology §4](docs/methodology.md#4-peer-groups)).
2. **Non-disclosure is never zero.** A bank below the RI-E threshold need not itemize
   interchange. Its interchange yield is null with reason `THRESHOLD_GATED`, never computed from
   zero ([§2](docs/methodology.md#2-disclosure-why-non-disclosure-is-never-zero)).
3. **"Material" is a conjunction with a floor on power.**
   * The bootstrap 95% interval (4,000 resamples of peer institutions) must exclude 0, **and**
     the gap must be at least half the peers' interquartile range.
   * With fewer than 20 contributing peers, no interval is produced and the metric reads
     UNDERPOWERED, never "no gap".
   * Benjamini–Hochberg runs over a declared 15-metric family.
   * The measured false-positive rate is 0.056
     ([§5–6](docs/methodology.md#5-the-significance-gate)).
4. **The narrative validator has caught a real error.** On real data, the generator's
   formatter wrote JPMorgan Chase's assets-per-employee gap (+$4.8 million) as `$+5 million`. The
   validator recomputed all 103 figures within tolerance and still failed the run on that unit.
   The synthetic suite had passed with the bug in place. Every numeral in a narrative must carry
   a marker naming its metric key; an uncited number, or a claim the gate does not support, fails
   the run ([§8](docs/methodology.md#8-the-narrative-and-its-validator)).
5. **Runs are reproducible to the file.** `findings.json` records the SHA-256 and retrieval time
   of every source file read (18 for this finding). CI runs the whole suite inside a network
   namespace that has only loopback.

## Run it

Requires Python 3.11 or 3.12.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev,exhibits]"                        # add ,narrative to draft narratives
```

**Manual step: download three files by hand for 2025-12-31.** FFIEC NIC and CFPB refuse
scripted downloads, and this tool does not work around that. The run checks for these files
first, and stops and names any that are missing.

| File | Where | Import as |
|---|---|---|
| `BHCF20251231.ZIP` (FR Y-9C) | https://www.ffiec.gov/npw/FinancialReport/DataDownload | `y9c` |
| `CSV_RELATIONSHIPS.zip` (NIC relationships) | same page | `nic_relationships` |
| `cfpb_tccp-data_2025-12-31.xlsx` (TCCP) | https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2025-12-31.xlsx | `tccp` |

```bash
issuer-benchmark import-manual --source y9c --file BHCF20251231.ZIP --date 2025-12-31 \
    --retrieved <download time, ISO 8601 with timezone> --origin <URL you downloaded from>
# likewise for nic_relationships and tccp
```

**Then the one command:**

```bash
issuer-benchmark run --institution 1216022        # Synchrony Bank; any RSSD ID works
```

It downloads the twelve quarters of Call Report and UBPR from FFIEC CDR, then writes to
`data/processed/run/`:

* `findings.json`: the finding above, plus source vintages;
* `bundle/`: every computed table;
* `deck_<RSSD>.pptx`;
* `exclusions.csv`.

It then starts the workbench on http://127.0.0.1:8501. Add `--narrative` (with
`ANTHROPIC_API_KEY` set) to draft and validate the narrative in the same run; a draft that fails
validation fails the run. `issuer-benchmark validate-narrative <file>` checks any narrative
against the pipeline. [docs/example_narrative/](docs/example_narrative/) holds a real draft from
the run of record, its validation report (37 figures recomputed, all within tolerance) and a copy
with one digit changed that fails. Reading them needs no key.

Agency files are cached under `data/raw/` (git-ignored); none is committed. On a laptop the
full run takes about seven minutes once the files are cached.

## Limitations

* **F555 mixes debit and credit interchange and is a net line.** The interchange yield is biased
  upward where debit is large relative to the card book. Rewards contra items make it negative
  for some issuers: Citibank −1.0%, Goldman Sachs −2.3%. JPMorgan reports 0 on a $216 billion
  card book.
* **FFIEC 031 scope mismatch.** Card balances in the average are domestic, while interchange and
  charge-offs are consolidated. This is material only at Capital One (3.0% of card loans abroad)
  and Citibank (3.7%).
* **Interchange is December-only for FFIEC 051 filers** (76% of banks), so the twelve-quarter
  series has three interchange points.
* **NIC structure files are current snapshots,** not archived as-of vintages. Holding companies
  are attached for the target quarter only.
* **FR Y-9C, NIC and TCCP need a manual download.** The finding does not depend on them, but the
  run requires them.
* **UBPR's card test cannot be reproduced exactly.** Securitized and sold cards are not loaded,
  so TD Bank USA's failure of the test is inferred from loans/assets.
* **TCCP pricing reaches banks only through a hand-reviewed RSSD crosswalk.** TCCP has no
  identifier. The crosswalk resolves 42 of 195 respondents, covering 98.8% of Call Report card
  loans; the other 152 are credit unions, outside the Call Report by the survey's design.
  * Median purchase APR has 41 values (median 24.49%) and annual-fee prevalence has 42.
  * 12 of the 14 card-cluster banks carry both. Varo and 1st Financial are not in the survey.
  * The two metrics are descriptors, never gated. Values are taken as filed: Bangor Savings Bank
    reports APRs of about 0.2%, apparently on the wrong scale, and is not rescaled.
* **One quarter, cross-sectional.** Pooling quarters would change the resampling unit and was
  ruled out. That is why the card specialists stay untestable.
* **Three bank-quarters are excluded** for failed data checks. They are listed with their values
  in [docs/exclusions.csv](docs/exclusions.csv) and drawn as gaps, never interpolated.
* **kNN peer sets for card specialists** reach outside anything comparable. They are reported
  beside the cluster result, never in place of it.

Every decision, number and limitation:
[docs/methodology.md](docs/methodology.md). Metric definitions: [docs/metrics.md](docs/metrics.md).
