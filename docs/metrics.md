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
| `interchange_yield` | Interchange yield | REVENUE | CALL_REPORT | RATIO | yes |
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

Numerator includes interest, fees and similar charges on card loans. Both numerator (RIAD B485) and denominator (RCON B561) are domestic-offices measures, so the scopes match. Numerator is YTD; denominator is the current-quarter average.

### `interchange_yield`

**Interchange yield**

- Formula: `cr_interchange_fees / cr_avg_card_loans`
- Source fields: `cr_interchange_fees`, `cr_avg_card_loans`, `cr_other_noninterest_income`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: THRESHOLD_GATED
- Higher is better: True

Disclosure rule (THRESHOLD_GATED): interchange is not a Call Report line item. It is folded into Schedule RI item 5.l 'Other noninterest income' (cr_other_noninterest_income, RIAD B497) and is itemized separately in Schedule RI-E (cr_interchange_fees, RIAD F555) only when the amount BOTH (1) exceeds $100,000 AND (2) exceeds 7 percent of Schedule RI item 5.l. If either condition fails the bank need not report F555, so a blank F555 means 'not disclosed' and must never be read as zero. The gating logic is implemented in M3, which must read this rule from here rather than restating it. Verification: the $100,000 / 7 percent thresholds are the project's stated rule; the current RI-E instruction text was not retrieved in M1, and the MDRM description of B497 still carries an older 1-percent-of-revenue threshold. Scope: F555 covers bank card (debit) as well as credit card interchange, and is a consolidated YTD flow divided by a domestic-offices average balance.

### `noninterest_income_to_avg_assets`

**Noninterest income / avg assets**

- Formula: `cr_total_noninterest_income / cr_avg_total_assets`
- Source fields: `cr_total_noninterest_income`, `cr_avg_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: True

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

Charge-offs net of recoveries, annualized. RI-B charge-offs and recoveries are consolidated, while RC-K B561 is a domestic-offices average: for FFIEC 031 filers with foreign card portfolios the numerator scope is wider than the denominator.

### `card_delinquency_30_89`

**Card loans 30-89 days past due**

- Formula: `cr_card_pd_30_89 / cr_card_loans`
- Source fields: `cr_card_pd_30_89`, `cr_card_loans`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: POINT_IN_TIME
- Disclosure: ALWAYS_REPORTED
- Higher is better: False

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

USD thousands of total assets per full-time-equivalent employee at period end. The UBPR's own 'Assets Per Employee' (UBPRE090) is in $ millions; do not mix the two.

## FUNDING_PROFIT: Funding and profitability

### `cost_of_funds`

**Cost of funds**

- Formula: `cr_total_interest_expense / (cr_avg_ib_transaction_accounts + cr_avg_savings_deposits + cr_avg_time_deposits_le_250k + cr_avg_time_deposits_gt_250k + cr_avg_ib_deposits_foreign + cr_avg_fed_funds_purchased_repos + cr_avg_other_borrowed_money)`
- Source fields: `cr_total_interest_expense`, `cr_avg_ib_transaction_accounts`, `cr_avg_savings_deposits`, `cr_avg_time_deposits_le_250k`, `cr_avg_time_deposits_gt_250k`, `cr_avg_ib_deposits_foreign`, `cr_avg_fed_funds_purchased_repos`, `cr_avg_other_borrowed_money`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: False

Average interest-bearing liabilities = the RC-K quarterly averages of interest-bearing deposits and borrowings. RC-K has no average for subordinated notes or trading liabilities, whose interest is nonetheless in total interest expense, so the ratio is slightly overstated for issuers with material sub debt. cr_avg_ib_deposits_foreign is 0 for FFIEC 041 filers. HK16/HK17 begin 2017-03-31.

### `return_on_assets`

**Return on assets**

- Formula: `cr_net_income / cr_avg_total_assets`
- Source fields: `cr_net_income`, `cr_avg_total_assets`
- Source: CALL_REPORT
- Unit: RATIO
- Periodicity: FLOW_ANNUALIZED
- Disclosure: ALWAYS_REPORTED
- Higher is better: True

Net income attributable to the bank (RI 14), annualized, over RC-K avg assets.

## PRICING: Pricing

### `median_purchase_apr`

**Median purchase APR (%)**

- Formula: `100 * median(tccp_purchase_apr_median) over the issuer's products, grouped by (tccp_institution_name, tccp_report_date)`
- Source fields: `tccp_purchase_apr_median`, `tccp_institution_name`, `tccp_product_name`, `tccp_report_date`
- Source: TCCP
- Unit: PERCENT
- Periodicity: POINT_IN_TIME
- Disclosure: SURVEY_OPTIONAL
- Higher is better: not meaningful

