<!-- GENERATED FILE: do not edit by hand. -->
<!-- Regenerate with: issuer-benchmark docs -->

# Metric dictionary

22 metrics, generated from `issuer_benchmark.metrics.dictionary`. Source fields are declared in `issuer_benchmark.schema.fields`.

Formulas use source-field identifiers. Call Report income items are calendar year-to-date; `FLOW_ANNUALIZED` metrics scale the YTD flow by 4/q (q = quarter of the report date) before dividing.

## Summary

| Key | Label | Family | Source | Unit | Higher is better |
|---|---|---|---|---|---|
| `total_assets` | Total assets ($000) | SCALE_MIX | CALL_REPORT | USD_THOUSANDS | n/a |
| `card_loans` | Credit card loans ($000) | SCALE_MIX | CALL_REPORT | USD_THOUSANDS | n/a |
| `card_share_of_loans` | Card loans / total loans | SCALE_MIX | CALL_REPORT | RATIO | n/a |
| `deposits_to_assets` | Deposits / total assets | SCALE_MIX | CALL_REPORT | RATIO | n/a |
| `net_interest_margin` | Net interest margin (%) | REVENUE | UBPR | PERCENT | yes |
| `card_interest_yield` | Card interest yield | REVENUE | CALL_REPORT | RATIO | yes |
| `interchange_yield` | Bank card + credit card interchange / avg card loans | REVENUE | CALL_REPORT | RATIO | yes |
| `noninterest_income_to_avg_assets` | Noninterest income / avg assets | REVENUE | CALL_REPORT | RATIO | yes |
| `total_revenue_yield` | Total revenue / avg assets | REVENUE | CALL_REPORT | RATIO | yes |
| `card_net_chargeoff_rate` | Card net charge-off rate | CREDIT | CALL_REPORT | RATIO | no |
| `card_delinquency_30_89` | Card loans 30-89 days past due | CREDIT | CALL_REPORT | RATIO | no |
| `card_nonaccrual_and_90_plus` | Card loans 90+ days past due or nonaccrual | CREDIT | CALL_REPORT | RATIO | no |
| `allowance_coverage` | Allowance / total loans | CREDIT | CALL_REPORT | RATIO | n/a |
| `provision_to_avg_assets` | Provision / avg assets | CREDIT | CALL_REPORT | RATIO | no |
| `efficiency_ratio` | Efficiency ratio (%) | EFFICIENCY | UBPR | PERCENT | no |
| `noninterest_expense_to_avg_assets` | Noninterest expense / avg assets | EFFICIENCY | CALL_REPORT | RATIO | no |
| `salary_expense_to_avg_assets` | Salaries and benefits / avg assets | EFFICIENCY | CALL_REPORT | RATIO | no |
| `assets_per_employee` | Assets per FTE employee ($000) | EFFICIENCY | CALL_REPORT | USD_THOUSANDS | yes |
| `cost_of_funds` | Cost of funds | FUNDING_PROFIT | CALL_REPORT | RATIO | no |
| `return_on_assets` | Return on assets | FUNDING_PROFIT | CALL_REPORT | RATIO | yes |
| `median_purchase_apr` | Median purchase APR (%) | PRICING | TCCP | PERCENT | n/a |
| `annual_fee_prevalence` | Share of products with an annual fee | PRICING | TCCP | RATIO | n/a |

## SCALE_MIX: Scale and mix

### `total_assets`

**Total assets ($000)**

- Formula: `cr_total_assets`
- Source fields: `cr_total_assets`
- Source: CALL_REPORT
- Unit: USD_THOUSANDS
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: not meaningful
- Eligibility: all institutions

Size, not performance: direction is not meaningful.

### `card_loans`

**Credit card loans ($000)**

- Formula: `cr_card_loans`
- Source fields: `cr_card_loans`
- Source: CALL_REPORT
- Unit: USD_THOUSANDS
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: not meaningful
- Eligibility: all institutions

