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

> **Superseded by section 9 (M5.1).** This section is kept as M5 reported it. M5.1 found that its single ARI of 0.049 measured the mismatch between 2 clusters and UBPR's 21 groups more than any disagreement about structure, and that the silhouette rule chose the least-bad k on a continuum. Section 9 replaces both.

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

## 9. Peer groups, re-evaluated (M5.1; supersedes section 8)

M5.1 does not retune M5. It corrects how the clustering is evaluated and how k is chosen,
then tests one more structural feature. The features, the algorithm (deterministic PAM
k-medoids), the seed (20261215) and the 4,303 included banks are unchanged.

### Why the M5 statistic misled

An ARI between a 2-cluster partition and UBPR's 21 peer groups is dominated by the
difference in granularity. Two groups cannot match twenty-one, whatever they agree about.
The 0.049 therefore said little about structure.

M5.1 reports, at every k from 2 to 30:

* **ARI**;
* **normalized mutual information (NMI)**, arithmetic-mean normalized, which equals the
  V-measure;
* **homogeneity**: are our clusters pure with respect to UBPR groups?
* **completeness**: do UBPR groups survive intact inside our clusters?
* the **like-for-like ARI at matched granularity**, k = 21, the number of UBPR peer groups
  among the clustered banks. T401, the trust companies, drops out entirely: none has loans.

No k is chosen to maximize any of these measures.

### Finding: US banks form a continuum on these features

**Mean silhouette is 0.19–0.27 at every k from 2 to 30.** On Kaufman and Rousseeuw's scale
that is "weak" at best, and mostly "no substantial structure". There is **no natural number
of peer groups** in this data. Readers who have clustered bank balance sheets will recognize
this: banks differ by degree along scale, funding and loan mix, not by kind. The exceptions
are a few true specialists, the card cluster below.

Consequently **silhouette is not a sound basis for choosing k here**. On a continuum it picks
the least-bad partition, not a real structure. It is dropped as the selection rule.

### Selection rule: k matches UBPR's granularity (k = 21)

Two decision-relevant rules were considered:

* **(a) Matched granularity: chosen.** k equals the number of UBPR peer groups among the
  clustered banks: **21**. This makes the comparison with the agencies native, and gives
  peer groups the granularity that supervisory peer analysis already uses
  (`peers.validate.cluster_at_ubpr_granularity`).
* **(b) Bootstrap size: not chosen.** This is the largest k whose median peer group holds at
  least 30 banks, the minimum for an M6 bootstrap of quartiles: with 30 banks, each quarter
  of the distribution has about 7–8 banks. **This rule does not bind anywhere in 2–30**: the
  median peer group still holds 156 banks at k = 30 (four features). Inside the range it
  would just pick the range maximum, so it cannot discriminate.

  What it would have given: k = 30 (the edge of the range), with median group size 156 and
  smallest group 7. It is the M6-relevant constraint, and k = 21 satisfies it comfortably:
  median group 205, smallest group 14, the card cluster.

### Diagnostics over k: four features against five

Both feature sets cover the same 4,303 banks. Bold marks the selected k.

| k | silhouette 4 / 5 | ARI 4 / 5 | NMI 4 / 5 | homogeneity 4 / 5 | completeness 4 / 5 | median size 4 / 5 | smallest 4 / 5 |
|---|---|---|---|---|---|---|---|
| 2 | 0.268 / 0.221 | 0.049 / 0.037 | 0.115 / 0.102 | 0.076 / 0.068 | 0.230 / 0.211 | 2151.5 / 2151.5 | 1765 / 1546 |
| 3 | 0.236 / 0.237 | 0.168 / 0.079 | 0.293 / 0.145 | 0.224 / 0.107 | 0.422 / 0.224 | 1385 / 1387 | 1132 / 590 |
| 4 | 0.237 / 0.189 | 0.156 / 0.172 | 0.252 / 0.268 | 0.210 / 0.221 | 0.316 / 0.339 | 1024 / 1086 | 759 / 577 |
| 5 | 0.192 / 0.199 | 0.135 / 0.160 | 0.243 / 0.249 | 0.215 / 0.217 | 0.278 / 0.293 | 785 / 803 | 634 / 309 |
| 6 | 0.186 / 0.156 | 0.187 / 0.146 | 0.308 / 0.253 | 0.289 / 0.233 | 0.331 / 0.277 | 717 / 691.5 | 577 / 330 |
| 7 | 0.209 / 0.140 | 0.188 / 0.156 | 0.313 / 0.293 | 0.294 / 0.285 | 0.334 / 0.303 | 695 / 640 | 14 / 396 |
| 8 | 0.205 / 0.154 | 0.169 / 0.157 | 0.323 / 0.298 | 0.314 / 0.290 | 0.333 / 0.306 | 607.5 / 592 | 14 / 14 |
| 9 | 0.215 / 0.158 | 0.160 / 0.154 | 0.312 / 0.292 | 0.313 / 0.292 | 0.311 / 0.293 | 567 / 440 | 14 / 14 |
| 10 | 0.209 / 0.159 | 0.142 / 0.177 | 0.302 / 0.319 | 0.311 / 0.328 | 0.293 / 0.311 | 490 / 491.5 | 14 / 14 |
| 11 | 0.199 / 0.163 | 0.190 / 0.142 | 0.348 / 0.292 | 0.367 / 0.308 | 0.331 / 0.279 | 428 / 428 | 14 / 14 |
| 12 | 0.199 / 0.166 | 0.173 / 0.139 | 0.339 / 0.295 | 0.366 / 0.316 | 0.316 / 0.277 | 413.5 / 376 | 14 / 11 |
| 13 | 0.192 / 0.163 | 0.165 / 0.150 | 0.332 / 0.307 | 0.366 / 0.334 | 0.305 / 0.283 | 363 / 344 | 14 / 11 |
| 14 | 0.196 / 0.157 | 0.159 / 0.129 | 0.337 / 0.294 | 0.376 / 0.327 | 0.305 / 0.267 | 329.5 / 316 | 14 / 11 |
| 15 | 0.201 / 0.152 | 0.150 / 0.132 | 0.343 / 0.304 | 0.389 / 0.344 | 0.306 / 0.272 | 282 / 309 | 14 / 11 |
| 16 | 0.206 / 0.151 | 0.140 / 0.134 | 0.338 / 0.310 | 0.386 / 0.355 | 0.300 / 0.276 | 293 / 296 | 14 / 11 |
| 17 | 0.205 / 0.148 | 0.138 / 0.116 | 0.346 / 0.313 | 0.404 / 0.363 | 0.302 / 0.274 | 288 / 264 | 14 / 11 |
| 18 | 0.207 / 0.144 | 0.126 / 0.118 | 0.329 / 0.312 | 0.387 / 0.368 | 0.286 / 0.271 | 263 / 255 | 14 / 11 |
| 19 | 0.208 / 0.154 | 0.133 / 0.125 | 0.345 / 0.316 | 0.411 / 0.376 | 0.297 / 0.272 | 230 / 230 | 14 / 11 |
| 20 | 0.202 / 0.160 | 0.144 / 0.123 | 0.358 / 0.327 | 0.432 / 0.394 | 0.306 / 0.279 | 234 / 208.5 | 14 / 11 |
| **21** | 0.202 / 0.157 | 0.129 / 0.125 | 0.355 / 0.328 | 0.432 / 0.399 | 0.301 / 0.279 | 205 / 180 | 14 / 11 |
| 22 | 0.202 / 0.148 | 0.118 / 0.104 | 0.347 / 0.321 | 0.428 / 0.394 | 0.292 / 0.271 | 209.5 / 202.5 | 14 / 11 |
| 23 | 0.193 / 0.155 | 0.139 / 0.106 | 0.371 / 0.325 | 0.461 / 0.403 | 0.310 / 0.272 | 182 / 199 | 14 / 11 |
| 24 | 0.208 / 0.158 | 0.123 / 0.106 | 0.348 / 0.326 | 0.431 / 0.404 | 0.291 / 0.273 | 186 / 184.5 | 7 / 7 |
| 25 | 0.196 / 0.155 | 0.121 / 0.105 | 0.356 / 0.326 | 0.447 / 0.410 | 0.296 / 0.270 | 176 / 183 | 7 / 11 |
| 26 | 0.201 / 0.151 | 0.108 / 0.103 | 0.347 / 0.325 | 0.440 / 0.412 | 0.287 / 0.268 | 172.5 / 180 | 7 / 7 |
| 27 | 0.206 / 0.158 | 0.100 / 0.103 | 0.341 / 0.326 | 0.435 / 0.415 | 0.281 / 0.269 | 162 / 161 | 7 / 7 |
| 28 | 0.199 / 0.152 | 0.108 / 0.104 | 0.357 / 0.327 | 0.459 / 0.419 | 0.292 / 0.268 | 176.5 / 157.5 | 7 / 7 |
| 29 | 0.204 / 0.153 | 0.116 / 0.100 | 0.362 / 0.324 | 0.467 / 0.418 | 0.295 / 0.265 | 150 / 141 | 7 / 7 |
| 30 | 0.205 / 0.152 | 0.116 / 0.101 | 0.366 / 0.334 | 0.475 / 0.435 | 0.297 / 0.272 | 155.5 / 157 | 7 / 7 |

