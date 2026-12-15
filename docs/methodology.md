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