Consumer credit card loans outstanding (RC-C Part I item 6.a). Consolidated (RCFD) for FFIEC 031 filers, RCON for 041. Excludes business cards and card-related loans secured by real estate, which RC-C reports elsewhere.

### `card_share_of_loans`

**Card loans / total loans**

- Formula: `cr_card_loans / cr_total_loans_and_leases`
- Source fields: `cr_card_loans`, `cr_total_loans_and_leases`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: not meaningful
- Eligibility: all institutions

Business-mix descriptor: how card-concentrated the loan book is.

### `deposits_to_assets`

**Deposits / total assets**

- Formula: `(cr_deposits_domestic + cr_deposits_foreign) / cr_total_assets`
- Source fields: `cr_deposits_domestic`, `cr_deposits_foreign`, `cr_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: not meaningful
- Eligibility: all institutions

Funding-mix descriptor. cr_deposits_foreign is reported on FFIEC 031 only; treat as 0 for 041 filers, where RCON2200 is already total deposits.

## REVENUE: Revenue

### `net_interest_margin`

**Net interest margin (%)**

- Formula: `ubpr_net_interest_margin`
- Source fields: `ubpr_net_interest_margin`
- Source: UBPR
- Unit: PERCENT
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: True
- Eligibility: all institutions

Taken from the UBPR as published (UBPRE018, Net Interest Income (TE) as a percent of Average Earning Assets); do not rederive from Call Report items. Tax-equivalent and annualized by FFIEC (PCTOFANN).

### `card_interest_yield`

**Card interest yield**

- Formula: `cr_interest_income_card_loans / cr_avg_card_loans`
- Source fields: `cr_interest_income_card_loans`, `cr_avg_card_loans`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: True
- Eligibility: all institutions

Numerator includes interest, fees and similar charges on card loans. Both numerator (RIAD B485) and denominator (RCON B561) are domestic-offices measures, so the scopes match within this ratio. Numerator is YTD; denominator is the current-quarter average. On the FFIEC 031 this domestic-offices card interest does not match the consolidated card loans (RCFD B538) used by other card metrics: FFIEC 031 scope (a limitation to report, not to correct): on the 031 the average card balance cr_avg_card_loans (RC-K, RCONB561) and card interest income cr_interest_income_card_loans (RI 1.a.(1)(d)(1), under 'loans in domestic offices') cover domestic offices only, while cr_card_loans (RCFDB538), the card past-due lines (RCFD), charge-offs and recoveries (RI-B Part I 5.a) and interchange (RI-E 1.f) cover the consolidated bank. All 80 FFIEC 031 filers report on this basis; the gap matters only where card loans sit in foreign offices: at 2025-12-31, 4 of the 80, material at two (Capital One NA 3.0% and Citibank NA 3.7% of card loans; JPMorgan Chase Bank 0.1%, U.S. Bank $45 thousand). 

### `interchange_yield`

**Bank card + credit card interchange / avg card loans**

- Formula: `cr_interchange_fees / cr_avg_card_loans`
- Source fields: `cr_interchange_fees`, `cr_avg_card_loans`, `cr_other_noninterest_income`, `cr_card_loans`, `cr_total_loans_and_leases`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: THRESHOLD_GATED
- Higher is better: True
- Eligibility: Applicable only when on FFIEC 031 and FFIEC 041 and FFIEC 051: cr_avg_card_loans is greater than $0 [>], tested on the same report's amounts (calendar year-to-date for income items) AND on FFIEC 031 and FFIEC 041 and FFIEC 051: cr_card_loans is at least $100,000,000 ($100 million) [>=], tested on the same report's amounts (calendar year-to-date for income items) AND on FFIEC 031 and FFIEC 041 and FFIEC 051: cr_card_loans is at least 5 percent of cr_total_loans_and_leases [>=], tested on the same report's amounts (calendar year-to-date for income items).

Disclosure rule (THRESHOLD_GATED): interchange is not a Call Report line item. It is folded into Schedule RI item 5.l 'Other noninterest income' (cr_other_noninterest_income, RIAD B497) and is itemized separately in Schedule RI-E item 1.f (cr_interchange_fees, RIAD F555) only under its availability rule, rendered here from the structured rule in schema.fields: Reported only when BOTH (1) on FFIEC 031 and FFIEC 041 and FFIEC 051: abs(cr_interchange_fees) is greater than $100,000 [>], tested on the same report's amounts (calendar year-to-date for income items) AND (2) on FFIEC 031 and FFIEC 041 and FFIEC 051: abs(cr_interchange_fees) is greater than 7 percent of cr_other_noninterest_income [>], tested on the same report's amounts (calendar year-to-date for income items). Source: FFIEC 031/041 and FFIEC 051 Schedule RI-E instructions, item 1. If either condition fails the bank need not report F555, so a blank F555 means 'not disclosed' and must never be read as zero. Net losses: where a component is a net loss, the threshold is tested on its absolute value and the disclosed amount is reported with a minus sign. The M3 disclosure layer must therefore not assume a disclosed interchange figure is positive, and must apply the threshold to abs(F555). Availability handling: when cr_interchange_fees is not disclosed, interchange_yield evaluates to null; it is never computed with F555 treated as zero. Verified against the FFIEC Call Report instructions for Schedule RI-E, item 1 (FFIEC 031/041, revision 6-18, as hosted by the FDIC at https://www.fdic.gov/resources/bankers/call-reports/crinst-031-041/2024/031-041-324-ri-e.pdf). The MDRM description of B497 carries a superseded 1-percent-of-revenue threshold, which must not be used. The gating logic is implemented in M3, which must read this rule from here rather than restating it. Numerator scope (a limitation to report, not to correct): F555 is 'Bank card and credit card interchange fees', so it includes debit (bank card) interchange as well as credit card interchange, while the denominator is credit card loans only. The ratio is therefore upward-biased for institutions whose debit franchise is large relative to their card book, and the bias grows as card share falls. F555 is also a consolidated YTD flow divided by a domestic-offices average balance. F555 is a net line (a limitation of the source, reported not corrected): it can carry contra items such as rewards costs, so its sign and scale differ by issuer. Three large card issuers in the same quarter (2025-12-31) show it: Citibank NA -1.0%, Goldman Sachs Bank USA -2.3% and American Express NB +21% of average card loans; JPMorgan Chase Bank reports 0 on a $216 billion card book (a stored 0 is treated as 'not itemized'). Negative values are real reported net losses and stay in: they are never filtered, winsorized or replaced by absolute values. FFIEC 031 scope (a limitation to report, not to correct): on the 031 the average card balance cr_avg_card_loans (RC-K, RCONB561) and card interest income cr_interest_income_card_loans (RI 1.a.(1)(d)(1), under 'loans in domestic offices') cover domestic offices only, while cr_card_loans (RCFDB538), the card past-due lines (RCFD), charge-offs and recoveries (RI-B Part I 5.a) and interchange (RI-E 1.f) cover the consolidated bank. All 80 FFIEC 031 filers report on this basis; the gap matters only where card loans sit in foreign offices: at 2025-12-31, 4 of the 80, material at two (Capital One NA 3.0% and Citibank NA 3.7% of card loans; JPMorgan Chase Bank 0.1%, U.S. Bank $45 thousand). Eligibility (materiality floor, parameters in INTERCHANGE_FLOOR): Applicable only when on FFIEC 031 and FFIEC 041 and FFIEC 051: cr_avg_card_loans is greater than $0 [>], tested on the same report's amounts (calendar year-to-date for income items) AND on FFIEC 031 and FFIEC 041 and FFIEC 051: cr_card_loans is at least $100,000,000 ($100 million) [>=], tested on the same report's amounts (calendar year-to-date for income items) AND on FFIEC 031 and FFIEC 041 and FFIEC 051: cr_card_loans is at least 5 percent of cr_total_loans_and_leases [>=], tested on the same report's amounts (calendar year-to-date for income items). Elsewhere the metric is NOT_APPLICABLE (not a non-discloser) and is excluded from coverage's eligible count. The floor is applied through the eligibility conditions, never in the formula.

### `noninterest_income_to_avg_assets`

**Noninterest income / avg assets**

- Formula: `cr_total_noninterest_income / cr_avg_total_assets`
- Source fields: `cr_total_noninterest_income`, `cr_avg_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: True
- Eligibility: all institutions

