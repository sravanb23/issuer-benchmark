# Methodology notes

These notes record decisions and known limitations that are not visible in a metric's
formula. They are written as each one is made, with the evidence behind it, so that a
reader can check the reasoning against the data. Figures are for the 2025-12-31 quarter
unless stated otherwise.

## 1. Target quarter: 2025-12-31

The benchmark is built on the **December** quarter, fixed at **2025-12-31**
(`issuer_benchmark.sources.TARGET_QUARTER`).

The reason is interchange. 3,327 of the 4,394 Call Report filers (76%) file the FFIEC 051.
On the FFIEC 051, Schedule RI-E items 1 and 2, which include item 1.f, "Bank card and credit
card interchange fees", are collected **annually, in the December report only** (FFIEC 051
General Instructions). For most of the population, interchange is therefore an annual
series. Any non-December quarter can't see it, so a benchmark built on one would compare
interchange across the roughly 1,070 FFIEC 031 and 041 filers only.

December also gives full calendar-year income for every year-to-date flow. And the CFPB TCCP
release dated 2025-12-31 covers the six months to that date.

**Vintages used for the quarter** (each in the run manifest):

| Source | File | Vintage |
|---|---|---|
| Call Report | CDR bulk "Call Reports -- Single Period", 12/31/2025 | CDR as of 2026-11-14; sha256 `0ed48bb9…` |
| UBPR | CDR bulk "UBPR Ratio -- Four Periods", 2025 | produced 2026-11-15; sha256 `2f930d93…` |
| FR Y-9C | NIC `BHCF20251231.ZIP`: every row has RSSD9999 = 20251231 | downloaded 2026-12-14; sha256 `a2a17d8c…` |
| NIC relationships | `CSV_RELATIONSHIPS.zip`, which holds the dated history | downloaded 2026-12-14 |
| CFPB TCCP | `cfpb_tccp-data_2025-12-31.xlsx` | retrieved 2026-12-14; sha256 `44a418a8…` |

The FR Y-9C count (379 filers) and the bank-to-holding-company join (465 banks, 374 holding
companies) both come from the 2025-12-31 file.

## 2. interchange_yield: eligibility and materiality floor

`interchange_yield` (F555 / average card loans) is eligible only for a bank with a material
card business. The floor is applied through the metric's `Eligibility` conditions, not its
formula. Every condition must hold:

* average card loans (RC-K) > 0, which is the denominator;
* card loans (RC-C 6.a) ≥ `INTERCHANGE_FLOOR.card_loans_usd_thousands` (default $100 million);
* card loans ≥ `INTERCHANGE_FLOOR.card_share_of_loans` × total loans (default 5%).

A bank below the floor is NOT_APPLICABLE. It is not counted as a non-discloser, and it isn't
in the coverage denominator.

**Why a floor.** Without one, F555 mostly measures debit interchange divided by a token card
book. The median yield over all 521 contributing card holders is 99%. The rank correlation
between yield and card share is −0.76.

**Sensitivity.** These figures come from the real 2025-12-31 quarter, computed by
`scripts/interchange_floor_sensitivity.py` through the unchanged compute path. Nothing is
filtered or winsorized, and negative yields are included in every statistic.

| Floor (card loans and card share of loans) | Eligible | Contributing | Disclosure coverage | Median yield | Q1 | Q3 | Rank corr. with card share | Negative yields |
|---|---|---|---|---|---|---|---|---|
| none (any card balance)¹ | 694 | 521 | 75.1% | 98.59% | 44.17% | 256.41% | −0.76 | 4 |
| $10M and 1% | 59 | 49 | 83.1% | 9.15% | 2.51% | 21.12% | −0.63 | 3 |
| **$100M and 5% (default)** | 29 | 25 | 86.2% | 2.54% | 1.68% | 5.58% | **−0.37** | 3 |
| $1B and 10% | 14 | 11 | 78.6% | 1.90% | 1.18% | 3.30% | −0.16 | 1 |
| $1B and 20% | 13 | 11 | 84.6% | 1.90% | 1.18% | 3.30% | −0.16 | 1 |

¹ This uses the smallest floor the conditions can express: $1 thousand of card loans and
1 part in a million of loans. It excludes 9 of the 703 banks with a non-zero average card
balance, because their quarter-end card loans are under $1 thousand.

**At the default floor the correlation is still negative (−0.37).** It is much weaker than
without a floor. With 25 contributors it can't be distinguished from zero: the two-sided 5%
critical value is about ±0.40. But the direction persists, and it fades only around the
$1 billion floor, where 11 banks remain. This is reported, not resolved. The default was not
moved to make the correlation disappear.