Reading the four-feature curve:

* **ARI** is 0.10–0.19 for every k ≥ 3: it does not rise with k.
* **NMI** settles at 0.31–0.37 from k = 6 on.
* **Homogeneity rises steadily** (0.08 → 0.47) while **completeness stays flat**
  (0.28–0.42). Finer clusters become purer with respect to UBPR groups, but UBPR groups never
  survive intact inside them. Our clusters cut across UBPR's size bands on loan intensity and
  funding.

**At k = 21 (four features): ARI 0.129, NMI 0.355, homogeneity 0.432, completeness 0.301.**

### Result at k = 21 (four features)

Cluster sizes run from 14 to 329 (median 205). The medoid is the bank at each cluster's centre:

| Cluster | Size | Medoid (UBPR group) | Most common UBPR group (share) |
|---|---|---|---|
| 0 | 163 | First Federal Savings Bank of Washington (S104) | C6 (38%) |
| 1 | 295 | Bank of Sun Prairie (C5) | C5 (64%) |
| 2 | 196 | Haskell National Bank (C7) | C7 (41%) |
| 3 | 159 | First Fed Bank (C4) | C4 (38%) |
| 4 | 329 | First National Bank (C3) | C3 (47%) |
| 5 | 137 | Hancock Whitney Bank (C2) | C2 (72%); holds all 27 C1 banks |
| 6 | 329 | Crossbridge Community Bank (S103) | C6 (61%) |
| 7 | 200 | Villa Grove State Bank (C7) | C7 (43%) |
| 8 | 291 | Community Savings Bank (S102) | C5 (76%) |
| 9 | 262 | North Brookfield Savings Bank (C5) | C5 (64%) |
| 10 | 275 | McClain Bank (C6) | C6 (56%) |
| 11 | 143 | North Shore Trust and Savings (S103) | C5 (28%) |
| 12 | 205 | First State Bank of Healy (C6) | C6 (63%) |
| 13 | 247 | Citizens State Bank Norwood Young America (C6) | C6 (68%) |
| 14 | 119 | NATBANK, National Association (C6) | C6 (21%) |
| 15 | 157 | Edison National Bank (C5) | C5 (49%) |
| **16** | **14** | **Merrick Bank (X201): the card cluster** | X201 (50%) |
| 17 | 206 | Citizens First Bank (C5) | C5 (43%) |
| 18 | 26 | BTG Pactual Bank, National Association (C5) | C5 (15%); low deposit and low loan funding |
| 19 | 317 | Pacific Valley Bank (C5) | C5 (70%) |
| 20 | 233 | Pegasus Bank (C4) | C4 (64%) |

**How the two groupings compare:**

* **Where they agree.** UBPR's largest bank groups survive: all of C1 (over $100 billion) and
  88% of C2 sit in cluster 5. All three credit-card groups X201–X203 sit in one cluster.
* **Where they don't.** The middle of the size distribution does not survive. C5, C6, S102
  and S103, which hold 2,664 banks, are each spread across 13–16 clusters, with at most 21%
  in any one.
  * Within a size band, our clusters separate banks by loan intensity (loans/assets from
    0.35 to 0.82 across cluster medians) and by funding (deposits/assets from 0.39 to 0.90).
    UBPR averages these together.
  * Savings banks and de novo banks scatter because nothing in the features encodes charter
    or age, by design.

### The card cluster: where our method and the agencies' agree, and where ours adds banks

One cluster holds **all 10** of UBPR's credit card specialty banks and four more banks, 14 in
all, with **Merrick Bank** as medoid. It is the same 14 banks at k = 7, k = 9 and k = 21: a
stable result, not an artifact of one k.

| Bank | UBPR group | Card loans / loans | Loans / assets | Total assets |
|---|---|---|---|---|
| Credit One Bank NA | X202 | 100% | 87% | $2.0B |
| Comenity Bank | X201 | 100% | 87% | $7.8B |
| Barclays Bank Delaware | X201 | 97.8% | 77% | $47.6B |
| TD Bank USA NA | **C2** | 97.7% | **28%** | $34.6B |
| Comenity Capital Bank | X201 | 96.7% | 86% | $13.6B |
| Synchrony Bank | X201 | 92.5% | 89% | $112.1B |
| Merrick Bank (medoid) | X201 | 70.5% | 96% | $9.3B |
| American Express NB | X201 | 66.7% | 81% | $211.3B |
| TCM Bank NA | X203 | 64.0% | 80% | $0.4B |
| Capital One NA | X201 | 56.3% | 69% | $658.5B |
| Stride Bank NA | X202 | 53.1% | 85% | $4.9B |
| USAA FSB | **S101** | **40.6%** | 42% | $108.0B |
| Varo Bank NA | **C6** | **40.2%** | 25% | $0.4B |
| 1st Financial Bank USA | **C4** | **37.4%** | 71% | $1.4B |

UBPR classes a bank as a credit card specialty bank only if card loans exceed 50% of its
loans **and** its loans plus securitized and sold cards exceed 50% of its assets (Technical
Information, p. 12). The four banks we add miss one of those cut-offs:

* **TD Bank USA.** Card loans are 97.7% of its loans, a card monoline by any measure, but its
  loans are only 28% of assets. It evidently fails UBPR's second test (securitized and sold
  cards are not loaded here), so UBPR places it among $10–100 billion commercial banks (C2).
* **USAA FSB, Varo Bank and 1st Financial Bank USA** hold 37–41% of loans in cards, below
  UBPR's 50% bar. UBPR groups them by size and charter: savings bank S101, commercial C6 and
  commercial C4.

**The two methods agree on every bank UBPR calls a card specialist.** Ours adds banks where
card lending is the dominant business but falls on the wrong side of a fixed cut-off. That is
the purpose of clustering on portfolio concentration rather than applying thresholds.

### The fifth feature: RC-C loan-mix Herfindahl. Tested, not kept.

**The feature.** `loan_mix_hhi` = Σ sᵢ², where sᵢ is each RC-C Part I category's share of
gross loans. It runs from 1/17 (evenly spread) to 1 (a monoline).

**The 16 categories.** They are declared in `schema.fields.LOAN_CATEGORIES`, per form. Each
category carries its RC-C line item and its codes, with the FFIEC CDR XBRL taxonomy (v293,
2025-12-31) and MDRM as sources. They are:

* real estate, five categories: construction and land (1.a), farmland (1.b), 1–4 family (1.c),
  multifamily (1.d) and nonfarm nonresidential (1.e);
* depository institutions (2);
* agricultural (3);
* C&I (4);
* consumer, four categories: credit cards (6.a), other revolving (6.b), auto (6.c) and other
  consumer (6.d);