Total noninterest income (RI 5.m), annualized, over RC-K average total assets.

### `total_revenue_yield`

**Total revenue / avg assets**

- Formula: `(cr_net_interest_income + cr_total_noninterest_income) / cr_avg_total_assets`
- Source fields: `cr_net_interest_income`, `cr_total_noninterest_income`, `cr_avg_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: True
- Eligibility: all institutions

Net interest income is not tax-equivalent here, unlike the UBPR NIM.

## CREDIT: Credit

### `card_net_chargeoff_rate`

**Card net charge-off rate**

- Formula: `(cr_card_chargeoffs - cr_card_recoveries) / cr_avg_card_loans`
- Source fields: `cr_card_chargeoffs`, `cr_card_recoveries`, `cr_avg_card_loans`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: False
- Eligibility: all institutions

Charge-offs net of recoveries, annualized. RI-B charge-offs and recoveries are consolidated, while RC-K B561 is a domestic-offices average: for FFIEC 031 filers with foreign card portfolios the numerator scope is wider than the denominator. FFIEC 031 scope (a limitation to report, not to correct): on the 031 the average card balance cr_avg_card_loans (RC-K, RCONB561) and card interest income cr_interest_income_card_loans (RI 1.a.(1)(d)(1), under 'loans in domestic offices') cover domestic offices only, while cr_card_loans (RCFDB538), the card past-due lines (RCFD), charge-offs and recoveries (RI-B Part I 5.a) and interchange (RI-E 1.f) cover the consolidated bank. All 80 FFIEC 031 filers report on this basis; the gap matters only where card loans sit in foreign offices: at 2025-12-31, 4 of the 80, material at two (Capital One NA 3.0% and Citibank NA 3.7% of card loans; JPMorgan Chase Bank 0.1%, U.S. Bank $45 thousand). 

### `card_delinquency_30_89`

**Card loans 30-89 days past due**

- Formula: `cr_card_pd_30_89 / cr_card_loans`
- Source fields: `cr_card_pd_30_89`, `cr_card_loans`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: False
- Eligibility: all institutions

Early-stage delinquency, still accruing, as of the report date.

### `card_nonaccrual_and_90_plus`

**Card loans 90+ days past due or nonaccrual**

- Formula: `(cr_card_pd_90_plus + cr_card_nonaccrual) / cr_card_loans`
- Source fields: `cr_card_pd_90_plus`, `cr_card_nonaccrual`, `cr_card_loans`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: False
- Eligibility: all institutions

Late-stage delinquency. Card loans are commonly kept accruing until charge-off, so the 90+ still-accruing column usually dominates the nonaccrual column.

### `allowance_coverage`

**Allowance / total loans**

- Formula: `cr_allowance_loans_leases / cr_total_loans_and_leases`
- Source fields: `cr_allowance_loans_leases`, `cr_total_loans_and_leases`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: not meaningful
- Eligibility: all institutions

Allowance for credit losses on loans and leases (CECL). Direction is ambiguous: a higher reserve is more conservative but also signals higher expected losses. Denominator includes loans held for sale, which carry no allowance.

### `provision_to_avg_assets`

**Provision / avg assets**

- Formula: `cr_provisions_for_credit_losses / cr_avg_total_assets`
- Source fields: `cr_provisions_for_credit_losses`, `cr_avg_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: False
- Eligibility: all institutions