## 3. F555 is a net line (a source limitation)

F555 can carry contra items, such as rewards costs, so its sign and scale differ by issuer.
Three large card issuers in the same quarter show this, measured against average card loans:

* Citibank NA: −1.0%;
* Goldman Sachs Bank USA: −2.3%;
* American Express NB: +21%.

JPMorgan Chase Bank reports 0 on a $216 billion card book. A stored 0 is read as "not
itemized" (see `schema.fields`).

Negative values are real reported net losses. RI-E applies its threshold to the absolute
value precisely for this case. They are never filtered, winsorized or replaced by absolute
values anywhere in the pipeline. This is a limitation of the source: it is reported, not
corrected.

## 4. FFIEC 031 card scope (a source limitation)

On the FFIEC 031, card lines are reported on two different scopes:

* **domestic offices only:**
  * average card loans `cr_avg_card_loans` (RC-K, RCONB561);
  * card interest income `cr_interest_income_card_loans` (RI 1.a.(1)(d)(1), under "loans in
    domestic offices");
* **consolidated bank:**
  * card loans `cr_card_loans` (RCFDB538);
  * the card past-due lines (RCFD);
  * charge-offs and recoveries (RI-B Part I 5.a);
  * interchange (RI-E 1.f).

How this affects each metric:

* `card_interest_yield` is domestic over domestic, so its scopes match within the ratio. Its
  numerator does not match the consolidated card loans used elsewhere.
* `interchange_yield` and `card_net_chargeoff_rate` divide a consolidated numerator by a
  domestic average.
* `card_delinquency_*` are consolidated over consolidated.

All 80 FFIEC 031 filers report on this basis. The gap matters only where card loans sit in
foreign offices. At 2025-12-31 that is 4 of the 80, and it is material at two:

| Bank | Foreign-office card loans |
|---|---|
| Capital One NA | 3.0% of card loans |
| Citibank NA | 3.7% |
| JPMorgan Chase Bank | 0.1% |
| U.S. Bank | $45 thousand |

Across all 031 filers it is 1.3% of 031 card loans. This is recorded, not corrected; the
FFIEC 041 and 051 have no foreign offices.

## 5. TCCP and the Call Report universe

Most TCCP respondents are **credit unions**: 152 of the 195 institutions in the 2025-12-31
release. Credit unions file NCUA 5300 reports, not FFIEC Call Reports, so they are outside
the Call Report universe entirely. This follows from the survey's mandate, which covers card
issuers of every charter type. It is not a data-quality problem.

TCCP carries no RSSD, FDIC or NCUA identifier. Its institution names are mixed-case
renderings that never equal a Call Report name exactly: 0 of 195 do.

Names are therefore **never matched at run time**. `data/reference/tccp_crosswalk.csv` maps
each TCCP institution to an RSSD ID, or records why it maps to none, together with the
evidence. A row is used only once a person has confirmed it.
`scripts/tccp_crosswalk_candidates.py` proposes candidates from the Call Report panel and
NIC, but it decides nothing.

**Coverage at 2025-12-31:**

* **Mapped:** 42 TCCP institutions map to Call Report banks (confirmed), and they hold
  **98.8% of all Call Report credit card loans**. The 24 largest card issuers by card loans
  are all covered. The first missing is #25, Banco Popular de Puerto Rico ($1.3 billion),
  which is not in the survey.
  * 36 of the 42 match on exact legal name, 4 on name plus location evidence, and 2 map a
    holding company to its card bank: Synchrony Financial → Synchrony Bank, and U.S. Bancorp
    → U.S. Bank NA.
* **Pending:** 1 row is proposed but not confirmed. Century Bank (two same-named filers;
  low confidence) maps to nothing until it is confirmed. It holds $963 thousand of card
  loans.
* **Credit unions:** 152 are unmatched credit unions. 149 are confirmed as FCU or SCU with
  an NCUA charter in NIC, and 3 are identified by name.

The M3 survey metrics still join TCCP to banks on exact institution name, which matches
nothing on real data. Wiring the crosswalk into that join is a separate decision.

## 6. The synthetic generator is calibrated to the real panel

The generator (`tests/synthetic.py`) was retuned in M4.1 to the figures recorded in
`tests/fixtures/real/calibration_2025-12-31.json`. A local-only test re-derives those figures
from the cached real file.

| | Real, 2025-12-31 | Tolerance | Generator, 24,000 banks, December |
|---|---|---|---|
| Banks holding any card loans | 16.0% | ±0.02 | within |
| Disclosure among them | 75.0% | ±0.05 | within |
| Mean card share, disclosers / non-disclosers | 1.44 (2.39% / 1.66%) | ±0.5 | within |
| Median card share, disclosers / non-disclosers | 1.13 | ±0.3² | within |

² The first three tolerances were fixed before retuning. The median tolerance was added
afterwards, once the mean ratio's noise was measured.

**M2 assumed a large card-share gap between disclosers and non-disclosers, and that
assumption was wrong.** It came from tying interchange to the size of the card book. On real
data:

* disclosure is flat across card-share bands: 74%, 76%, 78%, 64% and 88% for bands under
  0.1%, 0.1–1%, 1–5%, 5–20% and over 20%;
* 10 of the 39 card specialists report F555 blank or 0.

The generator now models credit card interchange net of contra items. It also has a share of
specialists that put no interchange in F555 at all.

The mean ratio is a noisy statistic, because it is dominated by about 39 specialists: its
bootstrap 90% interval over the real banks is [0.74, 3.48]. The median ratio is the more
robust evidence that there is little gap.

## 7. Validator relaxations forced by real filings

Each relaxation has a named test in `tests/test_sources.py` built on the real filing that
forced it:

* **UBPR ratios may be blank.** FFIEC leaves Eastern Michigan Bank's 2025-12-31 efficiency
  ratio blank.
* **TCCP (institution, product, date) is not a key.** CFPB lists same-named product
  variants: First National Bank of Omaha has three "JAL USA Mastercard" rows, and Barclays
  has one exact duplicate row.
* **Negative card interest income and total noninterest expense are allowed.** At
  2025-12-31, Grand Savings Bank filed −$17 thousand of card interest income and BMO Harris
  Central NA filed −$41 thousand of total noninterest expense.

## 8. Peer groups (M5)

### Design rule: structure, never outcomes

Peer groups are built only from **structural** characteristics: scale, funding mix and
portfolio concentration. They are never built from **performance outcomes**. A peer group
built partly on an outcome controls away the very gap that a later decomposition (M7) is
meant to explain, so the attribution would look cleaner than the data supports.

Candidates considered and **excluded as outcomes**:

* `cost_of_funds`. It is also null for every bank under the other-borrowed-money size test:
  97–100% of UBPR groups C7, C8 and S104.
* `noninterest_income_to_avg_assets`.
* `interchange_yield`, which is also eligible for only 29 banks.

If separation is weak, the next structural candidate is a Herfindahl index over the RC-C
Part I loan categories (see "Next step" below). It is never an outcome metric.

### Features, scaling, exclusions

| Family | Feature | Source |
|---|---|---|
| Asset scale | ln(total assets) | metric `total_assets` (log, because assets are heavy right-tailed) |
| Funding mix | deposits / assets | metric `deposits_to_assets` |
| Portfolio concentration | card loans / total loans | metric `card_share_of_loans` |
| Portfolio concentration | total loans / total assets | RC-C Part I item 12 / RC item 12 (verified fields) |

* **Coverage:** every feature is computable for essentially every bank.
* **Scaling:** each feature is standardized as a z-score (mean and population standard
  deviation over the included banks) before distances are computed.
* **Distance:** Euclidean.
* **Exclusions:** a bank missing any feature is excluded and counted, and nothing is
  imputed. At 2025-12-31, **4,303 of the 4,394 banks are included**. The **91 excluded**
  banks all lack `card_share_of_loans`, because they have no loans at all (mostly trust
  companies).

### Algorithm and choice of k

* **Algorithm:** PAM k-medoids (`issuer_benchmark.peers.cluster`), fully deterministic for a
  given seed:
  * seeded k-medoids++ starts (4 per k);
  * alternate refinement;
  * FasterPAM eager swap passes (Schubert & Rousseeuw, 2021);
  * the lowest-cost start is kept.
* **Medoids:** each medoid is a real bank.
* **Labels:** canonical, numbered by medoid RSSD ID.
* **Choice of k:** set before any result was seen. k runs over **2…20**, and the k with the
  **highest mean silhouette** is selected (the smaller k on ties). Default seed: 20261215.

Mean silhouette at every k (2025-12-31):

| k | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|---|---|---|---|---|---|---|---|---|---|---|
| silhouette | **0.2676** | 0.2361 | 0.2372 | 0.1924 | 0.1863 | 0.2087 | 0.2046 | 0.2147 | 0.2090 | 0.1990 |

| k | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 |
|---|---|---|---|---|---|---|---|---|---|
| silhouette | 0.1989 | 0.1923 | 0.1960 | 0.2009 | 0.2057 | 0.2047 | 0.2071 | 0.2076 | 0.2025 |

**Selected: k = 2.** The curve is low and flat. A silhouette of 0.27 at best is "weak
structure" on Kaufman and Rousseeuw's scale, and every k from 3 to 20 lies between 0.19 and
0.24. **With these four features, US banks form a continuum rather than natural groups.**
The peer groups partition that continuum. "Your peers are these banks" therefore means
"the banks nearest to the same real medoid", not "members of a natural class".

**Stability.** Five other seeds (1–5) reproduce the k = 2 solution exactly: identical
labels and identical cost, so ARI 1.0. On synthetic data with four injected groups, the
pipeline selects k = 4 and recovers them at ARI ≥ 0.95, the stated rate (`tests/test_peers_cluster.py`).

### Result at k = 2

| Cluster | Size | Medoid | Medoid total assets | Median loans/assets | Median deposits/assets |
|---|---|---|---|---|---|
| 0 | 1,765 | State Bank & Trust Co. (RSSD 229342) | $196 million | 0.55 | 0.87 |
| 1 | 2,538 | American Bank, National Association (RSSD 494654) | $700 million | 0.76 | 0.85 |

The split is smaller, liquidity-heavy banks against larger, loan-heavy banks. Median card
share is 0 in both clusters.

### Validation against UBPR's published peer groups

UBPR assigns each bank one primary peer group, published in the CDR UBPR bulk file as
UBPRD164 plus UBPRD186 (definitions: UBPR User's Guide, Technical Information, pp. 11–13):

* commercial banks C1–C8, by RC-K average assets alone since 2026;
* savings banks S101–S104, by size;
* credit card specialty banks X201–X203: card loans over 50% of loans, and loans plus
  securitized cards over 50% of assets;
* bankers' banks B301;
* de novo banks, by year of opening;
* T401, undefined on those pages; its members are trust companies.

**Adjusted Rand index, k = 2 clusters vs the 21 UBPR groups present among the 4,303
included banks: ARI = 0.049.**

**Where they disagree, and why:**

* **Our split is on a different axis.** UBPR's commercial groups are size bands; our k = 2
  split is mainly loan intensity. Size still correlates with it: C7 and C8 (under
  $100 million) fall 84% and 94% in the low-loan cluster, and C1–C4 fall 89–97% in the
  loan-heavy one. But the middle bands, C5 and C6, hold 2,390 banks (56% of those
  clustered), and each splits roughly 2:1 between our clusters on loans/assets. Within a
  size band, liquidity-heavy and loan-heavy banks are different businesses; UBPR averages
  them together.
* **Charter-based groups don't line up.** Savings banks S101–S104 and the de novo groups
  spread across both clusters. Nothing in the features encodes charter or age, by design.
* **Card concentration diverges from UBPR, but not at the selected k.** At k = 2 all 10
  UBPR credit-card banks (X201–X203) sit in the loan-heavy cluster, among 2,528 ordinary
  lenders: 10 outliers cannot carry a medoid of their own at k = 2. A diagnostic only, not
  a selection: at k = 9 they form their own 14-bank cluster (medoid Merrick Bank, median
  card share 69%). It holds all 10 UBPR card banks plus four that UBPR does not treat as
  card banks:
  * TD Bank USA (card share 97.7%, in UBPR C2): it fails UBPR's second test because its
    loans are only 28% of assets;
  * USAA FSB (41%, in S101);
  * Varo Bank (40%, C6);
  * 1st Financial Bank USA (37%, C4): the last three are below UBPR's 50% card-share bar.

  This is the divergence the concentration features are meant to produce. The fixed
  criterion does not select that k, and k was not changed to obtain it. ARI at k = 4 and 9
  would be 0.156 and 0.160, reported only to show that the low ARI is mostly the choice of
  k = 2, not a sign of instability.

### Next step (M5.1)

Separation with four structural features is weak. The next structural candidate is a
**Herfindahl index over the RC-C Part I loan categories**, which distinguishes a diversified
lender from a monoline concentrated in something other than cards. It needs new RC-C
category fields verified against MDRM and the FFIEC taxonomy, so it is a separate milestone.
