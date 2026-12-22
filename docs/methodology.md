# Methodology

This document records every decision the benchmark rests on, the evidence behind it, and
every known limitation, in the order a reader needs them. It is organized by topic:
milestone history is in the git log.

Figures are for the analysis quarter, **2025-12-31**, with the twelve quarters 2023-03-31 to
2025-12-31 behind it, unless stated otherwise. Every headline figure is recomputed by
`issuer-benchmark run` and written to `findings.json` beside the deck, with the SHA-256 and
retrieval time of every source file the run read (section 10).

Contents:

1. Data sources and their access constraints
2. Disclosure: why non-disclosure is never zero
3. The metric dictionary
4. Peer groups
5. The significance gate
6. The multiple-comparison family
7. Decompositions
8. The narrative and its validator
9. Exclusions
10. The one command, the exhibits and the findings file
11. Limitations, all in one place
12. Tests and the network

## 1. Data sources and their access constraints

| Source | What is used | Access | Quarters |
|---|---|---|---|
| FFIEC Call Report (FFIEC 031, 041, 051) | balance sheet, income, RC-C loans, RC-K averages, RC-N past due, RI-B charge-offs, RI-E interchange | CDR bulk download, fetched by the code | all twelve |
| FFIEC UBPR | net interest margin, efficiency ratio, and each bank's published peer group (UBPRD164 + UBPRD186) | CDR bulk "Ratio -- Four Periods", one file a year, fetched by the code | all twelve (three year files) |
| FR Y-9C and the NIC relationship file | top-tier holding company of each bank, and the bank-to-holding-company consolidation check | **manual download**: FFIEC NIC refuses scripted clients (HTTP 403, checked 2026-12-14) | target quarter only |
| CFPB Terms of Credit Card Plans (TCCP) | product APRs and fees | **manual download**: CFPB's file server refuses scripted clients | target quarter only |

**Manual files are imported, never fetched.** `issuer-benchmark import-manual` copies a file a
person downloaded into the cache and records where it came from and when. Headers are never
spoofed to get past a refusal.

**The cache is keyed by vintage.** Every file lives under `data/raw/<source>/<date>/<retrieved
at>/` with a `vintage.json` holding origin, retrieval time, size and SHA-256. A run records
every vintage it read. `data/raw/` is git-ignored: no agency file is committed.

### Why December: 2025-12-31

3,327 of the 4,394 Call Report filers (76%) file the FFIEC 051. On that form Schedule RI-E items
1 and 2, which include item 1.f "Bank card and credit card interchange fees", are collected
**in the December report only** (FFIEC 051 General Instructions). In any other quarter
interchange is visible for only the roughly 1,070 FFIEC 031 and 041 filers. December also gives
full-year income for every year-to-date flow, and the TCCP release dated 2025-12-31 covers the
six months to that date.

### Twelve quarters

`issuer-benchmark backfill` runs the same Call Report and UBPR loaders, unchanged, over
2023-03-31 to 2025-12-31. Every declared field was in force for the whole span (RIADJJ33 from
2019, RCONHK16 and HK17 from 2017), so no period-aware field mapping exists. No quarter is
missing a declared field. UBPR rows match Call Report filers in every quarter.

| Quarter | Call Report filers | Panel | Excluded |
|---|---|---|---|
| 2023-03-31 | 4,724 | 4,724 | 0 |
| 2023-06-30 | 4,697 | 4,697 | 0 |
| 2023-09-30 | 4,669 | 4,668 | 1 |
| 2023-12-31 | 4,641 | 4,641 | 0 |
| 2024-03-31 | 4,623 | 4,623 | 0 |
| 2024-06-30 | 4,594 | 4,593 | 1 |
| 2024-09-30 | 4,572 | 4,571 | 1 |
| 2024-12-31 | 4,543 | 4,543 | 0 |
| 2025-03-31 | 4,519 | 4,519 | 0 |
| 2025-06-30 | 4,477 | 4,477 | 0 |
| 2025-09-30 | 4,435 | 4,435 | 0 |
| 2025-12-31 | 4,394 | 4,394 | 0 |

The twelve quarters feed the rank migration only. Peer groups, scorecards, decompositions and
the narrative are computed on 2025-12-31 alone; quarters are never pooled.

### Vintages behind the finding

The run that produced the README's figures was a clean checkout: a fresh clone and environment,
an empty cache, the Call Report and UBPR fetched from FFIEC CDR by the code, and the three manual
files imported. It read 18 files (from its `findings.json`):

| Source | Report date | Retrieved (UTC) | SHA-256 (first 12) |
|---|---|---|---|
| Call Report | 2023-03-31 to 2025-09-30, eleven files | 2026-12-21 22:29 to 22:32 | one per quarter, in `findings.json` |
| Call Report | 2025-12-31 | 2026-12-21 22:32 | `79df10ea691a` |
| UBPR | 2023 and 2024 year files | 2026-12-21 22:29 and 22:30 | `f16144f78cef`, `3028c8a24db4` |
| UBPR | 2025 year file | 2026-12-21 22:31 | `1bce775aaebe` |
| FR Y-9C | 2025-12-31 (`BHCF20251231.ZIP`; every row has RSSD9999 = 20251231) | 2026-12-14 23:41 | `a2a17d8cd659` |
| NIC relationships | `CSV_RELATIONSHIPS.zip` | 2026-12-14 22:56 | `e475b2db197e` |
| CFPB TCCP | `cfpb_tccp-data_2025-12-31.xlsx` | 2026-12-14 07:19 | `44a418a8e520` |

**CDR files are revised.** The 2025-12-31 Call Report and UBPR files retrieved on 2026-12-14
(`0ed48bb99d23`, `2f930d9372a6`) differ from those retrieved on 2026-12-21: three banks amended
their filings. The eleven earlier Call Report quarters and the 2023 and 2024 UBPR files are
byte-identical across the two retrievals. Every figure here is the same on both vintages at the
precision shown, except the card cluster at k = 7 (section 4). This is why a run records the
SHA-256 of every file it read.