* foreign governments (7, FFIEC 031 only);
* states and political subdivisions (8);
* other loans (9);
* leases (10).

**Codes by form.** The forms itemize differently. For example, C&I is RCON1766 on the 041 and
051 but RCFD1763 + RCFD1764 on the 031, and depository loans and leases are single totals on
the 041 and 051 but sub-items on the 031. Each category is therefore the declared per-form sum.

**FFIEC 031 real estate.** 29 of the 80 FFIEC 031 filers report only the column A real-estate
total (RCFD1410). For them, real estate is split with the domestic column B sub-items, and
the remainder is a seventeenth category, `re_foreign_offices`, which is positive for 4 banks.
The FFIEC instruction deciding which variant a filer uses was not located.

**Verification.** The categories partition total loans for **every one of the 4,394 filers**:
Σ categories − unearned income (RC-C 11) = total loans (RC-C 12) exactly. The parser enforces
this for every filer.

**Result.** On the identical diagnostics in the table above, the fifth feature **does not
improve separation**:

| Measure | Five beats four at | Mean difference (five − four) |
|---|---|---|
| silhouette | 2 of 29 k | −0.044 |
| ARI | 4 of 29 k | −0.015 |
| NMI | 3 of 29 k | −0.030 |
| homogeneity | 3 of 29 k | −0.034 |
| completeness | 3 of 29 k | −0.029 |

At k = 21 the five-feature run gives ARI 0.125, NMI 0.328, homogeneity 0.399 and completeness
0.279. Its card cluster tightens to 11 banks: the 10 UBPR card banks plus TD Bank USA. It drops
USAA, Varo and 1st Financial, whose card books sit inside more diversified loan mixes.

**The project keeps four features.** The fifth did not earn its place. Its code and verified
fields remain, so the comparison is reproducible (`scripts/peer_diagnostics.py --features five`).

## 10. Quartile position, bootstrap intervals and the materiality gate (M6)

> **Refined by section 11 (M6.1).** "Material" in this section means *statistically significant*. M6.1 makes materiality a conjunction: significant **and** at least half an interquartile range from the peer median. The test, the minimum of 20 and the measured false-positive rate are unchanged.

### The resampling axis

For one metric, one report date and one peer group, the bootstrap resamples the **peer
institutions** with replacement. It never resamples across report dates, across metrics, or
within an institution (`analysis.bootstrap`).

The question is how precisely the peer median is known, given which banks happen to be
peers. The sampling unit is therefore the institution. A test builds a panel where pooling
report dates or metrics moves the interval by more than ten times its own width, and asserts
the institution-axis answer.

**Peers.** An institution's peers are the *other* members of its M5.1 peer group that have a
value for the metric on the date:

* a peer with a null value (not disclosed, zero denominator) is not resampled;
* a NOT_APPLICABLE peer is outside the universe entirely;
* nothing is imputed.

Every result carries its coverage: peers contributing, peers eligible but not contributing,
and peers not eligible.

### The gate: three decisions

* **gap** = the institution's value − the median of its peers' values.
* The bootstrap gives the gap's 95% percentile interval, from 4,000 resamples, with
  inverted-CDF quantiles. "The interval excludes 0" and "the two-sided bootstrap p-value is
  below 0.05" are therefore the same event.

| Decision | When |
|---|---|
| **MATERIAL** | the interval excludes 0: the institution lies outside the interval of the peer median |
| **NOT MATERIAL** | the interval includes 0 |
| **UNDERPOWERED** | fewer than 20 peers contribute; **no interval is produced** |

An underpowered result is never reported as not material. A wide interval would read as "no
gap", and missing data is not evidence of no gap. An institution with no value of its own is
not tested; its null reason is reported instead.

**What "material" means here.** The peer median is known precisely enough to say which side
of it the institution is on. It is a statement about sampling noise in the peer median, not
about economic size.

In a large peer group a modest gap is material. JPMorgan Chase is material on 17 of 19
tested metrics against a peer group of 137 banks whose median bank has $28 billion of
assets. The quartile position and the gap itself carry the "how far"; the gate carries
"is it real".

### Minimum contributing peers: 20

The minimum was set before any real result was seen, by simulation. It is the smallest peer
count at which the 95% percentile-bootstrap interval for a median covered the true median at
least 93% of the time (within 2 points of nominal). The criterion had to hold under normal,
log-normal (σ = 1) and t(3) data, at that count and every larger count tested: 2,000
replications per cell, B = 999.

| Peers | 5 | 6 | 8 | 10 | 12 | 15 | **20** | 25 | 30 | 40 |
|---|---|---|---|---|---|---|---|---|---|---|
| normal | .939 | .940 | .927 | .933 | .933 | .923 | **.938** | .949 | .947 | .949 |
| log-normal | .932 | .921 | .914 | .940 | .939 | .921 | **.938** | .953 | .931 | .951 |
| t(3) | .931 | .934 | .922 | .947 | .939 | .916 | **.944** | .950 | .932 | .944 |

Each cell has a binomial margin of about ±0.011. Coverage at small counts is non-monotone,
because a sample median is discrete, which is why the rule requires every larger count to
pass too. The minimum is not lowered to make more gaps testable.

### False-positive rate, measured

H0 is "the institution equals the peer population median". The rate below is the share of
2,000 runs per cell in which the gate flagged MATERIAL anyway (B = 2,000; 95% Wilson
intervals):

| Peers | normal | log-normal | t(3) |
|---|---|---|---|
| 20 | 0.063 [0.053, 0.075] | 0.052 [0.044, 0.063] | 0.061 [0.052, 0.073] |
| 60 | 0.058 [0.049, 0.069] | 0.055 [0.046, 0.066] | 0.057 [0.048, 0.068] |
| 205 | 0.051 [0.042, 0.062] | 0.047 [0.039, 0.057] | 0.058 [0.049, 0.069] |

**Pooled: 0.056 [0.053, 0.059] over 18,000 runs.** That is slightly above nominal, and
highest at the minimum count (about 0.06), because the percentile bootstrap of a median is
mildly anti-conservative at small n. It is reported, not corrected by widening intervals.

### Multiple comparisons: Benjamini–Hochberg, and the narrative uses it

A scorecard tests up to 20 bank-level metrics for one institution. The two TCCP metrics have
no peers on real data (section 5). At 5%, an unadjusted scorecard reliably shows a spurious
material finding. Benjamini–Hochberg therefore controls the false discovery rate at q = 0.05
**within each institution's scorecard**.

**Both decisions are reported; the narrative uses the BH-adjusted one.** A scorecard is read
as a set ("these are the metrics on which this bank differs"), and false discovery rate is the
error rate that matches that reading. The family is per institution, not per deck: a deck
that compares many banks asks a separate question about each.

BH is applied only to tested metrics. UNDERPOWERED stays underpowered under both decisions.

### What public data can support: the real quarter

*Counts here gate every bank-level metric. Section 12 (M6.2) stops gating descriptors and
restates them: 581 of 45,233 gated pairs underpowered (1.3%).*

This is 2025-12-31, at the M5.1 peer groups (k = 21, smallest group 14).

**Overall, 651 of the 66,748 institution–metric pairs with a value are underpowered: 1.0%.**
The underpowered pairs are concentrated exactly where this project is focused:

| Metric | Pairs with a value | Underpowered |
|---|---|---|
| `interchange_yield` | 25 | **25 (100%)** |
| card interest yield, charge-off rate, delinquency 30–89, nonaccrual + 90 | 698–703 each | 99–100 each (**14%**) |
| `cost_of_funds` | 3,682 | 32 (0.9%) |
| every other bank metric | 4,301–4,303 each | 14 each (0.3%) |

* **All 14 banks in the card cluster are underpowered on every metric.** Each has 13 peers,
  against the minimum of 20.
* **The card specialists cannot be gated against their own structural peers with public
  data.** Capital One, Synchrony, American Express, Barclays and the rest show no gate result
  at all, only their quartile position against 13 peers.