Provisions for credit losses on all in-scope financial assets (RI 4, RIAD JJ33), not loans only. JJ33 begins 2019-03-31; earlier history uses RIAD4230.

## EFFICIENCY: Efficiency

### `efficiency_ratio`

**Efficiency ratio (%)**

- Formula: `ubpr_efficiency_ratio`
- Source fields: `ubpr_efficiency_ratio`
- Source: UBPR
- Unit: PERCENT
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: False
- Eligibility: all institutions

Taken from the UBPR as published (UBPRE088); do not rederive. FFIEC computes it as PCTOF of two YTD flows (overhead over NII(TE) + noninterest income), so it is not explicitly annualized: the period length cancels and the value is directly comparable with the annualized metrics.

### `noninterest_expense_to_avg_assets`

**Noninterest expense / avg assets**

- Formula: `cr_total_noninterest_expense / cr_avg_total_assets`
- Source fields: `cr_total_noninterest_expense`, `cr_avg_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: False
- Eligibility: all institutions

Total noninterest expense (RI 7.e), annualized, over RC-K average total assets.

### `salary_expense_to_avg_assets`

**Salaries and benefits / avg assets**

- Formula: `cr_salaries_and_benefits / cr_avg_total_assets`
- Source fields: `cr_salaries_and_benefits`, `cr_avg_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: False
- Eligibility: all institutions