## 2. Disclosure: why non-disclosure is never zero

Interchange is not a Call Report line item. It sits inside Schedule RI item 5.l, "other
noninterest income", and is itemized in RI-E item 1.f (RIAD F555) only when **both** of these
hold on the same report (FFIEC 031/041 and 051 RI-E instructions, item 1):

* |F555| > $100,000, and
* |F555| > 7% of other noninterest income.

A bank below either threshold need not report F555. **A blank F555 therefore means "not
disclosed", not "no interchange income"**: the income exists and sits unitemized in RI 5.l.
Treating it as zero would understate interchange for exactly the banks with a smaller card
fee business, and bias every peer median that includes them. So:

* a metric that needs an undisclosed field evaluates to **null**, with the null reason
  `THRESHOLD_GATED`; it is never computed with the field set to 0;
* the threshold is applied to the absolute value, because RI-E reports a net loss with a minus
  sign, and disclosed negatives are kept;
* the rule is declared once, as structured data in `schema.fields`, and the disclosure layer
  reads it from there rather than restating it.

Every null carries one reason: `NOT_APPLICABLE` (the metric does not apply to this bank),
`THRESHOLD_GATED`, `NOT_SURVEYED` (no TCCP record), `ABSENT` (field missing) or
`ZERO_DENOMINATOR`. Nothing is imputed anywhere in the pipeline. Every aggregate carries its
coverage: contributors, eligible non-contributors, and not eligible.

### Interchange eligibility: a materiality floor

`interchange_yield` (F555 / average card loans) applies only to a bank with a material card
business: average card loans > 0, card loans ≥ $100 million, and card loans ≥ 5% of total loans
(`INTERCHANGE_FLOOR`). Below the floor the metric is `NOT_APPLICABLE`: such a bank is not a
non-discloser and is not in the coverage denominator.

Without a floor F555 mostly measures debit interchange divided by a token card book: the median
yield over all 521 contributors is 99%, and its rank correlation with card share is −0.76.
Sensitivity, real 2025-12-31 data, nothing filtered or winsorized
(`scripts/interchange_floor_sensitivity.py`):

| Floor | Eligible | Contributing | Coverage | Median yield | Rank corr. with card share |
|---|---|---|---|---|---|
| none (any card balance) | 694 | 521 | 75.1% | 98.59% | −0.76 |
| $10M and 1% | 59 | 49 | 83.1% | 9.15% | −0.63 |
| **$100M and 5% (default)** | 29 | 25 | 86.2% | 2.54% | **−0.37** |
| $1B and 10% | 14 | 11 | 78.6% | 1.90% | −0.16 |

At the default the correlation is still −0.37: with 25 contributors it cannot be distinguished
from zero (the two-sided 5% critical value is about ±0.40), but the direction persists. The
floor was not moved to make it disappear.

## 3. The metric dictionary

`issuer_benchmark.metrics.dictionary` declares **22 metrics**: 20 bank-level metrics from the
Call Report and UBPR, and 2 product-level metrics from TCCP. Each declares its formula over
named source fields, its unit, its family, its direction (`higher_is_better`: yes, no, or none
for a descriptor), its eligibility conditions and its disclosure rule.

Its role is to be the **single place a number is defined**. The compute layer, the gate, the
exhibits and the narrative validator all refer to a metric by its key and never restate a
formula. `docs/metrics.md` is generated from it (`issuer-benchmark docs`), so the published
dictionary cannot drift from the code.

Each source field is declared in `schema.fields` with its MDRM code and the form and schedule
line it comes from, verified against MDRM and the FFIEC CDR XBRL taxonomy. A field that could not
be verified is marked UNVERIFIED with a TODO rather than guessed.

**Descriptors.** Five bank metrics have no direction: `total_assets`, `card_loans`,
`card_share_of_loans`, `deposits_to_assets` and `allowance_coverage`. The first four describe
what kind of bank this is. A higher allowance is more conservative but also signals higher
expected losses. They are reported by position only (section 5). The two TCCP metrics are
descriptors too.

### The pricing metrics: TCCP joined through the reviewed crosswalk

TCCP carries no RSSD, FDIC or NCUA identifier, and its names never equal a Call Report name (0 of
195). The two pricing metrics therefore reach a bank **only through the reviewed crosswalk**
(`data/reference/tccp_crosswalk.csv`): each TCCP institution maps to an RSSD ID, or is recorded as
unmatched, with its evidence, and only rows a person has confirmed are used
(`sources.tccp.confirmed_mapping`). Product rows join on (RSSD ID, report date). Names are never
compared at run time, and `compute_metrics` refuses TCCP products without the mapping, so no
name-matching path remains.

**Coverage at 2025-12-31** (`findings.json`, `pricing`):

| | Institutions | Share of Call Report card loans |
|---|---|---|
| TCCP institutions in the release | 195 | |
| **resolved to a Call Report bank** | **42** | **98.8%** |
| unmatched: credit unions (file NCUA 5300, not the Call Report) | 152 | |
| unmatched: proposed, not confirmed (Century Bank, $963 thousand of card loans) | 1 | |

The 42 resolve by exact legal name (36), name plus location evidence (4), and holding company to
its card bank (2: Synchrony Financial to Synchrony Bank, U.S. Bancorp to U.S. Bank NA). **The 152
credit unions stay unmatched and counted.** The survey covers card issuers of every charter, and
credit unions are outside the Call Report universe by design. That is a property of the survey's
mandate, not a data problem.

| Metric | Banks with a value | Card-loan share | Median | Q1–Q3 | Range |
|---|---|---|---|---|---|
| `median_purchase_apr` | 41 | 98.8% | 24.49% | 20.49–28.46% | 0.19–35.99% |
| `annual_fee_prevalence` | 42 | 98.8% | 0.10 | 0.00–0.33 | 0.00–1.00 |