* `interchange_yield` is never testable. Its 25 eligible disclosers are split between the
  card cluster and the megabank cluster, so no peer group reaches 20.
* 28,826 pairs are not tested at all because the institution itself has no value. Card
  metrics for banks without card loans account for most of them.

This is a finding about the data, not a defect to engineer around. Testing the card
specialists would need a larger like-for-like peer set (for example several quarters of the
same banks, which would change the resampling unit and is a separate design decision), or a
lower minimum. The minimum is not lowered.

**Large card issuers, material metrics before and after BH** (20 bank-level metrics each):

| Institution | Peer group | Material (raw) | Material (BH) | Not material | Underpowered |
|---|---|---|---|---|---|
| Synchrony Bank | card cluster, 14 | 0 | 0 | 0 | 20 |
| American Express NB | card cluster, 14 | 0 | 0 | 0 | 20 |
| Capital One NA | card cluster, 14 | 0 | 0 | 0 | 20 |
| JPMorgan Chase Bank NA | cluster 5, 137 | 17 | 17 | 2 | 0 (interchange: no value) |
| Citibank NA | cluster 5, 137 | 16 | 16 | 3 | 1 (interchange) |
| Bank of America NA | cluster 5, 137 | 14 | 14 | 5 | 1 (interchange) |

BH changes none of these decisions. For the three megabanks almost every raw p-value is at
most 0.03, and when most of a family is genuinely significant, BH's step-up threshold rises
with them. Its protection matters for a bank with one or two marginal flags, which is the
spurious single finding it exists to remove.

## 11. Effect size, and a second peer definition for small clusters (M6.1)

*Section 12 (M6.2) removes descriptors from the gate. The counts below include them and are
superseded there.*

Significance against a peer median is uninformative at both ends:

* **in a 14-bank group nothing can be tested;**
* **in a 137-bank group almost everything is "material"**, because the median is estimated
  precisely, not because the gaps are large.

M6.1 fixes what is compared, not the test. The bootstrap, the minimum of 20 contributing
peers and the intervals are unchanged, and quarters are not pooled.

### Effect size, in two forms

Every comparison reports the gap in two forms:

* **in reading units:** basis points for ratios, percentage points for UBPR percentages,
  dollars for amounts reported in thousands;
* **standardized:** the gap divided by the peers' **interquartile range (IQR)**.

Where the peers' IQR is 0 (for example card loans, when most peers hold none), any nonzero
gap is infinitely large relative to the peers' spread, and the standardized gap is ±∞.

### The gate is a conjunction, with four cells

A gap is **material** only when its bootstrap interval excludes 0 (significant) **and**
|gap| / IQR ≥ the floor. Every tested result lands in exactly one cell, and all four are
reported:

| Cell | Meaning |
|---|---|
| SIGNIFICANT_AND_LARGE | material |
| SIGNIFICANT_BUT_SMALL | real but economically trivial; common in large peer groups |
| NOT_SIGNIFICANT | the interval includes 0 |
| UNDERPOWERED | fewer than 20 contributing peers; not tested, never read as "no gap" |

**The floor: 0.5 IQR.** In a symmetric peer distribution the quartiles lie half an IQR from
the median. A gap of at least 0.5 IQR therefore places the institution outside its peers'
middle half: on that metric it is not a typical peer. Results are also reported at 0.25 and
1.0 IQR, and the floor was not tuned to any count of findings.

Benjamini–Hochberg (q = 0.05, per institution scorecard) adjusts the significance half of
the gate. The narrative uses the BH-adjusted cells.

### Megabanks against their medoid cluster (cluster 5: 137 banks, $10 billion to $3.7 trillion)

Material metrics, of 20, at each floor:

| Bank | Significant (M6) | Floor 0.25 | **Floor 0.5** | Floor 1.0 | Significant but small at 0.5 |
|---|---|---|---|---|---|
| JPMorgan Chase Bank NA | 17 | 16 | **12** | 7 | 5 |
| Citibank NA | 16 | 12 | **8** | 5 | 8 |
| Bank of America NA | 14 | 10 | **7** | 4 | 7 |

The counts are identical before and after BH at every floor. Almost every raw p-value is
≤ 0.03, and BH's step-up threshold rises when most of a family is significant.

The conjunction works as intended. At 0.5 IQR it demotes JPMorgan's lower efficiency ratio
(−4.2 pp), cost of funds (−27 bp), card charge-offs (−80 bp) and delinquency (−31 bp) to
*significant but small*.

What remains does not fall to "a handful". Three of JPMorgan's 12 are pure scale:

* total assets, 65 IQRs above the median;
* card loans, 2,701 IQRs above;
* card share, 43 IQRs above.

This says that, on scale, a $3.7 trillion bank is not comparable to a cluster whose median
bank holds $28 billion, so those three findings are about the cluster's breadth as much as
the bank. Read the megabank scorecards for the ratio metrics, and treat the scale rows as
context.

### A second peer definition: nearest neighbours

The **medoid cluster stays the primary peer group**: "your peers are these banks", explained
by a real medoid.

**The nearest-neighbour peer set** (`peers.knn`) lives in the same standardized feature space.
For one institution and one metric it takes the **20 nearest other banks with a value for
that metric**, nearest first, with ties broken by RSSD ID. Banks without a value are skipped
and counted.

Every kNN set carries each member's distance. **Reference scale:** across a sample of 431
banks, the typical bank's 20th-nearest neighbour lies **0.30** away (median); 90% lie within
0.64, and the farthest is 5.14.

### The card specialists, both definitions side by side

**Medoid cluster** (14 banks; each member has 13 peers): **underpowered on all 20 metrics**
for every member.

**kNN** (20 nearest contributors per metric), BH-adjusted cells at floor 0.5:

| Bank | Material | Significant but small | Not significant | Nearest | First outsider (rank, distance) | Last cluster mate (rank, distance) | 20th |
|---|---|---|---|---|---|---|---|
| Synchrony Bank | 10 | 2 | 8 | 1.71 | 14th, 13.63 | 13th, 13.16 | 17.56 |
| American Express NB | 12 | 2 | 6 | 2.44 | 11th, 7.88 | 14th, 8.88 | 12.10 |
| Capital One NA | 3 | 0 | 17 | 2.57 | 6th, 5.83 | 16th, 9.81 | 10.41 |

Synchrony's 20 nearest banks, in order:

1. Its 13 card-cluster mates, at distances 1.71 to 13.16.
2. Seven banks from outside the cluster, at 13.63 to 17.56:
   * First National Bank of Omaha;
   * Lead Bank;
   * Citibank NA;
   * Coastal Community Bank;
   * a "First National Bank";
   * Bankers' Bank of Kansas;
   * First Savings Bank.

For American Express and Capital One the outsiders are interleaved with cluster mates.
Capital One's set includes Citibank (10th) and JPMorgan Chase (15th).

### Reading: testable, not genuinely comparable

The kNN set makes every card specialist testable: no metric is underpowered. It does not
make them comparable.

* **The kNN sets reach very far.** Synchrony's *nearest* bank is about six times as far away
  as the typical bank's 20th neighbour, and its 20th is about 58 times as far.
* **The card cluster is internally heterogeneous.** Synchrony to Varo is 13.2.
* **The outsiders are a mixed bag.** Small banks with some card activity, a bankers' bank,
  and two universal banks.
* **Part of the isolation is the feature space itself.** Card share has a population
  standard deviation of 0.045, so a specialist sits 10–20 standard deviations out on that
  axis alone. But that is the same space in which the clusters were built, and the reference
  scale is measured in it.
* **The result depends on which non-specialists the neighbourhood happens to include.**
  Capital One's neighbourhood includes JPMorgan Chase and Citibank, and it looks ordinary:
  17 of 20 metrics not significant. Synchrony's includes a bankers' bank and small community
  banks, and it looks distinctive on 10.