Median across the issuer's surveyed products of each product's median purchase APR. Products with no purchase APR (blank) are excluded. The CFPB column mixes scales (mostly decimal fractions such as 0.2524, some percents such as 9.99); the loader must normalise to a fraction before the x100. Direction is not meaningful for a benchmark of issuers. Coverage is whatever the CFPB survey panel contains (the 25 largest issuers plus a sample), so an issuer may be absent from a release.

### `annual_fee_prevalence`

**Share of products with an annual fee**

- Formula: `count(products where tccp_periodic_fee_type includes 'Annual') / count(products), products identified by tccp_product_name, grouped by (tccp_institution_name, tccp_report_date)`
- Source fields: `tccp_periodic_fee_type`, `tccp_annual_fee`, `tccp_institution_name`, `tccp_product_name`, `tccp_report_date`
- Source: TCCP
- Unit: RATIO
- Periodicity: POINT_IN_TIME
- Disclosure: SURVEY_OPTIONAL
- Higher is better: not meaningful

TCCP has no yes/no annual-fee flag. A product carries an annual fee when 'Periodic Fee Type' includes 'Annual'; a populated 'Annual Fee' amount is the cross-check. Direction is not meaningful. Coverage as for median_purchase_apr.

## Source fields

Identity = code/column and meaning confirmed against the agency dictionary. Line = printed line-item number confirmed.

| Identifier | Source | Schedule / table | Line item | Codes | Identity | Line |
|---|---|---|---|---|---|---|
| `cr_total_assets` | CALL_REPORT | Schedule RC | item 12 | `RCFD2170`, `RCON2170` | verified | unverified |
| `cr_total_loans_and_leases` | CALL_REPORT | Schedule RC-C Part I | item 12 | `RCFD2122`, `RCON2122` | verified | unverified |
| `cr_card_loans` | CALL_REPORT | Schedule RC-C Part I | item 6.a | `RCFDB538`, `RCONB538` | verified | verified |
| `cr_deposits_domestic` | CALL_REPORT | Schedule RC | item 13.a | `RCON2200` | verified | unverified |
| `cr_deposits_foreign` | CALL_REPORT | Schedule RC | item 13.b | `RCFN2200` | verified | unverified |
| `cr_allowance_loans_leases` | CALL_REPORT | Schedule RC | item 4.c | `RCFD3123`, `RCON3123` | verified | verified |
| `cr_card_pd_30_89` | CALL_REPORT | Schedule RC-N | item 5.a, column A | `RCFDB575`, `RCONB575` | verified | unverified |
| `cr_card_pd_90_plus` | CALL_REPORT | Schedule RC-N | item 5.a, column B | `RCFDB576`, `RCONB576` | verified | unverified |
| `cr_card_nonaccrual` | CALL_REPORT | Schedule RC-N | item 5.a, column C | `RCFDB577`, `RCONB577` | verified | unverified |
| `cr_avg_total_assets` | CALL_REPORT | Schedule RC-K | item 9 | `RCFD3368`, `RCON3368` | verified | unverified |
| `cr_avg_card_loans` | CALL_REPORT | Schedule RC-K | item 6.a | `RCONB561` | verified | unverified |
| `cr_avg_ib_transaction_accounts` | CALL_REPORT | Schedule RC-K | item 11 | `RCON3485` | verified | unverified |
| `cr_avg_savings_deposits` | CALL_REPORT | Schedule RC-K | item 12.a | `RCONB563` | verified | unverified |
| `cr_avg_time_deposits_le_250k` | CALL_REPORT | Schedule RC-K | item 12.b | `RCONHK16` | **UNVERIFIED** | unverified |
| `cr_avg_time_deposits_gt_250k` | CALL_REPORT | Schedule RC-K | item 12.c | `RCONHK17` | **UNVERIFIED** | unverified |
| `cr_avg_ib_deposits_foreign` | CALL_REPORT | Schedule RC-K | item 13 | `RCFN3404` | verified | unverified |
| `cr_avg_fed_funds_purchased_repos` | CALL_REPORT | Schedule RC-K | item 14 | `RCFD3353`, `RCON3353` | verified | unverified |
| `cr_avg_other_borrowed_money` | CALL_REPORT | Schedule RC-K | item 15 | `RCFD3355`, `RCON3355` | verified | unverified |
| `cr_interest_income_card_loans` | CALL_REPORT | Schedule RI | item 1.a, credit-card sub-item of loans to individuals | `RIADB485` | verified | unverified |
| `cr_total_interest_expense` | CALL_REPORT | Schedule RI | item 2.e | `RIAD4073` | verified | unverified |
| `cr_net_interest_income` | CALL_REPORT | Schedule RI | item 3 | `RIAD4074` | verified | unverified |
| `cr_provisions_for_credit_losses` | CALL_REPORT | Schedule RI | item 4 | `RIADJJ33` | verified | unverified |
| `cr_other_noninterest_income` | CALL_REPORT | Schedule RI | item 5.l | `RIADB497` | verified | unverified |
| `cr_total_noninterest_income` | CALL_REPORT | Schedule RI | item 5.m | `RIAD4079` | verified | unverified |
| `cr_salaries_and_benefits` | CALL_REPORT | Schedule RI | item 7.a | `RIAD4135` | verified | unverified |
| `cr_total_noninterest_expense` | CALL_REPORT | Schedule RI | item 7.e | `RIAD4093` | verified | unverified |
| `cr_net_income` | CALL_REPORT | Schedule RI | item 14 | `RIAD4340` | verified | unverified |
| `cr_fte_employees` | CALL_REPORT | Schedule RI Memoranda | Memorandum item 5 | `RIAD4150` | verified | unverified |
| `cr_card_chargeoffs` | CALL_REPORT | Schedule RI-B Part I | credit cards line, column A | `RIADB514` | verified | unverified |
| `cr_card_recoveries` | CALL_REPORT | Schedule RI-B Part I | credit cards line, column B | `RIADB515` | verified | unverified |
| `cr_interchange_fees` | CALL_REPORT | Schedule RI-E | item 1, 'Bank card and credit card interchange fees' | `RIADF555` | verified | unverified |
| `ubpr_net_interest_margin` | UBPR | UBPR User's Guide, Summary Ratios--Page 1 | line 21 'Net Int Inc-TE to Avg Earn Assets' | `UBPRE018` | verified | verified |
| `ubpr_efficiency_ratio` | UBPR | UBPR User's Guide, Noninterest Income and Expenses--Page 3 | line 32 'Efficiency Ratio' | `UBPRE088` | verified | verified |
| `tccp_institution_name` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Institution Name' | `Institution Name` | verified | verified |
| `tccp_product_name` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Product Name' | `Product Name` | verified | verified |
| `tccp_report_date` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Report Date' | `Report Date` | verified | verified |
| `tccp_purchase_apr_median` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Purchase APR median' | `Purchase APR median` | **UNVERIFIED** | verified |
| `tccp_periodic_fee_type` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Periodic Fee Type' | `Periodic Fee Type` | verified | verified |
| `tccp_annual_fee` | TCCP | TCCP survey data, sheet 'TCCP Survey' | column 'Annual Fee' | `Annual Fee` | verified | verified |