* **Hoosier Heartland State Bank** resolves, but its one product has no purchase APR, so its median
  APR is null (`ABSENT`). Its fee prevalence is computed.
* **Bangor Savings Bank's 0.19% is in the source.** Its one product reports every APR (purchase,
  by tier, cash advance) at about one hundredth of a plausible level: purchase APRs 0.17–0.25%,
  cash advance 0.21–0.29%. This looks like percentages entered on the wrong scale. It is reported
  as filed, not rescaled, and it sets the minimum above.

**The card cluster:** 12 of its 14 banks carry both metrics.

| Bank | Median purchase APR | Share of products with an annual fee |
|---|---|---|
| Comenity Bank | 35.99% | 0.10 |
| Comenity Capital Bank | 31.24% | 0.04 |
| Credit One Bank NA | 29.99% | 0.64 |
| Synchrony Bank | 29.78% | 0.13 |
| Merrick Bank | 29.49% | 0.50 |
| TD Bank USA NA | 28.70% | 0.00 |
| Capital One NA | 27.24% | 0.09 |
| American Express NB | 27.12% | 0.80 |
| Barclays Bank Delaware | 25.24% | 0.40 |
| USAA FSB | 24.65% | 0.13 |
| TCM Bank NA | 21.74% | 0.00 |
| Stride Bank NA | 20.49% | 0.00 |
| Varo Bank NA | not surveyed | not surveyed |
| 1st Financial Bank USA | not surveyed | not surveyed |

Varo and 1st Financial do not appear in the 2025-12-31 TCCP release at all, so `NOT_SURVEYED`
reflects the survey's panel, not a crosswalk gap.

Both metrics are descriptors (no direction) and are not gated. They are not in the scorecards,
exhibits or narrative. They could not be gated against the card cluster in any case: 12 values,
against a minimum of 20 contributing peers.

**Validator relaxations forced by real filings**, each pinned by a test built on the filing that
forced it:

* UBPR ratios may be blank: FFIEC leaves Eastern Michigan Bank's 2025-12-31 efficiency ratio
  blank.
* A TCCP (institution, product, date) triple is not a key: CFPB lists same-named product
  variants.
* Negative card interest income and negative total noninterest expense are allowed: Grand Savings
  Bank filed −$17 thousand of card interest income and BMO Harris Central NA −$41 thousand of
  noninterest expense at 2025-12-31.

## 4. Peer groups

### The rule: structure, never outcomes

Peer groups are built only from **structural** characteristics: scale, funding mix and portfolio
concentration. They are never built from **performance outcomes**. A peer group built partly on
an outcome controls away the very gap that is meant to be measured and explained, so every later
comparison would look cleaner than the data supports.

Candidates considered and **rejected as outcomes**:

* `cost_of_funds`, which is also null for every bank under the other-borrowed-money size test
  (97–100% of UBPR groups C7, C8 and S104);
* `noninterest_income_to_avg_assets`;
* `interchange_yield`, which is also eligible for only 29 banks.

### Features, scaling, exclusions

| Family | Feature |
|---|---|
| Scale | ln(total assets) |
| Funding mix | deposits / total assets |
| Portfolio concentration | card loans / total loans |
| Portfolio concentration | total loans / total assets |

Each feature is a z-score over the included banks (population standard deviation); distance is
Euclidean. A bank missing any feature is excluded and counted, never imputed: **4,303 of 4,394
banks are included**, and the 91 excluded have no loans at all, mostly trust companies.

**Algorithm:** PAM k-medoids (`peers.cluster`), deterministic for a seed (20261215): seeded
k-medoids++ starts (4 per k), alternate refinement, FasterPAM swap passes (Schubert and
Rousseeuw, 2021), lowest cost kept. Each medoid is a real bank, so "your peers are these banks"
is explained by a named centre.

### Finding: US banks form a continuum

**Mean silhouette is 0.19–0.27 at every k from 2 to 30**: "weak" at best on Kaufman and
Rousseeuw's scale, mostly "no substantial structure". There is no natural number of peer groups.
Banks differ by degree along scale, funding and loan intensity, not by kind. The exception is a
handful of card specialists (below). Silhouette is therefore not used to choose k: on a continuum
it picks the least-bad partition, not a real structure.

### Choice of k: UBPR's own granularity, k = 21

k equals the number of UBPR peer groups among the clustered banks: **21** (T401, the trust
companies, drops out because none has loans). The comparison with the agencies is then
like-for-like, and the peer groups have the granularity supervisory peer analysis already uses
(`peers.validate.cluster_at_ubpr_granularity`). The alternative, the largest k whose median group
holds the 30 banks a quartile bootstrap needs, does not bind anywhere in 2–30 (the median group
still holds 156 banks at k = 30), so it cannot discriminate. k = 21 satisfies it: median group
205, smallest 14.

### Validation against UBPR

UBPR assigns each bank one peer group (Technical Information, pp. 11–13): commercial banks C1–C8 by
average assets; savings banks S101–S104 by size; **credit card specialty banks X201–X203**; bankers'
banks; de novo banks by year; T401. A cluster-versus-class comparison is reported on four
measures, at every k, with none used to choose k:

* **ARI** (adjusted Rand index): pairwise agreement, corrected for chance;
* **NMI**, arithmetic-mean normalized, which equals the V-measure;
* **homogeneity**: are our clusters pure with respect to UBPR groups?
* **completeness**: do UBPR groups survive intact inside our clusters?

**At k = 21: ARI 0.129, NMI 0.355, homogeneity 0.432, completeness 0.301.** Over k = 3–30, ARI
stays at 0.10–0.19 and does not rise with k; homogeneity rises (0.08 → 0.47) while completeness
stays flat (0.28–0.42). Finer clusters become purer, but UBPR's groups never survive intact in
them, because our clusters cut across UBPR's size bands on loan intensity and funding.