**Which comparison supports which claim:**

* **Medoid cluster:**
  * supports "your peers are these banks" and quartile positions within that group;
  * for a card specialist it supports **no gap claim at all** (underpowered).
* **kNN:**
  * supports only "relative to the 20 least-dissimilar banks with this metric (named, with
    their distances), the gap is …";
  * for a card specialist that is a statement about the specialist against a mostly-specialist
    neighbourhood padded with whatever lies next nearest.
  * It is not a peer-group finding and is never presented as one.

The two are always reported side by side; one is never substituted for the other.

### Unchanged

* **The false-positive rate stays as measured:** 0.056, 95% interval [0.053, 0.059], slightly
  permissive at the minimum of 20.
* **The underpowered finding stays prominent** (section 10, and the README): 1.0% of pairs
  overall, but 100% for the 14 card specialists and 25 of 25 for `interchange_yield`.

## 12. Descriptors are not gated (M6.2)

**Rule.** A metric declared `higher_is_better = None` is a *descriptor*: it says what kind
of bank this is, not how well it performs. JPMorgan Chase at 65 IQRs above its peer median on
total assets is a statement that it is large, not a finding. Descriptors do not pass through
the significance test or the materiality gate.

The bank-level descriptors are:

* `total_assets`;
* `card_loans`;
* `card_share_of_loans`;
* `deposits_to_assets`;
* `allowance_coverage`: a higher reserve is more conservative, but it also signals higher
  expected losses.

The two TCCP metrics are also descriptors, but they are not in the bank scorecards.

No metric's `higher_is_better` was changed to make this work. None of the five looks
mis-declared: the first four are the structural features the peer groups are built from, and
the direction of `allowance_coverage` is ambiguous for the reason given in its own note.

**What a descriptor gets instead:**

* its value, the peer median, its percentile position (mid-rank, with a bootstrap rank
  interval) and its quartile, with coverage;
* no gap, no standardized gap, no interval, no p-value and no cell.

**How the exclusion stays visible:**

* The scorecard keeps a row for every descriptor, and every significance and cell column in
  that row reads `DESCRIPTOR`. The descriptors are not dropped.
* `GapResult.cell()` and `cell_of()` raise an error for a descriptor rather than return a
  default.
* A descriptor is never `UNDERPOWERED`, because it is never tested. The underpowered census
  lists descriptor pairs with `gated = False`.
* **Descriptors are outside the Benjamini–Hochberg family.** This has a visible side effect.
  The descriptors' p-values are typically among the smallest in a family, and removing small
  p-values lowers the step-up thresholds for the rest. So BH becomes slightly stricter on
  the remaining metrics. That is why Capital One's kNN scorecard loses more than its
  descriptors (below).

### The real quarter, restated

**Underpowered: 581 of 45,233 gated pairs (1.3%).** The other 21,515 pairs are descriptor
pairs and are not gated. Before M6.2 the figure was 651 of 66,748 (1.0%). The 70 pairs that
left are exactly the 5 descriptors of the 14 card-cluster banks. The rate rises because
the denominator shrinks more than the count does.

The concentration is unchanged:

* every gated metric of every card-cluster bank: 15 of 15;
* `interchange_yield`: 25 of 25.

**Megabanks against their medoid cluster** (cluster 5, 137 banks). Material metrics are
significant AND large. The counts are identical before and after BH at every floor. Each
bank has 15 gated metrics, plus 5 descriptors reported descriptively.

| Bank | Significant | Floor 0.25 | **Floor 0.5** | Floor 1.0 | M6.1 at 0.25 / 0.5 / 1.0 |
|---|---|---|---|---|---|
| JPMorgan Chase Bank NA | 12 | 11 | **7** | 2 | 16 / 12 / 7 |
| Citibank NA | 11 | 7 | **4** | 1 | 12 / 8 / 5 |
| Bank of America NA | 10 | 6 | **4** | 1 | 10 / 7 / 4 |

**JPMorgan loses five entries, not three.** The three pure-scale entries go:

* total assets;
* card loans;
* card share.

So do two more descriptors, both of which had been material at every floor:

* deposits / assets, in the 2nd percentile of its peers;
* allowance coverage, in the 90th percentile.

**JPMorgan's seven material metrics at floor 0.5:**

| Metric | Gap | Gap / peer IQR |
|---|---|---|
| net interest margin | −0.42 pp | −0.61 |
| card interest yield | +292 bp | +0.59 |
| noninterest income / average assets | +107 bp | +1.55 |
| total revenue yield | +62 bp | +0.63 |
| provision / average assets | +20 bp | +1.06 |
| assets per employee | +$4.8M | +0.55 |
| return on assets | +24 bp | +0.51 |

At floor 1.0 only two remain: noninterest income and provision.

**Card specialists against kNN peers** (BH-adjusted, floor 0.5). Their medoid cluster leaves
them underpowered on all 15 gated metrics.

| Bank | Material | Significant but small | Not significant | M6.1 material |
|---|---|---|---|---|
| Synchrony Bank | 5 | 2 | 8 | 10 |
| American Express NB | 10 | 1 | 4 | 12 |
| Capital One NA | 1 | 0 | 14 | 3 |

**Capital One:**

* Before BH it has 1 material metric and 3 significant but small.
* After BH it has 1 material metric (return on assets) and 0 significant but small.
* The difference is the stricter BH family described above.

The kNN distances are unchanged: the peer sets do not depend on the gate.

## 13. Decompositions (M7)

### Step 0: the multiple-comparison family is declared

M6.2 showed that Benjamini–Hochberg (BH) is sensitive to the composition of its family.
Dropping five descriptors moved Capital One's kNN scorecard from 3 material metrics to 1,
with no underlying number changing. A correction whose strictness varies with whatever
happens to be computable would let coverage differences masquerade as findings. That matters
for any comparison between groups of banks with different metric coverage, such as
mid-size against large issuers.

**The family**, fixed in code as `analysis.significance.GATED_FAMILY`:

* **Which metrics:** every bank-level dictionary metric with a declared direction
  (`higher_is_better` not None). There are 15:
  * `net_interest_margin`, `card_interest_yield`, `interchange_yield`;
  * `noninterest_income_to_avg_assets`, `total_revenue_yield`;
  * `card_net_chargeoff_rate`, `card_delinquency_30_89`, `card_nonaccrual_and_90_plus`;
  * `provision_to_avg_assets`, `efficiency_ratio`;
  * `noninterest_expense_to_avg_assets`, `salary_expense_to_avg_assets`;
  * `assets_per_employee`, `cost_of_funds`, `return_on_assets`.
* **Over what:** one institution, one period and one peer definition.
* **What is excluded:** a family member that is UNDERPOWERED, or that has no value for the
  institution, is **absent from the set**. It is never counted as a non-rejection.
* **The denominator:** m is the number of family members actually tested. It is reported on
  every row as `bh_family_tested`, so where it differs between institutions it differs
  visibly, and only because of coverage.

**How the code enforces it:**

* `scorecard` always evaluates the whole family and only then selects the rows the caller
  asked for. Requesting fewer metrics cannot change the correction.
* `scorecard_from` refuses a result set that omits a family member, and refuses one that
  tests a metric outside the family.
* `tests/test_bh_family.py` asserts all three: the denominator is the declared family's
  tested count, requesting a subset leaves the adjusted p-values unchanged, and an
  incomplete or widened set is refused.

**Nothing moved.** The megabank and card-specialist tables, rerun after the change, are
byte-identical to M6.2's, including every BH-adjusted p-value. Before this change the family
was the set of metrics *requested*, and every run requested all 20 bank metrics, so the
implicit family and the declared one coincided. They would have diverged the first time
someone requested a subset.

### DuPont: an exact ROA waterfall (`analysis.dupont`)

    ROA = revenue yield − noninterest expense − provision + residual

**The terms:**

* **Read by key, not recomputed.** Every term is a dictionary metric:
  * `total_revenue_yield`;
  * `noninterest_expense_to_avg_assets`;
  * `provision_to_avg_assets`;
  * `return_on_assets`.
