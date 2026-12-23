"""The metric dictionary: the single source of truth for every scorecard metric.

Downstream code refers to metrics by ``key`` and never restates a formula, unit,
direction or disclosure rule. This module defines; it does not compute.

Conventions used by ``formula`` strings
---------------------------------------
* Identifiers are ``SourceField`` identifiers from ``issuer_benchmark.schema.fields``.
* Call Report income-statement items are calendar year-to-date. A metric whose
  ``periodicity`` is ``FLOW_ANNUALIZED`` scales its YTD flow to an annual rate
  (x 4 / q, where q is the quarter number of the report date) before dividing; the
  formula string shows the ratio and the periodicity carries the annualization.
* Balances in a formula are as of the report date unless the field is an RC-K
  quarterly average (``cr_avg_*``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from types import MappingProxyType

from issuer_benchmark.schema.fields import (
    FIELDS,
    Condition,
    FilingForm,
    Operator,
    Source,
    ThresholdUnit,
    render_condition,
)

__all__ = [
    "METRICS",
    "Disclosure",
    "Eligibility",
    "Family",
    "INTERCHANGE_FLOOR",
    "MaterialityFloor",
    "Metric",
    "Periodicity",
    "Source",
    "Unit",
    "by_family",
    "by_source",
    "interchange_eligibility",
]

_SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


class Family(Enum):
    SCALE_MIX = "Scale and mix"
    REVENUE = "Revenue"
    CREDIT = "Credit"
    EFFICIENCY = "Efficiency"
    FUNDING_PROFIT = "Funding and profitability"
    PRICING = "Pricing"


class Unit(Enum):
    USD_THOUSANDS = "USD thousands"
    RATIO = "ratio (decimal fraction)"
    PERCENT = "percent"
    BPS = "basis points"
    COUNT = "count"
    YEARS = "years"


class Periodicity(Enum):
    POINT_IN_TIME = "balance as of the report date"
    FLOW_QUARTERLY = "flow over the single quarter"
    FLOW_ANNUALIZED = "flow scaled to an annual rate"


class Disclosure(Enum):
    ALWAYS_REPORTED = "reported by every filer of the source"
    THRESHOLD_GATED = "reported only when a size threshold is met; blank is not zero"
    SURVEY_OPTIONAL = "present only for issuers included in the survey release"
    CONDITIONAL = (
        "a required input is reported only when its availability condition holds; if it is "
        "unavailable the metric evaluates to null, never to a partial computation"
    )


# Every metric that uses a CONDITIONAL source field must say, in its notes, that it
# evaluates to null when that field is unavailable. Tests enforce the phrase so the rule
# cannot be lost between the dictionary and the compute layer.
_NULL_PHRASE = "evaluates to null"


@dataclass(frozen=True)
class Eligibility:
    """When a metric is meaningful at all, independent of whether its fields are present.

    Distinct from availability: an available-but-ineligible institution is not a
    non-discloser. Where every condition is known to fail, the metric is null with reason
    NOT_APPLICABLE and the institution is excluded from coverage's eligible count.
    Evaluated by ``issuer_benchmark.metrics.disclosure``; the prose is rendered from the
    conditions, never written by hand.
    """

    conditions: tuple[Condition, ...]

    def __post_init__(self) -> None:
        if not self.conditions or not all(isinstance(c, Condition) for c in self.conditions):
            raise ValueError("Eligibility needs at least one Condition")

    @property
    def text(self) -> str:
        return (
            "Applicable only when "
            + " AND ".join(render_condition(c) for c in self.conditions)
            + "."
        )


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    family: Family
    formula: str
    source_fields: tuple[str, ...]
    source: Source
    unit: Unit
    periodicity: Periodicity
    disclosure: Disclosure
    higher_is_better: bool | None
    notes: str
    eligibility: Eligibility | None = None  # None: meaningful for every institution

    def __post_init__(self) -> None:
        if self.eligibility is not None:
            if not isinstance(self.eligibility, Eligibility):
                raise TypeError(f"{self.key}: eligibility must be an Eligibility")
            for c in self.eligibility.conditions:
                for ref in (c.subject, c.of_field):
                    if ref is not None and ref not in self.source_fields:
                        raise ValueError(
                            f"{self.key}: eligibility references {ref}, not a source field"
                        )
        if not isinstance(self.key, str) or not _SNAKE.match(self.key):
            raise ValueError(f"metric key must be snake_case: {self.key!r}")
        for attr, enum_type in (
            ("family", Family),
            ("source", Source),
            ("unit", Unit),
            ("periodicity", Periodicity),
            ("disclosure", Disclosure),
        ):
            value = getattr(self, attr)
            if not isinstance(value, enum_type):
                raise TypeError(f"{self.key}: {attr} must be a {enum_type.__name__}, got {value!r}")
        for attr in ("label", "formula", "notes"):
            value = getattr(self, attr)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{self.key}: {attr} must be a non-empty string")
        if not isinstance(self.source_fields, tuple) or not self.source_fields:
            raise ValueError(f"{self.key}: source_fields must be a non-empty tuple")
        if not all(isinstance(f, str) and f for f in self.source_fields):
            raise ValueError(f"{self.key}: source_fields must be non-empty strings")
        if self.higher_is_better is not None and not isinstance(self.higher_is_better, bool):
            raise TypeError(f"{self.key}: higher_is_better must be bool or None")


_CR = Source.CALL_REPORT
_ALWAYS = Disclosure.ALWAYS_REPORTED
_PIT = Periodicity.POINT_IN_TIME
_ANN = Periodicity.FLOW_ANNUALIZED

_AVG_IB_LIABILITIES = (
    "cr_avg_ib_transaction_accounts",
    "cr_avg_savings_deposits",
    "cr_avg_time_deposits_le_250k",
    "cr_avg_time_deposits_gt_250k",
    "cr_avg_ib_deposits_foreign",
    "cr_avg_fed_funds_purchased_repos",
    "cr_avg_other_borrowed_money",
)


@dataclass(frozen=True)
class MaterialityFloor:
    """How large a card business must be for interchange_yield to be meaningful.

    M4 found that on the real 2025-12-31 panel, below a material card book the ratio is
    debit interchange over a token card balance (median yield 99%; rank correlation with
    card share -0.77). Both thresholds are parameters; the eligibility conditions are built
    from them, so the rendered prose and the evaluator always agree with the values used.
    """

    card_loans_usd_thousands: int  # cr_card_loans, end of quarter
    card_share_of_loans: Fraction  # cr_card_loans / cr_total_loans_and_leases

    def __post_init__(self) -> None:
        if self.card_loans_usd_thousands < 0:
            raise ValueError("card_loans_usd_thousands must be >= 0")
        if not 0 < self.card_share_of_loans < 1:
            raise ValueError("card_share_of_loans must be a Fraction in (0, 1)")


INTERCHANGE_FLOOR = MaterialityFloor(
    card_loans_usd_thousands=100_000, card_share_of_loans=Fraction(5, 100)
)


def interchange_eligibility(floor: MaterialityFloor = INTERCHANGE_FLOOR) -> Eligibility:
    """interchange_yield's eligibility for a given floor: a non-zero average card book (the
    denominator) and a card business that clears both floor thresholds."""
    every_form = frozenset(FilingForm)
    return Eligibility(
        conditions=(
            Condition(
                subject="cr_avg_card_loans",
                operator=Operator.GT,
                value=0,
                unit=ThresholdUnit.USD_THOUSANDS,
                forms=every_form,
            ),
            Condition(
                subject="cr_card_loans",
                operator=Operator.GE,
                value=floor.card_loans_usd_thousands,
                unit=ThresholdUnit.USD_THOUSANDS,
                forms=every_form,
            ),
            Condition(
                subject="cr_card_loans",
                operator=Operator.GE,
                value=floor.card_share_of_loans,
                unit=ThresholdUnit.SHARE_OF_FIELD,
                of_field="cr_total_loans_and_leases",
                forms=every_form,
            ),
        )
    )


_INTERCHANGE_ELIGIBILITY = interchange_eligibility()

# FFIEC 031 scope: some card lines are domestic-offices only while others are consolidated.
_SCOPE_031 = (
    "FFIEC 031 scope (a limitation to report, not to correct): on the 031 the average card "
    "balance cr_avg_card_loans (RC-K, RCONB561) and card interest income "
    "cr_interest_income_card_loans (RI 1.a.(1)(d)(1), under 'loans in domestic offices') "
    "cover domestic offices only, while cr_card_loans (RCFDB538), the card past-due lines "
    "(RCFD), charge-offs and recoveries (RI-B Part I 5.a) and interchange (RI-E 1.f) cover "
    "the consolidated bank. All 80 FFIEC 031 filers report on this basis; the gap matters "
    "only where card loans sit in foreign offices: at 2025-12-31, 4 of the 80, material at "
    "two (Capital One NA 3.0% and Citibank NA 3.7% of card loans; JPMorgan Chase Bank 0.1%, "
    "U.S. Bank $45 thousand). "
)

_INTERCHANGE_RULE = (
    "Disclosure rule (THRESHOLD_GATED): interchange is not a Call Report line item. It is "
    "folded into Schedule RI item 5.l 'Other noninterest income' (cr_other_noninterest_income, "
    "RIAD B497) and is itemized separately in Schedule RI-E item 1.f (cr_interchange_fees, "
    "RIAD F555) only under its availability rule, rendered here from the structured rule in "
    f"schema.fields: {FIELDS['cr_interchange_fees'].availability_condition} "
    "If either condition fails the bank need not report "
    "F555, so a blank F555 means 'not disclosed' and must never be read as zero. "
    "Net losses: where a component is a net loss, the threshold is tested on its absolute "
    "value and the disclosed amount is reported with a minus sign. The M3 disclosure layer "
    "must therefore not assume a disclosed interchange figure is positive, and must apply "
    "the threshold to abs(F555). "
    f"Availability handling: when cr_interchange_fees is not disclosed, interchange_yield "
    f"{_NULL_PHRASE}; it is never computed with F555 treated as zero. "
    "Verified against the FFIEC Call Report instructions for Schedule RI-E, item 1 (FFIEC "
    "031/041, revision 6-18, as hosted by the FDIC at https://www.fdic.gov/resources/bankers/"
    "call-reports/crinst-031-041/2024/031-041-324-ri-e.pdf). The MDRM description of B497 "
    "carries a superseded 1-percent-of-revenue threshold, which must not be used. "
    "The gating logic is implemented in M3, which must read this rule from here rather than "
    "restating it. "
    "Numerator scope (a limitation to report, not to correct): F555 is 'Bank card and "
    "credit card interchange fees', so it includes debit (bank card) interchange as well as "
    "credit card interchange, while the denominator is credit card loans only. The ratio is "
    "therefore upward-biased for institutions whose debit franchise is large relative to "
    "their card book, and the bias grows as card share falls. F555 is also a consolidated "
    "YTD flow divided by a domestic-offices average balance. "
    "F555 is a net line (a limitation of the source, reported not corrected): it can carry "
    "contra items such as rewards costs, so its sign and scale differ by issuer. Three large "
    "card issuers in the same quarter (2025-12-31) show it: Citibank NA -1.0%, Goldman "
    "Sachs Bank USA -2.3% and American Express NB +21% of average card loans; JPMorgan Chase "
    "Bank reports 0 on a $216 billion card book (a stored 0 is treated as 'not itemized'). "
    "Negative values are real reported net losses and stay in: they are never filtered, "
    "winsorized or replaced by absolute values. "
    + _SCOPE_031
    + "Eligibility (materiality floor, parameters in INTERCHANGE_FLOOR): "
    + _INTERCHANGE_ELIGIBILITY.text
    + " Elsewhere the metric is NOT_APPLICABLE (not a non-discloser) and is excluded from "
    "coverage's eligible count. The floor is applied through the eligibility conditions, "
    "never in the formula."
)

_SURVEY_GROUPING = (
    "Survey formula: evaluated over the issuer's product rows (tccp_product_name) and "
    "aggregated per (RSSD ID, tccp_report_date), the RSSD ID coming from the reviewed "
    "crosswalk data/reference/tccp_crosswalk.csv (confirmed rows only; names are never "
    "matched); median() and mean() ignore products whose value is missing or a declared "
    "sentinel. A bank no confirmed crosswalk row reaches is NOT_SURVEYED."
)

_METRICS: tuple[Metric, ...] = (
    # ---------------------------------------------------------------- SCALE_MIX
    Metric(
        key="total_assets",
        label="Total assets ($000)",
        family=Family.SCALE_MIX,
        formula="cr_total_assets",
        source_fields=("cr_total_assets",),
        source=_CR,
        unit=Unit.USD_THOUSANDS,
        periodicity=_PIT,
        disclosure=_ALWAYS,
        higher_is_better=None,
        notes="Size, not performance: direction is not meaningful.",
    ),
    Metric(
        key="card_loans",
        label="Credit card loans ($000)",
        family=Family.SCALE_MIX,
        formula="cr_card_loans",
        source_fields=("cr_card_loans",),
        source=_CR,
        unit=Unit.USD_THOUSANDS,
        periodicity=_PIT,
        disclosure=_ALWAYS,
        higher_is_better=None,
        notes=(
            "Consumer credit card loans outstanding (RC-C Part I item 6.a). Consolidated (RCFD) "
            "for FFIEC 031 filers, RCON for 041. Excludes business cards and card-related "
            "loans secured by real estate, which RC-C reports elsewhere."
        ),
    ),
    Metric(
        key="card_share_of_loans",
        label="Card loans / total loans",
        family=Family.SCALE_MIX,
        formula="cr_card_loans / cr_total_loans_and_leases",
        source_fields=("cr_card_loans", "cr_total_loans_and_leases"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_PIT,
        disclosure=_ALWAYS,
        higher_is_better=None,
        notes="Business-mix descriptor: how card-concentrated the loan book is.",
    ),
    Metric(
        key="deposits_to_assets",
        label="Deposits / total assets",
        family=Family.SCALE_MIX,
        formula="(cr_deposits_domestic + cr_deposits_foreign) / cr_total_assets",
        source_fields=("cr_deposits_domestic", "cr_deposits_foreign", "cr_total_assets"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_PIT,
        disclosure=_ALWAYS,
        higher_is_better=None,
        notes=(
            "Funding-mix descriptor. cr_deposits_foreign is reported on FFIEC 031 only; treat as "
            "0 for 041 filers, where RCON2200 is already total deposits."
        ),
    ),
    # ------------------------------------------------------------------ REVENUE
    Metric(
        key="net_interest_margin",
        label="Net interest margin (%)",
        family=Family.REVENUE,
        formula="ubpr_net_interest_margin",
        source_fields=("ubpr_net_interest_margin",),
        source=Source.UBPR,
        unit=Unit.PERCENT,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=True,
        notes=(
            "Taken from the UBPR as published (UBPRE018, Net Interest Income (TE) as a percent "
            "of Average Earning Assets); do not rederive from Call Report items. Tax-equivalent "
            "and annualized by FFIEC (PCTOFANN)."
        ),
    ),
    Metric(
        key="card_interest_yield",
        label="Card interest yield",
        family=Family.REVENUE,
        formula="cr_interest_income_card_loans / cr_avg_card_loans",
        source_fields=("cr_interest_income_card_loans", "cr_avg_card_loans"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=True,
        notes=(
            "Numerator includes interest, fees and similar charges on card loans. Both numerator "
            "(RIAD B485) and denominator (RCON B561) are domestic-offices measures, so the "
            "scopes match within this ratio. Numerator is YTD; denominator is the "
            "current-quarter average. On the FFIEC 031 this domestic-offices card interest "
            "does not match the consolidated card loans (RCFD B538) used by other card "
            "metrics: " + _SCOPE_031
        ),
    ),
    Metric(
        key="interchange_yield",
        label="Bank card + credit card interchange / avg card loans",
        family=Family.REVENUE,
        formula="cr_interchange_fees / cr_avg_card_loans",
        source_fields=(
            "cr_interchange_fees",
            "cr_avg_card_loans",
            "cr_other_noninterest_income",
            "cr_card_loans",
            "cr_total_loans_and_leases",
        ),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=Disclosure.THRESHOLD_GATED,
        higher_is_better=True,
        notes=_INTERCHANGE_RULE,
        eligibility=_INTERCHANGE_ELIGIBILITY,
    ),
    Metric(
        key="noninterest_income_to_avg_assets",
        label="Noninterest income / avg assets",
        family=Family.REVENUE,
        formula="cr_total_noninterest_income / cr_avg_total_assets",
        source_fields=("cr_total_noninterest_income", "cr_avg_total_assets"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=True,
        notes="Total noninterest income (RI 5.m), annualized, over RC-K average total assets.",
    ),
    Metric(
        key="total_revenue_yield",
        label="Total revenue / avg assets",
        family=Family.REVENUE,
        formula="(cr_net_interest_income + cr_total_noninterest_income) / cr_avg_total_assets",
        source_fields=(
            "cr_net_interest_income",
            "cr_total_noninterest_income",
            "cr_avg_total_assets",
        ),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=True,
        notes="Net interest income is not tax-equivalent here, unlike the UBPR NIM.",
    ),
    # ------------------------------------------------------------------- CREDIT
    Metric(
        key="card_net_chargeoff_rate",
        label="Card net charge-off rate",
        family=Family.CREDIT,
        formula="(cr_card_chargeoffs - cr_card_recoveries) / cr_avg_card_loans",
        source_fields=("cr_card_chargeoffs", "cr_card_recoveries", "cr_avg_card_loans"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=False,
        notes=(
            "Charge-offs net of recoveries, annualized. RI-B charge-offs and recoveries are "
            "consolidated, while RC-K B561 is a domestic-offices average: for FFIEC 031 filers "
            "with foreign card portfolios the numerator scope is wider than the denominator. "
            + _SCOPE_031
        ),
    ),
    Metric(
        key="card_delinquency_30_89",
        label="Card loans 30-89 days past due",
        family=Family.CREDIT,
        formula="cr_card_pd_30_89 / cr_card_loans",
        source_fields=("cr_card_pd_30_89", "cr_card_loans"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_PIT,
        disclosure=_ALWAYS,
        higher_is_better=False,
        notes="Early-stage delinquency, still accruing, as of the report date.",
    ),
    Metric(
        key="card_nonaccrual_and_90_plus",
        label="Card loans 90+ days past due or nonaccrual",
        family=Family.CREDIT,
        formula="(cr_card_pd_90_plus + cr_card_nonaccrual) / cr_card_loans",
        source_fields=("cr_card_pd_90_plus", "cr_card_nonaccrual", "cr_card_loans"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_PIT,
        disclosure=_ALWAYS,
        higher_is_better=False,
        notes=(
            "Late-stage delinquency. Card loans are commonly kept accruing until charge-off, so "
            "the 90+ still-accruing column usually dominates the nonaccrual column."
        ),
    ),
    Metric(
        key="allowance_coverage",
        label="Allowance / total loans",
        family=Family.CREDIT,
        formula="cr_allowance_loans_leases / cr_total_loans_and_leases",
        source_fields=("cr_allowance_loans_leases", "cr_total_loans_and_leases"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_PIT,
        disclosure=_ALWAYS,
        higher_is_better=None,
        notes=(
            "Allowance for credit losses on loans and leases (CECL). Direction is ambiguous: a "
            "higher reserve is more conservative but also signals higher expected losses. "
            "Denominator includes loans held for sale, which carry no allowance."
        ),
    ),
    Metric(
        key="provision_to_avg_assets",
        label="Provision / avg assets",
        family=Family.CREDIT,
        formula="cr_provisions_for_credit_losses / cr_avg_total_assets",
        source_fields=("cr_provisions_for_credit_losses", "cr_avg_total_assets"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=False,
        notes=(
            "Provisions for credit losses on all in-scope financial assets (RI 4, RIAD JJ33), "
            "not loans only. JJ33 begins 2019-03-31; earlier history uses RIAD4230."
        ),
    ),
    # --------------------------------------------------------------- EFFICIENCY
    Metric(
        key="efficiency_ratio",
        label="Efficiency ratio (%)",
        family=Family.EFFICIENCY,
        formula="ubpr_efficiency_ratio",
        source_fields=("ubpr_efficiency_ratio",),
        source=Source.UBPR,
        unit=Unit.PERCENT,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=False,
        notes=(
            "Taken from the UBPR as published (UBPRE088); do not rederive. FFIEC computes it "
            "as PCTOF of two YTD flows (overhead over NII(TE) + noninterest income), so it is "
            "not explicitly annualized: the period length cancels and the value is directly "
            "comparable with the annualized metrics."
        ),
    ),
    Metric(
        key="noninterest_expense_to_avg_assets",
        label="Noninterest expense / avg assets",
        family=Family.EFFICIENCY,
        formula="cr_total_noninterest_expense / cr_avg_total_assets",
        source_fields=("cr_total_noninterest_expense", "cr_avg_total_assets"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=False,
        notes="Total noninterest expense (RI 7.e), annualized, over RC-K average total assets.",
    ),
    Metric(
        key="salary_expense_to_avg_assets",
        label="Salaries and benefits / avg assets",
        family=Family.EFFICIENCY,
        formula="cr_salaries_and_benefits / cr_avg_total_assets",
        source_fields=("cr_salaries_and_benefits", "cr_avg_total_assets"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=False,
        notes="Salaries and employee benefits (RI 7.a), annualized.",
    ),
    Metric(
        key="assets_per_employee",
        label="Assets per FTE employee ($000)",
        family=Family.EFFICIENCY,
        formula="cr_total_assets / cr_fte_employees",
        source_fields=("cr_total_assets", "cr_fte_employees"),
        source=_CR,
        unit=Unit.USD_THOUSANDS,
        periodicity=_PIT,
        disclosure=_ALWAYS,
        higher_is_better=True,
        notes=(
            "USD thousands of total assets per full-time-equivalent employee at period end. The "
            "UBPR's own 'Assets Per Employee' (UBPRE090) is in $ millions; do not mix the two."
        ),
    ),
    # ----------------------------------------------------------- FUNDING_PROFIT
    Metric(
        key="cost_of_funds",
        label="Cost of funds",
        family=Family.FUNDING_PROFIT,
        formula=(
            "cr_total_interest_expense / (cr_avg_ib_transaction_accounts + cr_avg_savings_deposits"
            " + cr_avg_time_deposits_le_250k + cr_avg_time_deposits_gt_250k"
            " + cr_avg_ib_deposits_foreign + cr_avg_fed_funds_purchased_repos"
            " + cr_avg_other_borrowed_money)"
        ),
        source_fields=("cr_total_interest_expense", *_AVG_IB_LIABILITIES),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=Disclosure.CONDITIONAL,
        higher_is_better=False,
        notes=(
            "Average interest-bearing liabilities = the RC-K quarterly averages of interest-"
            "bearing deposits and borrowings. RC-K has no average for subordinated notes or "
            "trading liabilities, whose interest is nonetheless in total interest expense, so "
            "the ratio is slightly overstated for issuers with material sub debt. "
            "cr_avg_ib_deposits_foreign is structurally 0 for FFIEC 041 filers (no foreign "
            "offices); that is a true zero, not a missing value. HK16/HK17 begin 2017-03-31. "
            "Availability (CONDITIONAL): cr_avg_other_borrowed_money is subject to a size test "
            "that is NOT a current-quarter assets test. Rendered from its structured rule: "
            f"{FIELDS['cr_avg_other_borrowed_money'].availability_condition} "
            "Where a "
            "required denominator component is unavailable because the institution falls "
            f"below a reporting threshold, cost_of_funds {_NULL_PHRASE}. It is never computed "
            "over a partial denominator: silently dropping a term shrinks the denominator, "
            "inflates the ratio, and produces a number that looks fine."
        ),
    ),
    Metric(
        key="return_on_assets",
        label="Return on assets",
        family=Family.FUNDING_PROFIT,
        formula="cr_net_income / cr_avg_total_assets",
        source_fields=("cr_net_income", "cr_avg_total_assets"),
        source=_CR,
        unit=Unit.RATIO,
        periodicity=_ANN,
        disclosure=_ALWAYS,
        higher_is_better=True,
        notes="Net income attributable to the bank (RI 14), annualized, over RC-K avg assets.",
    ),
    # ------------------------------------------------------------------ PRICING
    Metric(
        key="median_purchase_apr",
        label="Median purchase APR (%)",
        family=Family.PRICING,
        formula="100 * median(tccp_purchase_apr_median)",
        source_fields=(
            "tccp_purchase_apr_median",
            "tccp_institution_name",
            "tccp_product_name",
            "tccp_report_date",
        ),
        source=Source.TCCP,
        unit=Unit.PERCENT,
        periodicity=_PIT,
        disclosure=Disclosure.SURVEY_OPTIONAL,
        higher_is_better=None,
        notes=(
            f"{_SURVEY_GROUPING} "
            "Median across the issuer's surveyed products of each product's 'Purchase APR "
            "median' value. What that CFPB column measures is UNVERIFIED (leading hypothesis: "
            "the APR offered to a median credit-score tier, not a statistical median); see the "
            "tccp_purchase_apr_median TODOs. M4 resolves it against the real workbook. "
            "Products with no purchase APR (blank) are excluded. Values are decimal fractions "
            "(e.g. 0.2524). 999 is CFPB's 'not offered to this credit tier' sentinel; it appears "
            "in the release file as 9.99 and must be scrubbed to missing before the median, "
            "never averaged or medianed. Direction is not meaningful "
            "for a benchmark of issuers. Coverage is whatever the CFPB survey panel contains "
            "(the 25 largest issuers plus a sample), so an issuer may be absent from a release."
        ),
    ),
    Metric(
        key="annual_fee_prevalence",
        label="Share of products with an annual fee",
        family=Family.PRICING,
        formula="mean(contains(tccp_periodic_fee_type, 'Annual'))",
        source_fields=(
            "tccp_periodic_fee_type",
            "tccp_annual_fee",
            "tccp_institution_name",
            "tccp_product_name",
            "tccp_report_date",
        ),
        source=Source.TCCP,
        unit=Unit.RATIO,
        periodicity=_PIT,
        disclosure=Disclosure.SURVEY_OPTIONAL,
        higher_is_better=None,
        notes=(
            f"{_SURVEY_GROUPING} "
            "TCCP has no yes/no annual-fee flag. A product carries an annual fee when "
            "'Periodic Fee Type' includes 'Annual'; a populated 'Annual Fee' amount is the "
            "cross-check. contains() of a blank 'Periodic Fee Type' is false: in TCCP a blank "
            "means no periodic fee is charged (assumption, to be confirmed in M4 against the "
            "real workbook). Direction is not meaningful. Coverage as for median_purchase_apr."
        ),
    ),
)


def _index(metrics: tuple[Metric, ...]) -> Mapping[str, Metric]:
    out: dict[str, Metric] = {}
    for m in metrics:
        if m.key in out:
            raise ValueError(f"duplicate metric key: {m.key}")
        out[m.key] = m
    return MappingProxyType(out)


METRICS: Mapping[str, Metric] = _index(_METRICS)


def by_family(family: Family) -> tuple[Metric, ...]:
    """Metrics in ``family``, in dictionary order."""
    return tuple(m for m in METRICS.values() if m.family is family)


def by_source(source: Source) -> tuple[Metric, ...]:
    """Metrics whose ``source`` is ``source``, in dictionary order."""
    return tuple(m for m in METRICS.values() if m.source is source)