* **Where the two agree.** UBPR's largest groups survive: all 27 C1 banks (over $100 billion) and
  88% of C2 sit in one cluster (137 banks, medoid Hancock Whitney Bank). All three card groups
  sit in one cluster.
* **Where they do not.** C5, C6, S102 and S103 (2,664 banks) are each spread across 13–16
  clusters. Within a size band our clusters separate banks by loans/assets (0.35 to 0.82 across
  cluster medians) and deposits/assets (0.39 to 0.90), which UBPR averages together. Savings and
  de novo banks scatter because nothing in the features encodes charter or age, by design.

`scripts/peer_diagnostics.py` reproduces the full curve over k = 2–30.

### The headline finding: the card cluster

One cluster holds **all 10** of UBPR's credit card specialty banks and four more: 14 banks, medoid
**Merrick Bank**. It is **the same 14 banks at every k from 8 to 23**
(`scripts/card_cluster_stability.py`, which runs every k from 5 to 30): a stable result, not an
artifact of one k. Outside that range:

* **k = 5–6:** the specialists sit inside clusters of several hundred banks.
* **k = 7 depends on the data vintage.** On FFIEC's 2026-12-14 Call Report file it gives the same 14
  banks. On the 2026-12-21 file it does not: the specialists join a 341-bank cluster. The only
  difference between the two files is three banks' amended figures (two small banks' total assets,
  one bank's expense and provision), so at k = 7 PAM sits between two nearly equal partitions.
  Nothing else in this document changed between the two vintages beyond the seventh significant
  figure.
* **k = 24 onward:** the cluster splits into two halves of 7, identically on both vintages.

`findings.json` records the membership at k = 7, 9 and 21 on every run
(`card_cluster_membership_by_k`).

| Bank | UBPR group | Card loans / loans | Loans / assets | Total assets |
|---|---|---|---|---|
| Credit One Bank NA | X202 | 100% | 87% | $2.0B |
| Comenity Bank | X201 | 100% | 87% | $7.8B |
| Barclays Bank Delaware | X201 | 97.8% | 77% | $47.6B |
| **TD Bank USA NA** | **C2** | **97.7%** | **28%** | $34.6B |
| Comenity Capital Bank | X201 | 96.7% | 86% | $13.6B |
| Synchrony Bank | X201 | 92.5% | 89% | $112.1B |
| Merrick Bank (medoid) | X201 | 70.5% | 96% | $9.3B |
| American Express NB | X201 | 66.7% | 81% | $211.3B |
| TCM Bank NA | X203 | 64.0% | 80% | $0.4B |
| Capital One NA | X201 | 56.3% | 69% | $658.5B |
| Stride Bank NA | X202 | 53.1% | 85% | $4.9B |
| **USAA FSB** | **S101** | **40.6%** | 42% | $108.0B |
| **Varo Bank NA** | **C6** | **40.2%** | 25% | $0.4B |
| **1st Financial Bank USA** | **C4** | **37.4%** | 71% | $1.4B |

UBPR classes a bank as a card specialist only if card loans exceed 50% of its loans **and** its
loans plus securitized and sold cards exceed 50% of its assets (Technical Information, p. 12).
Each of the four banks we add misses one fixed cut-off:

* **TD Bank USA**: 97.7% of its loans are cards, a card monoline by any measure, but its loans are
  only 28% of assets. It evidently fails UBPR's second test, so UBPR places it among $10–100
  billion commercial banks (C2). Securitized and sold cards are not loaded here, so this is
  inferred from loans/assets, not computed from UBPR's exact test.
* **USAA FSB, Varo Bank and 1st Financial Bank USA** hold 37–41% of loans in cards, under UBPR's
  50% bar. UBPR groups them by size and charter.

The two methods agree on every bank UBPR calls a card specialist. Clustering on portfolio
concentration adds the banks where cards are the dominant business but fall on the wrong side of
a fixed threshold.

**And the cluster is too small to test anything against.** Each member has 13 peers, against the
minimum of 20 (section 5). Every gated metric of every card-cluster bank is UNDERPOWERED. For the
largest issuers, no structurally comparable peer set of testable size exists in public data.

### A second peer definition: nearest neighbours, testable but not comparable

The medoid cluster stays the primary peer group. The **kNN peer set** (`peers.knn`) lives in the
same standardized space: for one institution and one metric, the **20 nearest other banks with a
value for that metric**, nearest first, ties broken by RSSD ID. Every kNN set carries each
member's distance, and results against the two definitions are always reported side by side.

**Reference scale** (all 4,303 banks, `findings.json`, `distance_scale`): the median bank's
20th-nearest neighbour lies **0.31** away; 90% lie within 0.67. The largest values belong to the
card specialists themselves (up to 19.1).

| Bank | Nearest | 20th nearest | Nearest ÷ median 20th | 20th ÷ median 20th |
|---|---|---|---|---|
| Synchrony Bank | 1.71 | 17.56 | **5.6×** | 57× |
| American Express NB | 2.44 | 12.10 | 8.0× | 39× |
| Capital One NA | 2.57 | 10.41 | 8.4× | 34× |
| TD Bank USA | 3.13 | 18.79 | 10.2× | 61× |

**Synchrony's nearest neighbour is about six times as far away as a typical bank's twentieth.**
Its 20 nearest are its 13 cluster mates (1.71 to 13.16) and seven outsiders (13.63 to 17.56):
First National Bank of Omaha, Lead Bank, Citibank, Coastal Community Bank, a "First National
Bank", Bankers' Bank of Kansas and First Savings Bank.

Gate cells at floor 0.5, BH-adjusted, 15 gated metrics each:

| Bank | Against the card cluster | Against kNN: material / significant but small / not significant |
|---|---|---|
| Synchrony Bank | 15 underpowered | 5 / 2 / 8 |
| American Express NB | 15 underpowered | 10 / 1 / 4 |
| Capital One NA | 15 underpowered | 1 / 0 / 14 |
| TD Bank USA | 15 underpowered | 2 / 6 / 7 |

The kNN results depend on which non-specialists the neighbourhood happens to include. Capital
One's includes JPMorgan Chase and Citibank and looks ordinary. Synchrony's includes a bankers'
bank and small community banks and looks distinctive. Part of the isolation is the feature space
itself: card share has a population standard deviation of 0.045, so a specialist sits 10–20
standard deviations out on that axis alone. That is the same space the clusters are built in.

What each supports:

* **Medoid cluster:** "your peers are these banks", and quartile positions among them. For a card
  specialist, **no gap claim at all**.
* **kNN:** only "relative to the 20 least-dissimilar banks with this metric (named, with their
  distances), the gap is …". It is not a peer-group finding and is never presented as one.

### The fifth feature: RC-C loan-mix Herfindahl. Tested, not kept.

`loan_mix_hhi` = Σ sᵢ² over the RC-C Part I loan categories (16 declared per form in
`schema.fields.LOAN_CATEGORIES`, plus foreign-office real estate for FFIEC 031 filers that report
only the column A total). The categories partition total loans exactly for all 4,394 filers. On
the same diagnostics the fifth feature does not improve separation: it beats four features on
silhouette at 2 of 29 k, ARI at 4, NMI at 3, homogeneity at 3 and completeness at 3. At k = 21 it
gives ARI 0.125, and its card cluster tightens to the 10 UBPR specialists plus TD Bank USA. The
project keeps four features (`scripts/peer_diagnostics.py --features five` reproduces the
comparison).

## 5. The significance gate

### The resampling axis

For one metric, one report date and one peer group, the bootstrap resamples the **peer
institutions** with replacement (`analysis.bootstrap`), never across dates, metrics or within an
institution. The question is how precisely the peer median is known, given which banks happen to
be peers. A peer with a null value is not resampled; nothing is imputed.

### The gate is a conjunction, with four cells

* **gap** = the institution's value − the median of its peers' values;
* its 95% percentile interval from **4,000** resamples, seeded (20261215);
* **standardized gap** = gap / the peers' interquartile range (IQR).

| Cell | Rule |
|---|---|
| SIGNIFICANT_AND_LARGE ("material") | the interval excludes 0 **and** \|gap\| ≥ 0.5 IQR |
| SIGNIFICANT_BUT_SMALL | the interval excludes 0, \|gap\| < 0.5 IQR |
| NOT_SIGNIFICANT | the interval includes 0 |
| UNDERPOWERED | **fewer than 20 contributing peers: no interval is produced** |

An underpowered result is never reported as "no gap": a wide interval would read as one, and
missing data is not evidence. **The 0.5 IQR floor** places a material institution outside its
peers' middle half; results at 0.25 and 1.0 are also computed, and the floor was not tuned to any
count of findings. Significance alone is cheap in a large group: against a 137-bank cluster
JPMorgan Chase is significant on 12 of the 14 gated metrics it can be tested on (it has no
interchange value), and material on 7.

### The minimum of 20, set by simulation before any real result

20 is the smallest peer count at which the 95% percentile-bootstrap interval for a median covered
the true median at least 93% of the time under normal, log-normal (σ = 1) and t(3) data, at that
count and every larger count tested (2,000 replications per cell, B = 999):

| Peers | 5 | 8 | 10 | 15 | **20** | 25 | 30 | 40 |
|---|---|---|---|---|---|---|---|---|
| normal | .939 | .927 | .933 | .923 | **.938** | .949 | .947 | .949 |
| log-normal | .932 | .914 | .940 | .921 | **.938** | .953 | .931 | .951 |
| t(3) | .931 | .922 | .947 | .916 | **.944** | .950 | .932 | .944 |

Coverage is non-monotone at small counts because a sample median is discrete, which is why every
larger count must pass too. The minimum is not lowered to make more gaps testable.

**Measured false-positive rate** (H0: the institution equals the population median): **0.056,
95% interval [0.053, 0.059]**, pooled over 18,000 runs at 20, 60 and 205 peers. About 0.06 at the
minimum count: the percentile bootstrap of a median is mildly anti-conservative at small n. It is
reported, not corrected.

### Descriptors are not gated

A descriptor (`higher_is_better = None`) gets its value, the peer median, its percentile with a
bootstrap rank interval, and its quartile, with coverage. It gets no gap, interval, p-value or
cell: every gate column reads `DESCRIPTOR`. JPMorgan at 65 IQRs above its peers on total assets
is a statement that it is large, not a finding. `GapResult.cell()` raises for a descriptor rather
than return a default.

### What public data supports at 2025-12-31

**581 of 45,233 gated institution–metric pairs are underpowered (1.3%)**, concentrated where this
project is aimed:

* every gated metric of every card-cluster bank: 15 of 15, for all 14;
* `interchange_yield`: 25 of 25 pairs. Its eligible disclosers are split between the card cluster
  and the megabank cluster, so no peer group reaches 20.

`tests/test_significance_real.py` pins these counts on the cached real quarter.

## 6. The multiple-comparison family

A scorecard tests up to 15 metrics for one institution. At 5% an unadjusted scorecard reliably
shows a spurious material finding, so **Benjamini–Hochberg at q = 0.05** adjusts the
significance half of the gate within each scorecard. The narrative and the exhibits use the
BH-adjusted cells; raw cells are kept in the data.