* **A common base, checked at import.** All four are annualized flows over RC-K average total
  assets. Additivity only means something over a common denominator.
* **The residual** is what the income statement carries between those lines and net income:
  * income taxes;
  * realized securities gains and losses;
  * discontinued operations;
  * noncontrolling interests.

  None of these is a dictionary metric, so the residual is reported as a single term rather
  than split. Because it is defined as the remainder, the identity holds by construction. The
  checks guard against a term read from the wrong metric, the wrong row or the wrong sign; a
  test flips one sign and confirms the check fails.
* **Incomplete rows.** An institution missing any term has no decomposition, and its row
  carries the missing metric's null reason.

**Exactness:** the terms sum to ROA within 1e-9 on every row, synthetic and real. All 2025-12-31
complete rows pass.

**The gap is against the peers' mean, not their median.** Means are additive and medians are
not, so only a mean gap splits exactly into term contributions. This ROA gap is therefore a
different quantity from M6's gap-to-median, and the two are never mixed:

* contributions sum to the gap within 1e-9;
* peers missing a term are left out of the mean and counted;
* peers are weighted equally by default, and asset weights are an option.

### Oaxaca–Blinder: the efficiency-ratio gap (`analysis.oaxaca`)

Every choice below was fixed on stated grounds before any real decomposition was run.
Alternatives are computed alongside as robustness, never chosen by which gives the cleaner
answer.

**Outcome:** `efficiency_ratio` (UBPR, percent), **in levels, untransformed.**

* The finding is stated in percentage points of the efficiency ratio, and only a levels
  decomposition sums to that gap.
* A log decomposition would split a ratio of geometric means, which is a different quantity.
  It is also undefined for a bank with non-positive revenue.
* The skew is handled by the bootstrap, which assumes no normality.

**Groups:**

| | Definition | 2025-12-31 count |
|---|---|---|
| Card issuer | card loans ≥ $100 million AND ≥ 5% of total loans (the M4.1 interchange floor, `INTERCHANGE_FLOOR`) | 29 |
| **Mid-size issuer (group A)** | issuer with RC-K average assets of $10 billion to under $100 billion (UBPR peer group 2) | **5** |
| **Comparison: large issuer (group B)** | issuer with RC-K average assets of $100 billion and over (UBPR peer group 1) | **10** |

The gap is A − B. Both boundaries were chosen on existing grounds:

* the issuer definition is the project's established test for a material card business;
* the size cut-offs are the regulator's own published peer-group boundaries.

**Consequence: the declared groups cannot be decomposed from one quarter.** Both groups are
below the M6 minimum of 20, so `oaxaca` returns `NoDecomposition`, with no point estimate. A
local-only test pins this. The boundary was not moved to make a decomposition possible.

For information only, not adopted, here is what other boundaries would give on 2025-12-31
(issuers by RC-K average assets):

| Issuer definition | under $1B | $1–10B | $10–100B | $100B and over |
|---|---|---|---|---|
| floor: ≥ $100M and ≥ 5% of loans (declared) | 1 | 13 | 5 | 10 |
| card loans ≥ $100M only | 1 | 14 | 16 | 24 |

Any change to the population or the period (pooling quarters, which earlier milestones ruled
out) is a decision for review, not something to settle here.

**Characteristics: structural composition only.** These are the four M5 clustering features:

* log total assets (scale);
* deposits / assets (funding);
* card share of loans (portfolio);
* loans / assets (portfolio).

No outcome variable is on the right-hand side, the same discipline as the clustering. The
groups are cut on assets, so part of the scale endowment is mechanical. The detailed
endowment by characteristic shows how much.

**Formulation:** twofold, with a **pooled reference**.

* The reference coefficients come from a pooled regression over both groups (Neumark 1988).
  Following Jann (2008), that regression includes a group indicator, so the indicator rather
  than the slopes absorbs the difference in levels between the groups.
* **Why pooled:** neither group is a natural "standard" to price the other's characteristics
  at.
* **Always reported alongside:** the twofold split with group A's coefficients as reference,
  the twofold split with group B's, and the threefold split (endowment, coefficients,
  interaction, B as reference).
* **Which way the reference moves the split is tested, not assumed.** If group A's slope is
  twice B's, the endowment priced at A's coefficients is twice the endowment priced at B's,
  with the pooled result between them. The threefold interaction equals the difference
  between the two.
* **The detailed split covers the endowment only.** A detailed coefficient effect depends on
  where each characteristic's zero is (the intercept identification problem), so it is not
  reported.

**Weighting:** equal weight per institution.

* The question is how a typical mid-size issuer compares. That is the same unit as M6's peer
  comparisons and its bootstrap.
* Asset-weighted least squares (weights = RC-K average assets) asks how the groups compare
  dollar for dollar. It is always reported as the robustness check.
* A test constructs a case where the two weightings give gaps of opposite sign.

**Nulls:** complete cases only.

* An institution missing the outcome, any characteristic, or its average assets leaves the
  regression.
* It is counted by group, with its reason. Nothing is imputed.
* No institution is dropped for any other reason. In particular, none is dropped to improve
  the fit.

**Identity:**

* With an intercept, least squares puts each group's (weighted) mean outcome exactly on its
  fitted line. So the twofold components, the threefold components and the detailed
  endowment each sum to the raw gap of (weighted) means.
* This is asserted within **1e-8 percentage points**, on the point estimate and on every
  bootstrap replicate. The largest error seen is about 1e-11.
* Rank-deficient resamples keep the identity: least squares still satisfies the normal
  equations.

**Uncertainty:** the whole decomposition is bootstrapped.

* Institutions are resampled with replacement within each group: the M6 axis, 4,000
  resamples, seeded.
* Every component gets a 95% percentile interval in percentage points.
* **Shares of the gap are reported only when the gap's own interval excludes 0.** Otherwise a
  share divides by values near 0, and its "interval" (for example −16× to +20×) would be
  noise dressed as a number.
* **A group with fewer than 20 complete institutions yields no decomposition.**

**Constructed-case tests** (tolerance: 5% of the gap; sampling error at 400 banks per group
is about 1%):

* **Mix only:** the coefficients are identical by construction. The endowment carries the
  whole gap, under every reference.
* **The mirror case:** the composition is identical, with independent draws from one
  distribution, and only the coefficients differ. The endowment carries none of it. This is
  what stops the mix-only test passing for the wrong reason.

## 14. Narrative and validator (M8)

A narrative is only as trustworthy as its least-checked number. M8 makes every figure and
every comparison with peers in a narrative carry a citation marker. A harness
(`narrative.validate`) recomputes each cited figure from the pipeline and checks each claim
against the gate. It exits non-zero on any mismatch, any uncited numeral or any claim the
gate does not support, and it lists every failure in one run. Draft generation
(`narrative.draft`) is the easy half and sits behind an interface. This milestone writes no
engagement narrative; M10 generates the narrative that this validates.

### The citation format (`narrative.markers`)

Every marker is written `[display]{kind key=value ...}`. The display is what a reader sees;
the braces hold what a machine needs.

**Figure.** Every key is mandatory, and a figure missing any of them is a **parse error**,
not a pass:

    [+50 bp]{fig metric=return_on_assets rssd=1001 period=2025-12-31
             stat=gap_to_median peers=cluster unit=bp}

* `metric`: a dictionary key.
* `rssd`: the entity.
* `period`: the report date.
* `stat`: which figure: `value`, `peer_median`, `gap_to_median`, `gap_to_median_iqr`,
  `percentile` or `peers_contributing`. The gate's only peer statistic is the median, and
  the stat names it.
* `peers`: `cluster` (medoid cluster) or `knn`. It must be `none` for an institution's own
  value and is forbidden otherwise.
* `unit`: the display unit. It must suit the metric and stat: a gap on a rate is bp or pp,
  never percent.

The display must hold exactly one numeral, and its unit word must agree with `unit`.