Salaries and employee benefits (RI 7.a), annualized.

### `assets_per_employee`

**Assets per FTE employee ($000)**

- Formula: `cr_total_assets / cr_fte_employees`
- Source fields: `cr_total_assets`, `cr_fte_employees`
- Source: CALL_REPORT
- Unit: USD_THOUSANDS
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: True
- Eligibility: all institutions

USD thousands of total assets per full-time-equivalent employee at period end. The UBPR's own 'Assets Per Employee' (UBPRE090) is in $ millions; do not mix the two.

## FUNDING_PROFIT: Funding and profitability

### `cost_of_funds`

**Cost of funds**

- Formula: `cr_total_interest_expense / (cr_avg_ib_transaction_accounts + cr_avg_savings_deposits + cr_avg_time_deposits_le_250k + cr_avg_time_deposits_gt_250k + cr_avg_ib_deposits_foreign + cr_avg_fed_funds_purchased_repos + cr_avg_other_borrowed_money)`
- Source fields: `cr_total_interest_expense`, `cr_avg_ib_transaction_accounts`, `cr_avg_savings_deposits`, `cr_avg_time_deposits_le_250k`, `cr_avg_time_deposits_gt_250k`, `cr_avg_ib_deposits_foreign`, `cr_avg_fed_funds_purchased_repos`, `cr_avg_other_borrowed_money`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: CONDITIONAL
- Higher is better: False
- Eligibility: all institutions

Average interest-bearing liabilities = the RC-K quarterly averages of interest-bearing deposits and borrowings. RC-K has no average for subordinated notes or trading liabilities, whose interest is nonetheless in total interest expense, so the ratio is slightly overstated for issuers with material sub debt. cr_avg_ib_deposits_foreign is structurally 0 for FFIEC 041 filers (no foreign offices); that is a true zero, not a missing value. HK16/HK17 begin 2017-03-31. Availability (CONDITIONAL): cr_avg_other_borrowed_money is subject to a size test that is NOT a current-quarter assets test. Rendered from its structured rule: Reported only when on FFIEC 041 and FFIEC 051: cr_total_assets is at least $100,000,000 ($100 million) [>=], tested on the June 30 report of the previous calendar year; reporting begins with the March 31 report and, once begun, continues until the condition fails for 4 consecutive quarter-ends. Always reported on FFIEC 031. Source: FFIEC 031/041 and FFIEC 051 General Instructions, Shifts in Reporting Status. Where a required denominator component is unavailable because the institution falls below a reporting threshold, cost_of_funds evaluates to null. It is never computed over a partial denominator: silently dropping a term shrinks the denominator, inflates the ratio, and produces a number that looks fine.