The family is declared in code, not implied by whatever was requested
(`analysis.significance.GATED_FAMILY`): **the 15 bank-level metrics with a direction**:
`net_interest_margin`, `card_interest_yield`, `interchange_yield`,
`noninterest_income_to_avg_assets`, `total_revenue_yield`, `card_net_chargeoff_rate`,
`card_delinquency_30_89`, `card_nonaccrual_and_90_plus`, `provision_to_avg_assets`,
`efficiency_ratio`, `noninterest_expense_to_avg_assets`, `salary_expense_to_avg_assets`,
`assets_per_employee`, `cost_of_funds`, `return_on_assets`.

* **Over what:** one institution, one period, one peer definition.
* **Excluded:** members that are UNDERPOWERED or have no value for the institution. They are absent,
  never counted as non-rejections. The tested count is on every row as `bh_family_tested`.
* **Enforced:** `scorecard` always evaluates the whole family before selecting rows, so
  requesting fewer metrics cannot change the correction. `scorecard_from` refuses a result set
  that omits a member or adds a non-member.

Why it had to be declared: removing the five descriptors from the family once moved Capital One's
kNN scorecard from 3 material metrics to 1 with no underlying number changing. A correction
whose strictness follows whatever happens to be computable lets coverage differences pass as
findings.

## 7. Decompositions

### DuPont: an exact ROA waterfall (`analysis.dupont`)

    ROA = revenue yield − noninterest expense − provision + residual

* Every term is a dictionary metric read by key (`total_revenue_yield`,
  `noninterest_expense_to_avg_assets`, `provision_to_avg_assets`, `return_on_assets`), and all
  four are annualized flows over RC-K average assets: a common base, checked at import.
* The residual is taxes, securities gains, discontinued operations and noncontrolling interests,
  none of them a dictionary metric. It is drawn as "not a metric: not gated".
* The terms sum to ROA within 1e-9 on every row; an institution missing a term has no
  decomposition and carries the missing metric's null reason.
* **The gap is against the peers' mean, not their median.** Means are additive and medians are
  not, so only a mean gap splits exactly into term contributions. Each bar wears its own metric's
  gate state against the median, and the two quantities are never mixed.

DuPont is computed per institution against both peer definitions, for every institution in the
deck.

### Oaxaca–Blinder: the efficiency-ratio gap (`analysis.oaxaca`)

The original hypothesis was that **mid-size card issuers' efficiency disadvantage against large
issuers is mix rather than cost discipline**. Every formulation choice was fixed before any real
decomposition was run:

* **Outcome:** `efficiency_ratio` (UBPR, percent), in levels. Only a levels decomposition sums to
  a gap stated in percentage points; a log decomposition splits a ratio of geometric means and is
  undefined for non-positive revenue.
* **Groups:** card issuer = card loans ≥ $100 million and ≥ 5% of loans (the interchange floor).
  Size uses UBPR's own cut-offs on RC-K average assets: **mid-size $10–100 billion (A)** against
  **$100 billion and over (B)**. Gap = A − B.
* **Characteristics:** the four structural peer features, nothing else. No outcome is on the
  right-hand side.
* **Formulation:** twofold with a **pooled reference** (Neumark 1988, with a group indicator in
  the pooled regression as in Jann 2008), because neither group is a natural standard. The A- and
  B-reference twofold splits and the threefold split are always computed alongside. The detailed
  split covers the endowment only: a detailed coefficient effect depends on where each
  characteristic's zero is.
* **Weighting:** equal weight per institution (how does a typical mid-size bank compare?), with
  asset weighting as the robustness check.
* **Identity:** components sum to the gap within 1e-8 pp on the point estimate and every bootstrap
  replicate (largest seen: about 4e-12).
* **Uncertainty:** institutions resampled within each group, 4,000 resamples; 95% percentile
  intervals. **Shares of the gap are reported only when the gap's own interval excludes 0**;
  otherwise a share divides by values near 0 and its "interval" is noise.
* **A group with fewer than 20 complete institutions yields no decomposition**, not a point
  estimate.

**Result 1: the hypothesis was not testable.** Of 29 card issuers at 2025-12-31, **5 are mid-size
and 10 are large**, against a minimum of 20 per group. `oaxaca` returns `NoDecomposition`. The
boundaries were not moved and quarters were not pooled to manufacture one.

**Result 2: the all-banks contrast is a well-powered null.** The same decomposition on every bank
on the same size boundaries, without the issuer filter: **124 mid-size against 31 large** (one
mid-size bank, Charles Schwab Trust Bank, has no loans and leaves for a missing characteristic).

| | Estimate | 95% interval |
|---|---|---|
| mean efficiency ratio, $10–100B | 55.77% | |
| mean efficiency ratio, $100B+ | 53.05% | |
| **gap (A − B)** | **+2.72 pp** | **−2.77 to +8.49** |
| endowment (structure) | +1.78 pp | −6.65 to +10.68 |
| unexplained (coefficients) | +0.94 pp | −10.57 to +11.95 |

**The gap's own interval includes zero**, so there is no gap to attribute and no share is
reported. Mid-size banks as a whole are not distinguishably less efficient than large banks on
this quarter, and the decomposition says nothing about mix versus cost.

## 8. The narrative and its validator

A narrative is only as trustworthy as its least-checked number. Every figure and every comparison
with peers in a narrative carries a citation marker, and `narrative.validate` recomputes each
figure from the pipeline and checks each claim against the gate. It exits non-zero on any
failure and lists every failure in one run.

### The citation format

    [+50 bp]{fig metric=return_on_assets rssd=1001 period=2025-12-31
             stat=gap_to_median peers=cluster unit=bp}

    [[+50 bp]{fig ...} above the peer median, a material gap]{claim kind=material
        metric=return_on_assets rssd=1001 period=2025-12-31 peers=cluster dir=above}

A figure names its metric key, entity, period, statistic (`value`, `peer_median`,
`gap_to_median`, `gap_to_median_iqr`, `percentile`, `peers_contributing`), peer definition and
display unit; a missing key is a parse error. A claim is `material`, `small`,
`not_significant`, `underpowered` or `position`. There is no floor key and no raw-versus-BH key,
so a narrative cannot shop for a floor.