**Claim.** A statement about the gate wraps the words that make it, and may contain that
metric's figures:

    [[+50 bp]{fig ...} above the peer median, a material gap]{claim kind=material
        metric=return_on_assets rssd=1001 period=2025-12-31 peers=cluster dir=above}

* Kinds: `material`, `small` (significant but small), `not_significant`, `underpowered` and
  `position` (a quartile).
* `dir` is required for `material` and `small`; `quartile` is required for `position`.
* There is **no floor key and no raw-versus-BH key.** A claim is judged against the gate the
  methodology fixes, BH-adjusted at the 0.5 IQR floor, so a narrative cannot shop for a
  floor.

**Rendered**, the clean fixture's second paragraph reads:

> Return on assets was 1.50%[1]. At +50 bp[2] over the peer median of 1.00%[3], or +1.25
> IQR[4], its return on assets is materially above its peers[5].
>
> [2] return_on_assets, RSSD 1001, 2025-12-31: gap to the peer median, cluster peers [bp]
> [5] material above; return_on_assets, RSSD 1001, 2025-12-31, cluster peers (gate,
> BH-adjusted at the default floor)

### What the validator fails on

* **Unparseable or incomplete markers.**
* **Unknown references:** a metric key not in the dictionary, a metric the pipeline does
  not compute at bank level (TCCP), or an entity or period that is not in the pipeline.
* **Figure mismatches:** each figure is recomputed by metric key through the same scorecard
  code (`compare` and `scorecard_from`, with the declared BH family and seed 20261215). It
  fails if it differs by more than its unit's tolerance. The failure names the figure, the
  cited value and the recomputed value. The narrative's own number is the only thing read
  from it; nothing narrative-side is trusted.
* **Figures the pipeline did not compute:**
  - no value, with its null reason;
  - a gap, median or position for an underpowered comparison;
  - any gap for a descriptor.
* **Uncited numerals:**
  - any digit outside a figure or escape, including inside a claim's own words;
  - any spelled-out number (`zero` to `nineteen`, the tens, `hundred` to `trillion`,
    `dozen`, `twice`, `thrice`, `double`, `triple`, `half`, including `one`);
  - any stray unit word (`percent`, `bp`, `pp`, `basis points`).
  This is the check that catches a writer inventing a number in passing. It is
  deliberately strict: "one of its peers" must be rephrased as "a peer". A test pins the
  number-word list so it cannot be narrowed quietly.
* **Unbound gate language:** words that make a gate claim must sit inside a claim marker.
  - Magnitude words: material, meaningful, significant, substantial, notable, marked,
    considerable.
  - Performance words: outperform, underperform, lag, trail.
  - `gap`, `quartile`, `percentile`, `outlier`.
  - Comparisons followed within three words by a peer noun: above / below / in line with /
    similar to / higher than ... followed by peers / median / cluster / group / benchmark /
    average.

  The lexicon is over-inclusive on purpose. A false positive costs a rephrase; a false
  negative lets an unchecked claim through.
* **Gate contradictions:**
  - the claim's kind differs from the gate's cell, in either direction: understating a
    material gap fails too;
  - `dir` disagrees with the gap's sign;
  - a quartile is wrong;
  - a claim made against kNN peers is checked against the kNN gate.
* **Wording that overstates its kind:**
  - magnitude words outside a material claim;
  - unnegated "significant" in a not-significant claim, or any "significant" in an
    underpowered one;
  - direction or equivalence language ("in line with", "similar to") in a not-significant
    or underpowered claim. Non-significance is not equivalence, and too few peers is not
    "no gap";
  - direction words that contradict `dir`, read through the metric's `higher_is_better`
    ("weaker" on a lower-is-better metric points up).
* **Descriptor claims:** a significance or gap claim about a descriptor, a gap figure for
  it, or performance or magnitude language in its position claim. A descriptor gets
  position only.
* **Escapes that fail their own check.**

### Tolerances, per display unit

Each tolerance is half of the last digit at the precision the generator is told to write.
So a correctly rounded figure always passes, and a figure one displayed digit off always
fails. In rate terms, bp, pp and pct all allow 0.5 bp: writing a gap in percentage points
does not loosen it.

| Unit | Tolerance | Written as | Why |
|---|---|---|---|
| `bp` | 0.5 bp | whole basis points | half a basis point |
| `pp` | 0.005 pp | two decimals | = 0.5 bp |
| `pct` | 0.005 | two decimals of a percent level | = 0.5 bp of a rate |
| `usd_k` | 0.5 | whole $ thousands | half the last digit |
| `usd_mn` | 0.5 | whole $ millions | half the last digit |
| `usd_bn` | 0.005 | two decimals of $ billions | = $5 million |
| `iqr` | 0.005 | two decimals | half the last digit |
| `pctile` | 0.5 | whole percentiles | half the last digit |
| `count` | 0 | integers | counts are exact |

The test asserts the boundary both ways:
- a figure 0.5 bp off passes and 0.51 bp off fails;
- 1 bp off fails at the default tolerance and passes at a 1 bp tolerance, while 1.01 bp
  off then fails;
- the same 1 bp written as 0.51 pp against 0.50 pp fails, and 0.505 pp passes.

### Escapes: the complete list

A numeral that is genuinely not a figure needs an explicit escape. Every escape is printed
in the validator's output. There are four kinds, and each is checked rather than trusted:

| Escape | Example | Checked |
|---|---|---|
| year | `[2025]{lit year}` | four digits, 1900 to 2100 |
| date | `[December 31, 2025]{lit date value=2025-12-31}` | the display parses to `value` |
| RSSD ID | `[852218]{lit rssd}` | the entity exists in the pipeline |
| count of named entities | `[3]{lit count of=852218,476810,480228}` | equals the number of distinct IDs listed, and each exists |

Nothing else can be escaped. Schedule and line numbers, form names (FFIEC 031) and
quarter labels (Q4) have no escape: a narrative must name them in words or leave them
out.

### Generation (`narrative.draft`)

* **Interface.** `DraftModel` is the interface: `complete(system, prompt) -> str`.
  `AnthropicModel` is one implementation, over the Anthropic SDK (an optional extra,
  `pip install -e ".[narrative]"`).
* **Credentials.** They come from the environment, which the SDK resolves. No key is ever
  passed, stored or logged.
* **One model, no fallback.** Drafts come from one configured model, `DRAFT_MODEL`
  (`claude-opus-5-5`), with no fallback model. If it declines, the run fails with the
  model's name and the refusal reason; a response reporting any other model is also a
  failure. A fallback would quietly turn a refusal into a draft from a different model:
  the same failure-into-apparent-success that the no-retry rule forbids.
* **What the generator sees.** It receives a fact sheet: computed results only. Each figure
  is already formatted and wrapped in its marker, alongside the gate cell, coverage, the
  claim marker the gate permits, and a plain statement of what may not be said:
  - nothing called material that the gate did not mark material;
  - only position claims for descriptors;
  - no interchange claim without coverage;
  - no direction for underpowered results.

  It never receives raw panel data.
* **One call, no retry.** `generate_and_validate` makes one call and returns the draft with
  its report, pass or fail. A failing draft is reported, never quietly regenerated: a
  harness that retries until green validates nothing.

### Network discipline

* No test calls a model.
* Generation is tested against stubs and a stubbed Messages-API response
  (`tests/fixtures/drafts/stubbed_response.json`). That response is hand-written in the
  API's shape; no live call was made.
* The validator is tested against committed draft fixtures, on a deterministic synthetic
  pipeline with one result of each gate kind.
* A test asserts that no committed fixture holds an API key. It also checks that the
  detector catches keys planted at runtime, so it cannot pass vacuously.
* CI runs with no network, as before.

## 15. Twelve quarters, and bank-quarter exclusions (M9)

### The backfill