### `return_on_assets`

**Return on assets**

- Formula: `cr_net_income / cr_avg_total_assets`
- Source fields: `cr_net_income`, `cr_avg_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: True
- Eligibility: all institutions

Net income attributable to the bank (RI 14), annualized, over RC-K avg assets.

## PRICING: Pricing

### `median_purchase_apr`

**Median purchase APR (%)**

- Formula: `100 * median(tccp_purchase_apr_median)`
- Source fields: `tccp_purchase_apr_median`, `tccp_institution_name`, `tccp_product_name`, `tccp_report_date`
- Source: TCCP
- Unit: PERCENT
- Periodicity: POINT_IN_TIME
- Disclosure: SURVEY_OPTIONAL
- Higher is better: not meaningful
- Eligibility: all institutions

Survey formula: evaluated over the issuer's product rows (tccp_product_name) and aggregated per (RSSD ID, tccp_report_date), the RSSD ID coming from the reviewed crosswalk data/reference/tccp_crosswalk.csv (confirmed rows only; names are never matched); median() and mean() ignore products whose value is missing or a declared sentinel. A bank no confirmed crosswalk row reaches is NOT_SURVEYED. Median across the issuer's surveyed products of each product's 'Purchase APR median' value. What that CFPB column measures is UNVERIFIED (leading hypothesis: the APR offered to a median credit-score tier, not a statistical median); see the tccp_purchase_apr_median TODOs. M4 resolves it against the real workbook. Products with no purchase APR (blank) are excluded. Values are decimal fractions (e.g. 0.2524). 999 is CFPB's 'not offered to this credit tier' sentinel; it appears in the release file as 9.99 and must be scrubbed to missing before the median, never averaged or medianed. Direction is not meaningful for a benchmark of issuers. Coverage is whatever the CFPB survey panel contains (the 25 largest issuers plus a sample), so an issuer may be absent from a release.

### `annual_fee_prevalence`

**Share of products with an annual fee**

- Formula: `mean(contains(tccp_periodic_fee_type, 'Annual'))`
- Source fields: `tccp_periodic_fee_type`, `tccp_annual_fee`, `tccp_institution_name`, `tccp_product_name`, `tccp_report_date`
- Source: TCCP
- Unit: RATIO
- Periodicity: POINT_IN_TIME
- Disclosure: SURVEY_OPTIONAL
- Higher is better: not meaningful
- Eligibility: all institutions

Survey formula: evaluated over the issuer's product rows (tccp_product_name) and aggregated per (RSSD ID, tccp_report_date), the RSSD ID coming from the reviewed crosswalk data/reference/tccp_crosswalk.csv (confirmed rows only; names are never matched); median() and mean() ignore products whose value is missing or a declared sentinel. A bank no confirmed crosswalk row reaches is NOT_SURVEYED. TCCP has no yes/no annual-fee flag. A product carries an annual fee when 'Periodic Fee Type' includes 'Annual'; a populated 'Annual Fee' amount is the cross-check. contains() of a blank 'Periodic Fee Type' is false: in TCCP a blank means no periodic fee is charged (assumption, to be confirmed in M4 against the real workbook). Direction is not meaningful. Coverage as for median_purchase_apr.

## Source fields

Identity = code/column and meaning confirmed against the agency dictionary. Line = printed line-item number confirmed.

| Identifier | Source | Schedule / table | Line item | Codes | Identity | Line |
|---|---|---|---|---|---|---|
| `cr_total_assets` | CALL_REPORT | Schedule RC | item 12 | `RCFD2170`, `RCON2170` | verified | verified |
| `cr_total_loans_and_leases` | CALL_REPORT | Schedule RC-C Part I | item 12 (031: column A consolidated, column B domestic; 041: column B; 051: column A) | `RCFD2122`, `RCON2122` | verified | verified |
| `cr_card_loans` | CALL_REPORT | Schedule RC-C Part I | item 6.a | `RCFDB538`, `RCONB538` | verified | verified |
| `cr_deposits_domestic` | CALL_REPORT | Schedule RC | item 13.a | `RCON2200` | verified | verified |
| `cr_deposits_foreign` | CALL_REPORT | Schedule RC | item 13.b | `RCFN2200` | verified | verified |
| `cr_allowance_loans_leases` | CALL_REPORT | Schedule RC | item 4.c | `RCFD3123`, `RCON3123` | verified | verified |
| `cr_card_pd_30_89` | CALL_REPORT | Schedule RC-N | item 5.a, column A | `RCFDB575`, `RCONB575` | verified | verified |
| `cr_card_pd_90_plus` | CALL_REPORT | Schedule RC-N | item 5.a, column B | `RCFDB576`, `RCONB576` | verified | verified |
| `cr_card_nonaccrual` | CALL_REPORT | Schedule RC-N | item 5.a, column C | `RCFDB577`, `RCONB577` | verified | verified |
| `cr_avg_total_assets` | CALL_REPORT | Schedule RC-K | item 9 | `RCFD3368`, `RCON3368` | verified | verified |
| `cr_avg_card_loans` | CALL_REPORT | Schedule RC-K | FFIEC 041 and 051 item 6.d.(1); FFIEC 031 item 6.a.(5)(a) | `RCONB561` | verified | verified |
| `cr_avg_ib_transaction_accounts` | CALL_REPORT | Schedule RC-K | item 10 | `RCON3485` | verified | verified |
| `cr_avg_savings_deposits` | CALL_REPORT | Schedule RC-K | item 11.a | `RCONB563` | verified | verified |
| `cr_avg_time_deposits_le_250k` | CALL_REPORT | Schedule RC-K | item 11.b | `RCONHK16` | verified | verified |
| `cr_avg_time_deposits_gt_250k` | CALL_REPORT | Schedule RC-K | item 11.c | `RCONHK17` | verified | verified |
| `cr_avg_ib_deposits_foreign` | CALL_REPORT | Schedule RC-K | FFIEC 031 item 12 (not on FFIEC 041 or 051) | `RCFN3404` | verified | verified |
| `cr_avg_fed_funds_purchased_repos` | CALL_REPORT | Schedule RC-K | FFIEC 041 and 051 item 12; FFIEC 031 item 13 | `RCFD3353`, `RCON3353` | verified | verified |
| `cr_avg_other_borrowed_money` | CALL_REPORT | Schedule RC-K | FFIEC 041 and 051 item 13; FFIEC 031 item 14 | `RCFD3355`, `RCON3355` | verified | verified |
| `cr_interest_income_card_loans` | CALL_REPORT | Schedule RI | FFIEC 041 and 051 item 1.a.(3)(a); FFIEC 031 item 1.a.(1)(d)(1) | `RIADB485` | verified | verified |
| `cr_total_interest_expense` | CALL_REPORT | Schedule RI | item 2.e | `RIAD4073` | verified | verified |
| `cr_net_interest_income` | CALL_REPORT | Schedule RI | item 3 | `RIAD4074` | verified | verified |
| `cr_provisions_for_credit_losses` | CALL_REPORT | Schedule RI | item 4 | `RIADJJ33` | verified | verified |
| `cr_other_noninterest_income` | CALL_REPORT | Schedule RI | item 5.l | `RIADB497` | verified | verified |
| `cr_total_noninterest_income` | CALL_REPORT | Schedule RI | item 5.m | `RIAD4079` | verified | verified |
| `cr_salaries_and_benefits` | CALL_REPORT | Schedule RI | item 7.a | `RIAD4135` | verified | verified |
| `cr_total_noninterest_expense` | CALL_REPORT | Schedule RI | item 7.e | `RIAD4093` | verified | verified |
| `cr_net_income` | CALL_REPORT | Schedule RI | item 14 | `RIAD4340` | verified | verified |
| `cr_fte_employees` | CALL_REPORT | Schedule RI Memoranda | Memorandum item 5 | `RIAD4150` | verified | verified |
| `cr_card_chargeoffs` | CALL_REPORT | Schedule RI-B Part I | item 5.a (credit cards), column A | `RIADB514` | verified | verified |
| `cr_card_recoveries` | CALL_REPORT | Schedule RI-B Part I | item 5.a (credit cards), column B | `RIADB515` | verified | verified |
| `cr_interchange_fees` | CALL_REPORT | Schedule RI-E | item 1.f, 'Bank card and credit card interchange fees' | `RIADF555` | verified | verified |
| `ubpr_net_interest_margin` | UBPR | UBPR User's Guide, Summary Ratios--Page 1 | line 21 'Net Int Inc-TE to Avg Earn Assets' | `UBPRE018` | verified | verified |
| `ubpr_efficiency_ratio` | UBPR | UBPR User's Guide, Noninterest Income and Expenses--Page 3 | line 32 'Efficiency Ratio' | `UBPRE088` | verified | verified |
| `tccp_institution_name` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Institution Name' | `Institution Name` | verified | verified |
| `tccp_product_name` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Product Name' | `Product Name` | verified | verified |
| `tccp_report_date` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Report Date' | `Report Date` | verified | verified |
| `tccp_purchase_apr_median` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Purchase APR median' | `Purchase APR median` | **UNVERIFIED** | verified |
| `tccp_periodic_fee_type` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Periodic Fee Type' | `Periodic Fee Type` | verified | verified |
| `tccp_annual_fee` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Annual Fee' | `Annual Fee` | verified | verified |

## Conditional availability

These fields are reported only when the condition holds. A missing value means 'not reported', never zero. Any metric using one evaluates to null when it is unavailable, never to a partial computation.

- `cr_avg_other_borrowed_money` (used by `cost_of_funds`): Reported only when on FFIEC 041 and FFIEC 051: cr_total_assets is at least $100,000,000 ($100 million) [>=], tested on the June 30 report of the previous calendar year; reporting begins with the March 31 report and, once begun, continues until the condition fails for 4 consecutive quarter-ends. Always reported on FFIEC 031. Source: FFIEC 031/041 and FFIEC 051 General Instructions, Shifts in Reporting Status.
- `cr_interchange_fees` (used by `interchange_yield`): Reported only when BOTH (1) on FFIEC 031 and FFIEC 041 and FFIEC 051: abs(cr_interchange_fees) is greater than $100,000 [>], tested on the same report's amounts (calendar year-to-date for income items) AND (2) on FFIEC 031 and FFIEC 041 and FFIEC 051: abs(cr_interchange_fees) is greater than 7 percent of cr_other_noninterest_income [>], tested on the same report's amounts (calendar year-to-date for income items). Source: FFIEC 031/041 and FFIEC 051 Schedule RI-E instructions, item 1.

## Open verification TODOs

- `tccp_purchase_apr_median`: TODO 1 (meaning, still undocumented by CFPB): what 'Purchase APR median' is a median OF. Resolved in M4 against the 2025-12-31 workbook: it is NOT computed from the four credit-score tier columns. It is present for all 229 products whose APR does not vary by credit tier, which have no tier APRs at all; among tiered products it equals the median of the tier APRs in only 107 of 370. It lies within the product's own [min, max] in all 599 rows without a sentinel, so it is an issuer-reported point inside the product's APR range (accounts, offers or the disclosed range: unknown). CFPB's data dictionary defines only a single 'Purchase APR'; the survey user guide link returned 404 (checked 2026-12-14). TODO 2 (sentinel): 999 is the issuer-entered 'not offered to this credit tier' value; it appears as 9.99 in this column (26 rows) and the tier columns, never in min or max. It is scrubbed to missing, never averaged or medianed.