### What fails

* unparseable markers, and unknown metrics, entities or periods;
* a figure that differs from its recomputed value by more than its unit's tolerance;
* a figure the pipeline did not compute: a gap for an underpowered comparison or a descriptor;
* **any uncited numeral**, spelled-out number or stray unit word;
* gate language outside a claim marker (material, significant, outperform, gap, quartile, "above
  peers", and the rest of a deliberately over-inclusive lexicon);
* a claim whose kind, direction or quartile disagrees with the gate, in either direction;
* wording that overstates its kind, such as "in line with" for a not-significant result;
* a significance or gap claim about a descriptor;
* an escape that fails its own check.

**Tolerances** are half the last displayed digit at the precision the generator is told to write:
0.5 bp, 0.005 pp, 0.005 percent, $0.5 thousand or million, $0.005 billion, 0.005 IQR, half a
percentile, and 0 for counts. A correctly rounded figure always passes; one displayed digit off
always fails. **Escapes** (year, date, RSSD ID, count of named entities) are each checked, never
trusted, and printed in the output.

### It has caught a real error

On the real 2025-12-31 pipeline, the generator's own figure formatter wrote JPMorgan Chase's
assets-per-employee gap (+$4.8 million against its peer median) as **`$+5 million`**, with the sign
inside the currency symbol. The validator recomputed all 103 figures in that fact sheet within
tolerance and still failed the run, on that one display, as a UNIT error ("display text does not
read as US dollars, millions"). The synthetic suite had passed with the bug in place. The
formatter now writes `+$5 million`, and a test pins the signed dollar formats.

### Generation (`narrative.draft`)

* **One model, no fallback.** Drafts come from `DRAFT_MODEL` (`claude-opus-5-5`). If it declines,
  the run fails with the model's name and the refusal reason; a response from any other model is
  also a failure.
* **What it sees:** a fact sheet of computed results only, with each figure pre-formatted inside
  its marker, the gate cell, coverage, the claim the gate permits, and what may not be said. Never
  raw panel data.
* **One call, no retry.** A failing draft is written next to its validation report and fails the
  run. A harness that retries until green validates nothing.
* **Credentials** come from the environment (`ANTHROPIC_API_KEY`), never the repository.

`issuer-benchmark run ... --narrative` drafts and validates in the same run;
`issuer-benchmark validate-narrative <file>` validates any narrative against the cached pipeline.

## 9. Exclusions

When one bank's record fails a data-quality check, **that bank-quarter is dropped and the quarter
is kept**. No check is relaxed and no value is filled, imputed or corrected.

* An FFIEC 031 foreign-office item left blank is read as 0 only when consolidated loans equal
  domestic loans and foreign-office deposits are blank or 0. A blank that fails this excludes the
  record.
* Record-level value checks (a negative value where none is allowed, a required field blank,
  loans above assets, card loans above loans) name the failing rows; those rows are dropped and
  the rest of the quarter must still pass the unchanged panel validator.
* Structural failures (columns, keys, dtypes, form consistency) still fail the whole quarter: they
  catch parser errors that dropping rows would hide. So do more than 10 exclusions in one quarter.

Every exclusion is written to **`docs/exclusions.csv`** (`rssd_id, report_date,
institution_name, check, reason, failed_values, reviewed, assessment`); a run replaces the rows
for the quarters it loaded, so the row count is the running count. An exclusion without a written
assessment is marked `reviewed = no` and printed as UNREVIEWED.

Running count: **3** bank-quarters, all reviewed.

| RSSD | Period | Bank | Check | Values that failed |
|---|---|---|---|---|
| 694904 | 2023-09-30 | Flagstar Bank, N.A. | foreign-office blank | RCFN3404 blank; RCFD2122 85,920,917; RCON2122 85,920,916; RCFN2200 0 |
| 694904 | 2024-06-30 | Flagstar Bank, N.A. | foreign-office blank | RCFN3404 blank; RCFD2122 82,398,175; RCON2122 82,398,174; RCFN2200 0 |
| 296858 | 2024-09-30 | First National Bank of Lindsay, OK | negative value | RCON3123 (allowance) −7,427 |

**Why Flagstar has two gaps.** Flagstar filed FFIEC 041 at 2023-03-31 and 2023-06-30 and FFIEC
031 from 2023-09-30: ten 031 quarters. In two, consolidated loans exceed domestic loans by $1
thousand; in the other eight they match exactly; foreign-office deposits are 0 or blank in all
ten. This reads as rounding, not foreign-office activity. The rule is not changed: it cannot tell
a $1 thousand rounding difference from a $1 thousand foreign loan.

**Lindsay.** Allowance −$7,427 thousand against +$2,753 and +$2,768 thousand in the two prior
quarters, on about $114 million of assets. The bank files nothing afterwards; a closure would
explain that but is not verified.

Exhibits draw an excluded bank-quarter as a gap. The rank migration never carries a prior rank
across one.

## 10. The one command, the exhibits and the findings file

`issuer-benchmark run --institution <RSSD>`:

1. **Preflight.** Checks the cache for the target quarter's manual files: FR Y-9C, NIC
   relationships, CFPB TCCP. If any is missing it stops, names the file and what cannot be done
   without it, and writes nothing.
2. **Loads twelve quarters** of Call Report and UBPR, and the full target quarter (TCCP, Y-9C, the
   holding-company join and the consolidation check). A quarter that fails stops the run;
   exclusions are recorded.
3. **Computes** the peer groups once, then `findings.json` (below) and the exhibit bundle.
4. **Writes the deck** (python-pptx).
5. **Narrative**, with `--narrative` only: one draft, validated against the same run.
6. **Starts the Streamlit workbench** on 127.0.0.1 and waits for its health check.

**`findings.json`** holds every headline number: the card cluster with each member's features
and UBPR group, its membership at k = 7, 9 and 21, agreement with UBPR, the distance scale, both
Oaxaca groupings with intervals, TCCP pricing coverage, the exclusion count, and the vintage of
every source file read
(source, report date, retrieval time, origin, SHA-256). The README's figures are checked against
it.

**One computation, one renderer.** `exhibits.bundle` computes everything the exhibits show;
`exhibits.render` draws each exhibit as PNG bytes; the workbench and the deck display those bytes
and compute nothing. Each figure's SHA-256 is printed under it in the app and stored in the slide
notes, and a test compares app and deck byte for byte. Every exhibit prints its period and
coverage, and every gated figure wears one of five states with a fill, a texture and a label
(material, significant but small, not significant, underpowered: not tested, descriptor: not
gated), so colour never carries a state alone.

The exhibits: peer scorecard, quartile position, DuPont waterfall, Oaxaca split (which states
"no decomposition" when there is none), twelve-quarter rank migration (gaps drawn as gaps; one
point a year for interchange), peer grouping, and interchange coverage per cluster.

## 11. Limitations, all in one place

**Source limitations, reported rather than corrected:**

* **F555 mixes debit and credit interchange, net.** RI-E 1.f is "bank card and credit card"
  interchange, so it includes debit interchange while the denominator is credit card loans only.
  The yield is biased upward for banks whose debit franchise is large relative to their card
  book, and the bias grows as card share falls (hence the eligibility floor, section 2). F555 is
  also a net line that can carry contra items such as rewards: at 2025-12-31 Citibank reports
  −1.0% of average card loans, Goldman Sachs Bank USA −2.3%, American Express NB +21%, and
  JPMorgan Chase 0 on a $216 billion card book (a stored 0 is read as "not itemized"). Negative
  values are kept.
* **FFIEC 031 scope mismatch.** On the 031, average card loans (RC-K, RCONB561) and card interest
  income cover domestic offices only, while card loans (RCFDB538), past-due lines, charge-offs and
  interchange cover the consolidated bank. `interchange_yield` and `card_net_chargeoff_rate`
  divide a consolidated numerator by a domestic average. It matters only where card loans sit
  abroad: at 2025-12-31, Capital One (3.0% of card loans) and Citibank (3.7%); 1.3% of all 031
  card loans.
* **Interchange is December-only for FFIEC 051 filers** (76% of banks). Across the twelve quarters
  interchange has three annual points, not twelve, and the rank-migration exhibit says so.
* **NIC files are current snapshots.** The relationship file is today's download. It reconstructs
  control as of a date from each relationship's start and end dates, but any relationship NIC has
  since revised or deleted reflects NIC's current record, not what was on file at the quarter.
  Holding companies are attached for the target quarter only.
* **The FR Y-9C, the NIC relationship file and the TCCP workbook are manual downloads.** NIC and
  CFPB refuse scripted clients. A run from a clean checkout needs a person to download three files
  and import them; the run stops and says so if they are missing.
* **UBPR's card-specialist test cannot be reproduced exactly.** Its second test counts securitized
  and sold card balances, which are not loaded. TD Bank USA's failure of that test is inferred
  from its loans/assets ratio.
* **TCCP reaches banks only through a hand-reviewed crosswalk.** TCCP carries no identifier, so
  the join depends on `data/reference/tccp_crosswalk.csv`, which a person must extend and confirm
  for each new release. A respondent missing from it stops the pricing coverage with an error
  rather than being skipped. At 2025-12-31 it resolves 42 of 195 respondents, covering 98.8% of
  Call Report card loans. The other 152 are credit unions, outside the Call Report by the survey's
  mandate, plus one proposed match not yet confirmed.
* **TCCP values are issuer-reported and taken as filed.** One respondent, Bangor Savings Bank,
  reports APRs about a hundredth of a plausible level; it is kept, not rescaled. "Purchase APR
  median" is undefined by CFPB (`docs/metrics.md`, open TODOs).
* **The pricing metrics are descriptive only.** Two card specialists (Varo, 1st Financial) are not
  in the survey, and the card cluster's 12 values are below the minimum for any peer test.

**Method limitations:**

* **One cross-section.** Every test is on one quarter. Pooling quarters would change the
  resampling unit and was ruled out, which is why the card specialists stay untestable and the
  issuer decomposition does not exist.
* **The gate is slightly permissive at its minimum:** false-positive rate about 0.06 at 20 peers,
  0.056 pooled.
* **kNN sets are testable, not comparable** (section 4). A kNN result for a card specialist is a
  statement about a mostly-specialist neighbourhood padded with whatever lies next nearest.
* **The clustering finds a continuum.** Cluster membership away from the card specialists is a
  partition of a continuum, not a natural class. Even the card cluster is stable only over a range
  of k (8 to 23), and at k = 7 three banks' amended filings change it.
* **Agency files are revised after publication.** A finding is tied to the vintages its run
  recorded; a later CDR file can move a result that sits on a knife edge.
* **The interchange-yield rank correlation with card share survives the floor** (−0.37, not
  distinguishable from zero with 25 contributors).

## 12. Tests and the network

* No test touches the network and no test calls a model. Generation is tested against stubs and a
  hand-written response in the Messages API's shape.
* CI runs the suite inside a network namespace with only the loopback interface up.
  `offline-checks.sh` first proves that no external host (the package index, FFIEC CDR, a public
  resolver) is reachable and that no interface but `lo` is up. Two tests may connect to 127.0.0.1
  and nothing else (`@pytest.mark.loopback_only`): the one that starts the dashboard, and the
  workbench test, because asyncio on Windows uses a loopback socket.
* Real-data tests run locally against the cache and are skipped in CI, because agency files are
  not committed. Synthetic panels are calibrated to the real 2025-12-31 quarter
  (`tests/fixtures/real/calibration_2025-12-31.json`), and a local test re-derives the calibration
  from the cached file.