`issuer-benchmark backfill` runs the existing Call Report and UBPR loaders, unchanged, over
2023-03-31 to 2025-12-31. Every declared field was in force for the whole span (RIADJJ33 from
2019, RCONHK16/HK17 from 2017), so there is no period-aware field mapping. No quarter is
missing a declared field. FR Y-9C is never fetched. The 2025-12-31 quarter is cached; for
2025-03-31 a manual file is present but not imported; the other ten quarters have no Y-9C.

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

Interchange (RIADF555) is collected from FFIEC 051 filers in the December report only: about
3,300 to 3,500 of them report it each December, and 1 to 8 in other quarters. Across this span
the interchange series therefore has three annual points (2023, 2024, 2025), not twelve.
FFIEC 031 and 041 filers report it every quarter. Every exhibit that plots interchange says so.

### Exclusions

When one bank's record fails a data-quality check, that bank is dropped from that quarter and
the quarter is kept. The checks are not relaxed, and no value is filled, imputed or corrected.

* The foreign-office rule (section 3) sets a blank foreign-office item on an FFIEC 031 to 0
  only when consolidated loans equal domestic loans and foreign-office deposits are blank or
  0. A blank that fails that test used to stop the whole quarter. It now excludes that
  filer's record.
* The value checks in `validate_bank_quarters` that a single record can fail (a negative value
  where none is allowed, a required field left blank, loans above assets, card loans above
  loans) name the failing rows (`schema.panel.row_failures`). Those rows are dropped, and the
  rest of the quarter must still pass `validate_bank_quarters`, which is unchanged.
* The structural checks (columns, keys, dtypes, form consistency, whole thousands) still fail
  the quarter: they catch parser errors, which dropping rows would hide.
* More than 10 excluded banks in one quarter fails the quarter outright, for the same reason.

The run writes every exclusion to `docs/exclusions.csv`: `rssd_id, report_date,
institution_name, check, reason, failed_values, reviewed, assessment`. A run replaces the rows
for the quarters it loaded and keeps the rest, so the file's row count is the running count.
An exclusion without a written assessment (`sources.exclusions.ASSESSMENTS`) is written as
`reviewed = no` and printed as UNREVIEWED. A test requires every row of the committed file to
be reviewed and listed below.

Running count: **3** bank-quarters.

| RSSD | Period | Bank | Check | Values that failed |
|---|---|---|---|---|
| 694904 | 2023-09-30 | Flagstar Bank, N.A. | foreign-office blank | RCFN3404 blank; RCFD2122 85,920,917; RCON2122 85,920,916; RCFN2200 0 |
| 694904 | 2024-06-30 | Flagstar Bank, N.A. | foreign-office blank | RCFN3404 blank; RCFD2122 82,398,175; RCON2122 82,398,174; RCFN2200 0 |
| 296858 | 2024-09-30 | First National Bank of Lindsay, OK | negative value | RCON3123 (allowance) −7,427 |

**Why Flagstar has two gaps.** Flagstar filed FFIEC 041 at 2023-03-31 and 2023-06-30 and
FFIEC 031 from 2023-09-30, so ten of the twelve quarters are on the 031. In two of those ten,
consolidated loans exceed domestic loans by $1 thousand. In the other eight the two figures
match exactly, and foreign-office deposits are 0 or blank in all ten. This reads as rounding
rather than foreign-office activity. The rule is not changed: it cannot tell a $1 thousand
rounding difference from a $1 thousand foreign loan. The record is excluded rather than
guessed at.

**Lindsay.** The allowance for credit losses is −$7,427 thousand, against +$2,753 thousand
and +$2,768 thousand in the two prior quarters, on about $114 million of assets. A negative
allowance is not a valid balance. The bank files no Call Report after this quarter. A closure
would explain that, but it has not been verified here.

Exhibits draw an excluded bank-quarter as a gap. The rank-migration exhibit does not carry
Flagstar's prior rank across its two missing quarters.

## 16. Exhibits, the workbench and the deck (M9)

### One computation, one renderer

* `exhibits.bundle.build_bundle` runs the existing pipeline unchanged and stores what the
  exhibits show. That covers the metric results, the medoid clusters and kNN sets, each
  selected institution's scorecard against both peer definitions, the peer set behind every
  row, DuPont, Oaxaca, the twelve-quarter ranks, interchange coverage, panel counts and
  exclusions.
* The scorecards come from the same `PipelineContext.scorecard` the M8 validator
  recomputes from.
* `exhibits.render` draws every exhibit as PNG bytes from that bundle. The Streamlit
  workbench and the PowerPoint deck show those bytes and draw nothing themselves.
* Each figure's SHA-256 is printed under it in the app and stored in the slide notes. A test
  compares the app's figures with the deck's, byte for byte.
* Nothing in the renderer, the app or the deck computes a metric, a gate or an interval.

### Gate states are drawn, not inferred

Every gated figure wears one of five states, each with a fill, a texture and a text label,
so colour never carries a state alone:

| State | Drawn as |
|---|---|
| Material | solid blue |
| Significant but small | light blue |
| Not significant | grey |
| Underpowered: not tested | white with a hatch; no interval, no quartile, no gap |
| Descriptor: not gated | hollow diamond; position only, "higher means larger, not better" |

The DuPont residual is not a metric, so it is drawn as "not a metric: not gated". An
underpowered comparison shows the peers' values and the institution's value, names the state
and the number of contributing peers, and draws nothing that reads as a finding.

### The exhibits

* **Peer scorecard.** Every gated metric, then the descriptors below a dashed line. Each row
  shows the value, the peer median, the gap with its interval, the percentile rank with its
  95% bootstrap interval, and the gate state.
* **Quartile position.** One metric: the peers' values, the peer interquartile range and
  median, and the institution's value. The rank interval and the gate state are written
  above it.
* **DuPont waterfall.** The ROA gap to the peer *mean*, split into terms. Each term's bar
  wears its own metric's gate state, and ROA's gate state (against the median) is stated
  beside the chart.
* **Oaxaca split.** On the declared issuer groups there is no decomposition at 2025-12-31 (5
  and 10 institutions against a minimum of 20), and the exhibit says so. When there is a
  decomposition and the gap's interval includes 0, it says that and plots no components.
* **Rank migration.** Twelve quarters of percentile rank against the peer set fixed at the
  target quarter. A missing quarter is a gap with its reason: excluded, not filed, no value,
  or December-only interchange. Nothing is interpolated or carried forward. Flagstar's two
  excluded quarters are gaps. Interchange plots one point a year, and the exhibit says so.
* **Peer grouping.** Every clustered bank by card share of loans and loans/assets, with
  UBPR's card-specialist cut-offs drawn. The card cluster is highlighted, and the banks UBPR
  classifies elsewhere are named. The loans/assets line approximates UBPR's second test,
  which also counts securitized and sold cards; the exhibit says so.
* **Interchange coverage.** Disclosers, eligible non-disclosers and not applicable, per
  medoid cluster at the latest December, with the three Decembers side by side.

Every exhibit prints its period and coverage inside the image.

### The one command

`issuer-benchmark run --institution <RSSD>` does six things in order:

1. Checks for the manual FR Y-9C and NIC relationship files for the target quarter. If
   either is missing it stops before loading anything, lists what it cannot do without them
   and writes nothing.
2. Loads the twelve quarters. Any quarter that fails to load stops the run.
3. Computes the bundle.
4. Writes the deck.
5. Starts the dashboard on 127.0.0.1.
6. Waits until the dashboard answers its health check.

The Y-9C is used for the target quarter only. The rank migration needs only bank-level data.

### Tests and the network

The exhibit tests run on a synthetic twelve-quarter panel with a seven-bank card cluster, so
every gated metric against that cluster is underpowered. Two tests may connect to 127.0.0.1
and nothing else (`@pytest.mark.loopback_only`):

* the test that starts the dashboard;
* the app test, because on Windows asyncio's internal pipe uses a loopback socket.

In CI the namespace brings up the loopback interface only, and `offline-checks.sh` first
proves that no other host is reachable and no other interface is up.