## Open verification TODOs

- `cr_total_assets`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_total_loans_and_leases`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_deposits_domestic`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_deposits_foreign`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_card_pd_30_89`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_card_pd_90_plus`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_card_nonaccrual`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_total_assets`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_card_loans`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_ib_transaction_accounts`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_savings_deposits`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_time_deposits_le_250k`: MDRM caption is 'LIABILITIES; NONTRANSACTION ACCOUNTS; TIME DEPOSITS OF 250000 OR LESS' with an empty description: it does not state that HK16 is the RC-K quarterly average rather than an RC-E balance. Confirm on the FFIEC form. Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_time_deposits_gt_250k`: MDRM caption is 'LIABILITIES; NONTRANSACTION ACCOUNTS; TIME DEPOSITS OF MORE THAN 250000' with an empty description: it does not state that HK17 is the RC-K quarterly average rather than an RC-E balance. Confirm on the FFIEC form. Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_ib_deposits_foreign`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_fed_funds_purchased_repos`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_avg_other_borrowed_money`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_interest_income_card_loans`: Sub-item numbering differs between FFIEC 031 and 041. Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_total_interest_expense`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_net_interest_income`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_provisions_for_credit_losses`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_other_noninterest_income`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_total_noninterest_income`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_salaries_and_benefits`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_total_noninterest_expense`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_net_income`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_fte_employees`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_card_chargeoffs`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_card_recoveries`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `cr_interchange_fees`: Confirm the printed line number against the current FFIEC 031/041 report form; the form could not be retrieved in M1 (MDRM confirms code, caption and schedule only).
- `tccp_purchase_apr_median`: The column exists in the release workbook but is not defined in the CFPB web data dictionary (which lists only 'Purchase APR' and the balance-tier APRs). Confirm with CFPB what the median is taken over (credit tiers? accounts?) and its unit.
