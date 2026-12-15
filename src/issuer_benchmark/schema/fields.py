"""Declared source fields: every raw input a metric may reference.

Each ``SourceField`` names one quantity in an agency dataset and records where that
quantity was verified. Two separate claims are tracked:

``verification``
    Whether the *identity* of the quantity (the MDRM code, UBPR concept code or
    column header, and what it measures) was confirmed against the agency's own
    dictionary. A wrong code here produces a plausible number that is quietly the
    wrong quantity, so anything not confirmed is ``UNVERIFIED`` and carries a TODO.

``line_item_verified``
    Whether the printed schedule line number (e.g. "item 6.a") was confirmed. The
    MDRM dictionary verifies codes, captions and schedules but usually does not
    print line numbers. Every Call Report line number is verified against the FFIEC
    CDR XBRL taxonomy for the 2025-12-31 report date (v293), whose reference linkbase
    assigns each MDRM code its schedule, line and column on the FFIEC 031, 041 and 051
    separately. Where the forms number an item differently, each form's line is given.

Nothing in this module is computed. It is declarations only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from types import MappingProxyType

__all__ = [
    "FIELDS",
    "LOAN_CATEGORIES",
    "LOAN_TOTAL",
    "LOAN_UNEARNED_INCOME",
    "RE_FOREIGN_OFFICES",
    "RE_TOTAL_031",
    "LoanCategory",
    "AnnualSizeTest",
    "AvailabilityRule",
    "Condition",
    "FilingForm",
    "Operator",
    "SameReport",
    "Source",
    "SourceField",
    "ThresholdUnit",
    "Verification",
    "render_condition",
    "render_rule",
]

_SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


class Source(Enum):
    """Agency dataset a field (and a metric) comes from."""

    CALL_REPORT = "FFIEC 031/041 Consolidated Reports of Condition and Income"
    UBPR = "FFIEC Uniform Bank Performance Report"
    Y9C = "FR Y-9C Consolidated Financial Statements for Holding Companies"
    TCCP = "CFPB Terms of Credit Card Plans survey"


class Verification(Enum):
    """Whether the identity of a field was confirmed against the agency dictionary."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"


class FilingForm(Enum):
    """Call Report form (CDR 'Financial Institution Filing Type'). Several fields exist on
    only some of them."""

    FFIEC_031 = "FFIEC 031"  # banks with domestic and foreign offices (or >= $100B)
    FFIEC_041 = "FFIEC 041"  # banks with domestic offices only
    # Streamlined report for banks with domestic offices only and total assets under $5B.
    # 3,327 of the 4,394 filers at 2025-12-31 (CDR bulk Panel of Reporters, filing type 051).
    FFIEC_051 = "FFIEC 051"


_ALL_FORMS = frozenset(FilingForm)


class Operator(Enum):
    GT = ">"
    GE = ">="


class ThresholdUnit(Enum):
    """Unit of ``Condition.value``."""

    USD_THOUSANDS = "USD thousands"  # value is an amount; compared to the subject directly
    SHARE_OF_FIELD = "share of another field"  # value is a fraction; RHS = value * of_field


@dataclass(frozen=True)
class SameReport:
    """The condition is tested on the values in the same report (calendar-YTD for flows)."""


@dataclass(frozen=True)
class AnnualSizeTest:
    """The condition is tested on the ``test_quarter_month`` report of the previous calendar
    year and takes effect from the ``effective_from_quarter`` report. Once in effect it
    persists until the condition fails for ``cease_after_consecutive_quarters_below``
    consecutive quarter-ends (FFIEC 031/041 General Instructions, Shifts in Reporting
    Status). Evaluating it needs the institution's history, not just one row."""

    test_quarter_month: int
    effective_from_quarter: int
    cease_after_consecutive_quarters_below: int

    def __post_init__(self) -> None:
        if self.test_quarter_month not in _QUARTER_END:
            raise ValueError("AnnualSizeTest.test_quarter_month must be 3, 6, 9 or 12")
        if self.effective_from_quarter not in (1, 2, 3, 4):
            raise ValueError("AnnualSizeTest.effective_from_quarter must be 1-4")
        if self.cease_after_consecutive_quarters_below <= 0:
            raise ValueError("AnnualSizeTest.cease_after_consecutive_quarters_below must be > 0")


_QUARTER_END = {3: "March 31", 6: "June 30", 9: "September 30", 12: "December 31"}


@dataclass(frozen=True)
class Condition:
    """One explicit, evaluable comparison:  [abs](subject) <operator> RHS

    RHS is ``value`` (USD thousands) or ``value * of_field`` (SHARE_OF_FIELD). The
    condition applies on ``forms``; on any other form it does not constrain reporting.
    """

    subject: str  # SourceField identifier being compared
    operator: Operator
    value: int | Fraction
    unit: ThresholdUnit
    forms: frozenset[FilingForm]
    of_field: str | None = None  # required iff unit is SHARE_OF_FIELD
    absolute: bool = False  # compare abs(subject)
    timing: SameReport | AnnualSizeTest = SameReport()

    def __post_init__(self) -> None:
        if not isinstance(self.operator, Operator) or not isinstance(self.unit, ThresholdUnit):
            raise TypeError("Condition.operator / unit must be Operator / ThresholdUnit")
        if not self.forms or not self.forms <= _ALL_FORMS:
            raise ValueError("Condition.forms must be a non-empty set of FilingForm")
        if self.unit is ThresholdUnit.USD_THOUSANDS:
            if not isinstance(self.value, int) or self.value < 0 or self.of_field is not None:
                raise ValueError("USD_THOUSANDS: value must be a non-negative int, no of_field")
        else:
            if not isinstance(self.value, Fraction) or not 0 < self.value < 1:
                raise ValueError("SHARE_OF_FIELD: value must be a Fraction in (0, 1)")
            if not self.of_field:
                raise ValueError("SHARE_OF_FIELD: of_field is required")


@dataclass(frozen=True)
class AvailabilityRule:
    """A field is reported only when ALL ``conditions`` that apply to the filer's form hold.

    This is the single source for every threshold. Prose descriptions are rendered from it
    (``render_rule``), never written by hand.
    """

    conditions: tuple[Condition, ...]
    source_title: str
    source_url: str

    def __post_init__(self) -> None:
        if not self.conditions:
            raise ValueError("AvailabilityRule needs at least one condition")

    @property
    def forms(self) -> frozenset[FilingForm]:
        """Forms on which at least one condition constrains reporting."""
        return frozenset().union(*(c.forms for c in self.conditions))


# ---- prose, rendered from the structured rule (never hand-maintained) -------------------
def _forms_text(forms: frozenset[FilingForm]) -> str:
    return " and ".join(f.value for f in sorted(forms, key=lambda f: f.value))


def _usd_text(usd_thousands: int) -> str:
    dollars = usd_thousands * 1000
    text = f"${dollars:,}"
    if dollars and dollars % 1_000_000 == 0:
        text += f" (${dollars // 1_000_000:,} million)"
    return text


def _percent_text(share: Fraction) -> str:
    pct = share * 100
    return f"{pct.numerator}" if pct.denominator == 1 else f"{float(pct):g}"


def _condition_text(c: Condition) -> str:
    subject = f"abs({c.subject})" if c.absolute else c.subject
    verb = {Operator.GT: "is greater than", Operator.GE: "is at least"}[c.operator]
    if c.unit is ThresholdUnit.USD_THOUSANDS:
        assert isinstance(c.value, int)
        rhs = _usd_text(c.value)
    else:
        assert isinstance(c.value, Fraction)
        rhs = f"{_percent_text(c.value)} percent of {c.of_field}"
    text = f"{subject} {verb} {rhs} [{c.operator.value}]"
    if isinstance(c.timing, AnnualSizeTest):
        t = c.timing
        start = _QUARTER_END[t.effective_from_quarter * 3]
        text += (
            f", tested on the {_QUARTER_END[t.test_quarter_month]} report of the previous "
            f"calendar year; reporting begins with the {start} report and, once begun, "
            f"continues until the condition fails for {t.cease_after_consecutive_quarters_below} "
            "consecutive quarter-ends"
        )
    else:
        text += ", tested on the same report's amounts (calendar year-to-date for income items)"
    return text


def render_condition(c: Condition) -> str:
    """Human-readable statement of one condition, including the forms it applies to."""
    return f"on {_forms_text(c.forms)}: {_condition_text(c)}"


def render_rule(rule: AvailabilityRule) -> str:
    """Human-readable statement of ``rule``. The only way availability prose is produced."""
    parts = []
    for i, c in enumerate(rule.conditions, start=1):
        prefix = f"({i}) " if len(rule.conditions) > 1 else ""
        parts.append(f"{prefix}on {_forms_text(c.forms)}: {_condition_text(c)}")
    joined = " AND ".join(parts)
    lead = "BOTH " if len(parts) == 2 else ("ALL of " if len(parts) > 2 else "")
    text = f"Reported only when {lead}{joined}."
    unconstrained = _ALL_FORMS - rule.forms
    if unconstrained:
        text += f" Always reported on {_forms_text(frozenset(unconstrained))}."
    return f"{text} Source: {rule.source_title}."


@dataclass(frozen=True)
class SourceField:
    identifier: str
    source: Source
    schedule: str
    line_item: str
    codes: tuple[str, ...]
    description: str
    verified_url: str
    verification: Verification
    line_item_verified: bool
    todo: str = ""
    # No rule: the field is reported by every filer on the forms it exists on. With a rule:
    # the field is CONDITIONAL. It is reported only when the rule holds, so a missing value
    # means "not reported", never zero. Any metric using it must evaluate to null when the
    # condition is unmet, never over a partial formula. The rule is the single source;
    # ``availability_condition`` is rendered from it.
    availability_rule: AvailabilityRule | None = None
    # Call Report forms the field exists on. A field absent from a form is structurally
    # missing there (a true zero for the institution, e.g. no foreign offices), which is
    # different from CONDITIONAL. Empty for non-Call Report sources.
    forms: frozenset[FilingForm] = frozenset()
    # Zero-versus-null is a per-field property. True: on a form the field does not exist on,
    # its value is a true zero (e.g. no foreign offices on the FFIEC 041), so computations
    # use 0. False: absence is missing data and propagates null.
    zero_where_not_on_form: bool = False
    # Stored values that mean "no value" (e.g. the TCCP 999 'not offered' sentinel). They
    # are scrubbed to missing before any computation and never averaged.
    missing_sentinels: tuple[float, ...] = ()

    @property
    def is_conditional(self) -> bool:
        return self.availability_rule is not None

    @property
    def availability_condition(self) -> str:
        """Human-readable availability statement, rendered from ``availability_rule``."""
        return "" if self.availability_rule is None else render_rule(self.availability_rule)

    def __post_init__(self) -> None:
        if self.availability_rule is not None and not isinstance(
            self.availability_rule, AvailabilityRule
        ):
            raise TypeError(f"{self.identifier}: availability_rule must be an AvailabilityRule")
        if self.source is Source.CALL_REPORT:
            if not self.forms or not self.forms <= _ALL_FORMS:
                raise ValueError(f"{self.identifier}: Call Report fields must declare forms")
        elif self.forms:
            raise ValueError(f"{self.identifier}: only Call Report fields carry forms")
        if self.zero_where_not_on_form and self.forms == _ALL_FORMS:
            raise ValueError(f"{self.identifier}: zero_where_not_on_form needs a form subset")
        if not _SNAKE.match(self.identifier):
            raise ValueError(f"SourceField identifier must be snake_case: {self.identifier!r}")
        if not isinstance(self.source, Source):
            raise TypeError(f"{self.identifier}: source must be a Source, got {self.source!r}")
        if not isinstance(self.verification, Verification):
            raise TypeError(f"{self.identifier}: verification must be a Verification")
        if not isinstance(self.codes, tuple) or not self.codes:
            raise ValueError(f"{self.identifier}: codes must be a non-empty tuple")
        for name in ("schedule", "line_item", "description", "verified_url"):
            if not getattr(self, name).strip():
                raise ValueError(f"{self.identifier}: {name} must not be empty")
        needs_todo = self.verification is Verification.UNVERIFIED or not self.line_item_verified
        if needs_todo and not self.todo.strip():
            raise ValueError(f"{self.identifier}: anything unverified must carry a TODO")


# --- Verification sources ------------------------------------------------------
# Federal Reserve MDRM data dictionary (the FFIEC Call Report item dictionary),
# full CSV download, retrieved 2026-12-14. Every Call Report code below was looked
# up in this file and its current (end date 9999-12-31) row on FFIEC 031 and/or
# FFIEC 041 was checked against the intended quantity.
_MDRM = "https://www.federalreserve.gov/apps/mdrm/pdf/MDRM.zip"
_UBPR_P1 = (
    "https://cdr.ffiec.gov/CDRDownload/CDR/UserGuide/v191/"
    "FFIEC%20UBPR%20User%20Guide%20Summary%20Ratios--Page%201_2026-11-18.PDF"
)
_UBPR_P3 = (
    "https://cdr.ffiec.gov/CDRDownload/CDR/UserGuide/v191/"
    "FFIEC%20UBPR%20User%20Guide%20Noninterest%20Income%20and%20Expenses--Page%203_2026-11-18.PDF"
)
# FFIEC Call Report instructions (FFIEC 031 and 041), hosted by the FDIC. Text extracted
# and read 2026-12-14. RC-K revision dated 3-24; RI-E item 1 revision dated 6-18.
# RC-K prints separate FFIEC 041 / FFIEC 031 item-number columns where they differ.
_FDIC_RCK = (
    "https://www.fdic.gov/bank-financial-reports/ffiec-031-041-schedule-rc-k-quarterly-averages.pdf"
)
_FDIC_RIE = (
    "https://www.fdic.gov/resources/bankers/call-reports/crinst-031-041/2024/031-041-324-ri-e.pdf"
)
# CFPB TCCP: column headers checked in the release workbook itself; definitions in
# the web data dictionary (last modified 2026-11-18).
_TCCP_DATA = "https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_2025-12-31.xlsx"
_TCCP_DICT = (
    "https://www.consumerfinance.gov/data-research/credit-card-data/"
    "terms-credit-card-plans-survey/data-dictionary/"
)

_LINE_TODO = "Confirm the printed line number against the FFIEC report form."

# FFIEC CDR Call Report XBRL taxonomy, report date 2025-12-31 (version v293), one per form
# (FFIEC 031, 041 and 051), downloaded from the CDR bulk-data page 2026-12-14. Its
# reference linkbase (call-report0XX-2025-12-31-v293-ref.xml) states, for every MDRM code,
# the schedule, line and column it is reported on. This is the source for every line
# number below unless another URL is given. Codes and captions remain verified in MDRM.
_TAXONOMY = "https://cdr.ffiec.gov/public/PWS/DownloadBulkData.aspx"
# FFIEC 051 instructions, hosted by the FDIC: General Instructions (as of September 2026),
# Schedule RC-K and Schedule RI-E (as of December 2024). Read 2026-12-14.
_FDIC_051_GENINST = "https://www.fdic.gov/bank-financial-reports/051-926generalinst-final.pdf"
_FDIC_051_RCK = "https://www.fdic.gov/media/177891"
_FDIC_051_RIE = "https://www.fdic.gov/media/177941"

_V = Verification.VERIFIED
_U = Verification.UNVERIFIED
_CR = Source.CALL_REPORT


def _cr(
    identifier: str,
    schedule: str,
    line_item: str,
    codes: tuple[str, ...],
    description: str,
    *,
    line_ok: bool = True,
    verification: Verification = _V,
    todo: str = "",
    url: str = _TAXONOMY,
    rule: AvailabilityRule | None = None,
    forms: frozenset[FilingForm] = _ALL_FORMS,
    zero_off_form: bool = False,
    sentinels: tuple[float, ...] = (),
) -> SourceField:
    if not line_ok:
        todo = f"{todo} {_LINE_TODO}".strip()
    return SourceField(
        identifier=identifier,
        source=_CR,
        schedule=schedule,
        line_item=line_item,
        codes=codes,
        description=description,
        verified_url=url,
        verification=verification,
        line_item_verified=line_ok,
        todo=todo,
        availability_rule=rule,
        forms=forms,
        zero_where_not_on_form=zero_off_form,
        missing_sentinels=sentinels,
    )


# FFIEC 031/041 General Instructions (September 2026), "Shifts in Reporting Status".
_FDIC_GENINST = (
    "https://www.fdic.gov/bank-financial-reports/"
    "ffiec-031-and-041-general-instructions-september-2026.pdf"
)
_ONLY_031 = frozenset({FilingForm.FFIEC_031})


_FIELDS: tuple[SourceField, ...] = (
    # ---- Schedule RC: balance sheet -------------------------------------------
    _cr(
        "cr_total_assets",
        "Schedule RC",
        "item 12",
        ("RCFD2170", "RCON2170"),
        "Total assets (MDRM 2170 'TOTAL ASSETS'). RCFD on FFIEC 031, RCON on 041 and 051.",
    ),
    _cr(
        "cr_total_loans_and_leases",
        "Schedule RC-C Part I",
        "item 12 (031: column A consolidated, column B domestic; 041: column B; 051: column A)",
        ("RCFD2122", "RCON2122"),
        "Total loans and leases, net of unearned income (MDRM 2122). RCFD on 031, RCON on 041 "
        "and 051.",
    ),
    _cr(
        "cr_card_loans",
        "Schedule RC-C Part I",
        "item 6.a",
        ("RCFDB538", "RCONB538"),
        "Consumer loans: credit cards (MDRM B538). RCFD on 031 (consolidated), RCON on 041 "
        "and 051.",
    ),
    _cr(
        "cr_deposits_domestic",
        "Schedule RC",
        "item 13.a",
        ("RCON2200",),
        "Total deposits (MDRM 2200). In domestic offices on FFIEC 031; all deposits on 041 "
        "and 051.",
    ),
    _cr(
        "cr_deposits_foreign",
        "Schedule RC",
        "item 13.b",
        ("RCFN2200",),
        "Total deposits in foreign offices, Edge and Agreement subsidiaries, and IBFs "
        "(MDRM RCFN2200). Exists on FFIEC 031 only; absent (treat as 0) for 041 and 051 "
        "filers. A 031 filer without foreign offices leaves it blank (see "
        "sources.call_report for how that blank is resolved).",
        forms=_ONLY_031,
        zero_off_form=True,
    ),
    _cr(
        "cr_allowance_loans_leases",
        "Schedule RC",
        "item 4.c",
        ("RCFD3123", "RCON3123"),
        "Allowance for credit losses on loans and leases (MDRM 3123, caption still "
        "'ALLOWANCE FOR LOAN AND LEASE LOSSES'; ASU 2016-13 effective for all filers by "
        "2023-12-31). RCFD on 031, RCON on 041 and 051.",
    ),
    # ---- Schedule RC-N: past due and nonaccrual ---------------------------------
    _cr(
        "cr_card_pd_30_89",
        "Schedule RC-N",
        "item 5.a, column A",
        ("RCFDB575", "RCONB575"),
        "Credit cards past due 30 through 89 days and still accruing (MDRM B575).",
    ),
    _cr(
        "cr_card_pd_90_plus",
        "Schedule RC-N",
        "item 5.a, column B",
        ("RCFDB576", "RCONB576"),
        "Credit cards past due 90 days or more and still accruing (MDRM B576).",
    ),
    _cr(
        "cr_card_nonaccrual",
        "Schedule RC-N",
        "item 5.a, column C",
        ("RCFDB577", "RCONB577"),
        "Credit cards in nonaccrual status (MDRM B577).",
    ),
    # ---- Schedule RC-K: quarterly averages -------------------------------------
    # Line numbers verified against the RC-K instructions (_FDIC_RCK). Where the 041 and
    # 031 numbering differ, both are given. Codes verified in MDRM: B561, 3485, B563, HK16
    # and HK17 exist only as RCON (no RCFD variant on either form), consistent with the
    # instructions' "(in domestic offices)" captions.
    _cr(
        "cr_avg_total_assets",
        "Schedule RC-K",
        "item 9",
        ("RCFD3368", "RCON3368"),
        "Quarterly average of total assets (MDRM 3368). RCFD on 031, RCON on 041 and 051.",
        url=_FDIC_RCK,
    ),
    _cr(
        "cr_avg_card_loans",
        "Schedule RC-K",
        "FFIEC 041 and 051 item 6.d.(1); FFIEC 031 item 6.a.(5)(a)",
        ("RCONB561",),
        "Quarterly average of credit card loans in domestic offices (MDRM RCONB561), as "
        "defined for Schedule RC-C, part I, item 6.a, column B. No RCFD variant exists: this "
        "average is domestic-offices only on every form.",
        url=_FDIC_RCK,
    ),
    _cr(
        "cr_avg_ib_transaction_accounts",
        "Schedule RC-K",
        "item 10",
        ("RCON3485",),
        "Quarterly average of interest-bearing transaction accounts in domestic offices "
        "(interest-bearing demand, NOW, ATS, telephone and preauthorized transfer accounts) "
        "(MDRM RCON3485).",
        url=_FDIC_RCK,
    ),
    _cr(
        "cr_avg_savings_deposits",
        "Schedule RC-K",
        "item 11.a",
        ("RCONB563",),
        "Quarterly average of savings deposits incl. MMDAs, domestic offices (MDRM RCONB563).",
        url=_FDIC_RCK,
    ),
    _cr(
        "cr_avg_time_deposits_le_250k",
        "Schedule RC-K",
        "item 11.b",
        ("RCONHK16",),
        "Quarterly average of time deposits of $250,000 or less, domestic offices, as defined "
        "for RC-E (part I) Memorandum items 2.b and 2.c (MDRM RCONHK16, from 2017-03-31). "
        "This is the RC-K average, not an RC-E balance.",
        url=_FDIC_RCK,
    ),
    _cr(
        "cr_avg_time_deposits_gt_250k",
        "Schedule RC-K",
        "item 11.c",
        ("RCONHK17",),
        "Quarterly average of time deposits of more than $250,000, domestic offices, as "
        "defined for RC-E (part I) Memorandum item 2.d (MDRM RCONHK17, from 2017-03-31). This "
        "is the RC-K average, not the RC-E balance (which is RCON J474).",
        url=_FDIC_RCK,
    ),
    _cr(
        "cr_avg_ib_deposits_foreign",
        "Schedule RC-K",
        "FFIEC 031 item 12 (not on FFIEC 041 or 051)",
        ("RCFN3404",),
        "Quarterly average of interest-bearing deposits in foreign offices, Edge and "
        "Agreement subsidiaries, and IBFs (MDRM RCFN3404). FFIEC 031 only; 0 for 041 and 051 "
        "filers. A 031 filer without foreign offices leaves it blank (see "
        "sources.call_report).",
        url=_FDIC_RCK,
        forms=_ONLY_031,
        zero_off_form=True,
    ),
    _cr(
        "cr_avg_fed_funds_purchased_repos",
        "Schedule RC-K",
        "FFIEC 041 and 051 item 12; FFIEC 031 item 13",
        ("RCFD3353", "RCON3353"),
        "Quarterly average of federal funds purchased and securities sold under agreements "
        "to repurchase (MDRM 3353).",
        url=_FDIC_RCK,
    ),
    _cr(
        "cr_avg_other_borrowed_money",
        "Schedule RC-K",
        "FFIEC 041 and 051 item 13; FFIEC 031 item 14",
        ("RCFD3355", "RCON3355"),
        "Quarterly average of the fully consolidated bank's other borrowed money (MDRM 3355). "
        "On the FFIEC 041 and 051 this item is completed only by banks meeting a total-assets "
        "size test (see availability_rule).",
        url=_FDIC_RCK,
        rule=AvailabilityRule(
            conditions=(
                Condition(
                    subject="cr_total_assets",
                    operator=Operator.GE,
                    value=100_000,
                    unit=ThresholdUnit.USD_THOUSANDS,
                    forms=frozenset({FilingForm.FFIEC_041, FilingForm.FFIEC_051}),
                    timing=AnnualSizeTest(
                        test_quarter_month=6,
                        effective_from_quarter=1,
                        cease_after_consecutive_quarters_below=4,
                    ),
                ),
            ),
            source_title=(
                "FFIEC 031/041 and FFIEC 051 General Instructions, Shifts in Reporting Status"
            ),
            source_url=_FDIC_GENINST,
        ),
    ),
    # ---- Schedule RI: income statement (calendar year-to-date flows) -----------
    _cr(
        "cr_interest_income_card_loans",
        "Schedule RI",
        "FFIEC 041 and 051 item 1.a.(3)(a); FFIEC 031 item 1.a.(1)(d)(1)",
        ("RIADB485",),
        "Interest and fee income on credit card loans, calendar YTD (MDRM RIADB485). On the "
        "FFIEC 031 the line sits under 1.a.(1), 'loans in domestic offices', so it excludes "
        "foreign-office card interest; on the 041 and 051 every office is domestic.",
    ),
    _cr(
        "cr_total_interest_expense",
        "Schedule RI",
        "item 2.e",
        ("RIAD4073",),
        "Total interest expense, calendar YTD (MDRM 4073).",
    ),
    _cr(
        "cr_net_interest_income",
        "Schedule RI",
        "item 3",
        ("RIAD4074",),
        "Net interest income, calendar YTD (MDRM 4074).",
    ),
    _cr(
        "cr_provisions_for_credit_losses",
        "Schedule RI",
        "item 4",
        ("RIADJJ33",),
        "Provisions for credit losses on financial assets, calendar YTD (MDRM JJ33, from "
        "2019-03-31; earlier periods used RIAD4230).",
    ),
    _cr(
        "cr_other_noninterest_income",
        "Schedule RI",
        "item 5.l",
        ("RIADB497",),
        "Other noninterest income, calendar YTD (MDRM B497). Interchange fees are folded "
        "into this item; RI-E item 1 itemizes components above the disclosure threshold. "
        "MDRM's B497 description states a superseded 1-percent threshold: do not use it.",
        url=_FDIC_RIE,
    ),
    _cr(
        "cr_total_noninterest_income",
        "Schedule RI",
        "item 5.m",
        ("RIAD4079",),
        "Total noninterest income, calendar YTD (MDRM 4079).",
    ),
    _cr(
        "cr_salaries_and_benefits",
        "Schedule RI",
        "item 7.a",
        ("RIAD4135",),
        "Salaries and employee benefits, calendar YTD (MDRM 4135).",
    ),
    _cr(
        "cr_total_noninterest_expense",
        "Schedule RI",
        "item 7.e",
        ("RIAD4093",),
        "Total noninterest expense, calendar YTD (MDRM 4093).",
    ),
    _cr(
        "cr_net_income",
        "Schedule RI",
        "item 14",
        ("RIAD4340",),
        "Net income (loss) attributable to the bank, calendar YTD (MDRM 4340).",
    ),
    _cr(
        "cr_fte_employees",
        "Schedule RI Memoranda",
        "Memorandum item 5",
        ("RIAD4150",),
        "Number of full-time equivalent employees at end of current period (MDRM 4150).",
    ),
    # ---- Schedule RI-B / RI-E -------------------------------------------------
    _cr(
        "cr_card_chargeoffs",
        "Schedule RI-B Part I",
        "item 5.a (credit cards), column A",
        ("RIADB514",),
        "Charge-offs on credit card loans, calendar YTD (MDRM B514).",
    ),
    _cr(
        "cr_card_recoveries",
        "Schedule RI-B Part I",
        "item 5.a (credit cards), column B",
        ("RIADB515",),
        "Recoveries on credit card loans, calendar YTD (MDRM B515).",
    ),
    _cr(
        "cr_interchange_fees",
        "Schedule RI-E",
        "item 1.f, 'Bank card and credit card interchange fees'",
        ("RIADF555",),
        "Bank card and credit card interchange fees, calendar YTD (MDRM F555, from "
        "2008-03-31). Itemized only above the RI-E disclosure threshold; may be negative "
        "(net losses are reported with a minus sign); includes debit ('bank card') "
        "interchange as well as credit card interchange. On the FFIEC 051, RI-E items 1 and "
        "2 are collected annually, in the December report only (FFIEC 051 General "
        "Instructions); in other quarters a 051 filer reports nothing here. "
        "A stored 0 means 'not itemized', never a disclosed amount: 0 can never meet the "
        "absolute-amount condition of availability_rule, so it is never a required "
        "disclosure, and the CDR bulk "
        "file writes 0 into every RI-E item 1 line a 051 filer did not itemize (at "
        "2025-12-31 all ten item-1 lines are non-null for all 3,327 051 filers, and 1,564 "
        "of the 1,607 zeros in this line sit beside a non-zero RI item 5.l).",
        url=_FDIC_RIE,
        sentinels=(0.0,),
        rule=AvailabilityRule(
            conditions=(
                Condition(
                    subject="cr_interchange_fees",
                    operator=Operator.GT,
                    value=100,
                    unit=ThresholdUnit.USD_THOUSANDS,
                    forms=_ALL_FORMS,
                    absolute=True,
                ),
                Condition(
                    subject="cr_interchange_fees",
                    operator=Operator.GT,
                    value=Fraction(7, 100),
                    unit=ThresholdUnit.SHARE_OF_FIELD,
                    of_field="cr_other_noninterest_income",
                    forms=_ALL_FORMS,
                    absolute=True,
                ),
            ),
            source_title=("FFIEC 031/041 and FFIEC 051 Schedule RI-E instructions, item 1"),
            source_url=_FDIC_RIE,
        ),
    ),
    # ---- UBPR ------------------------------------------------------------------
    SourceField(
        identifier="ubpr_net_interest_margin",
        source=Source.UBPR,
        schedule="UBPR User's Guide, Summary Ratios--Page 1",
        line_item="line 21 'Net Int Inc-TE to Avg Earn Assets'",
        codes=("UBPRE018",),
        description=(
            "Net Interest Income (TE) as a percent of Average Earning Assets. FFIEC formula "
            "PCTOFANN(UBPR4074, UBPRD362): annualized, in percent."
        ),
        verified_url=_UBPR_P1,
        verification=_V,
        line_item_verified=True,
    ),
    SourceField(
        identifier="ubpr_efficiency_ratio",
        source=Source.UBPR,
        schedule="UBPR User's Guide, Noninterest Income and Expenses--Page 3",
        line_item="line 32 'Efficiency Ratio'",
        codes=("UBPRE088",),
        description=(
            "Total Overhead Expense expressed as a percentage of Net Interest Income (TE) plus "
            "Noninterest Income. FFIEC formula PCTOF(UBPRE037, UBPRE036): in percent."
        ),
        verified_url=_UBPR_P3,
        verification=_V,
        line_item_verified=True,
    ),
    # ---- CFPB TCCP -------------------------------------------------------------
    SourceField(
        identifier="tccp_institution_name",
        source=Source.TCCP,
        schedule="TCCP survey data, sheet 'TCCP Survey'",
        line_item="column 'Institution Name'",
        codes=("Institution Name",),
        description=(
            "Institution issuing the card (text). TCCP carries no RSSD/FDIC/NCUA identifier; "
            "linking to Call Report filers needs a name crosswalk."
        ),
        verified_url=_TCCP_DICT,
        verification=_V,
        line_item_verified=True,
    ),
    SourceField(
        identifier="tccp_product_name",
        source=Source.TCCP,
        schedule="TCCP survey data, sheet 'TCCP Survey'",
        line_item="column 'Product Name'",
        codes=("Product Name",),
        description=(
            "Marketing or brand name of the card product. The release workbook header is "
            "'Product Name'; the web data dictionary calls the same field 'Card Name'."
        ),
        verified_url=_TCCP_DATA,
        verification=_V,
        line_item_verified=True,
    ),
    SourceField(
        identifier="tccp_report_date",
        source=Source.TCCP,
        schedule="TCCP survey data, sheet 'TCCP Survey'",
        line_item="column 'Report Date'",
        codes=("Report Date",),
        description=(
            "Date as of which data is accurate; the survey collects data for the 6 months "
            "prior to this date (semiannual: June 30 and December 31)."
        ),
        verified_url=_TCCP_DICT,
        verification=_V,
        line_item_verified=True,
    ),
    SourceField(
        identifier="tccp_purchase_apr_median",
        source=Source.TCCP,
        schedule="TCCP survey data, sheet 'TCCP Survey'",
        line_item="column 'Purchase APR median'",
        codes=("Purchase APR median",),
        description=(
            "Purchase APR in the column headed 'Purchase APR median', stored as a decimal "
            "fraction (e.g. 0.2524). Not defined in the CFPB web data dictionary. In the "
            "2025-12-31 release the neighbouring columns run 'Purchase APR no score', 'poor', "
            "'good', 'great', 'min', 'median', 'max'. The only value >= 1 in any of these "
            "columns is 9.99, i.e. the 999 'not offered' sentinel stored as a fraction."
        ),
        verified_url=_TCCP_DATA,
        verification=_U,
        todo=(
            "TODO 1 (meaning, still undocumented by CFPB): what 'Purchase APR median' is a "
            "median OF. Resolved in M4 against the 2025-12-31 workbook: it is NOT computed "
            "from the four credit-score tier columns. It is present for all 229 products "
            "whose APR does not vary by credit tier, which have no tier APRs at all; among "
            "tiered products it equals the median of the tier APRs in only 107 of 370. It "
            "lies within the product's own [min, max] in all 599 rows without a sentinel, so "
            "it is an issuer-reported point inside the product's APR range (accounts, offers "
            "or the disclosed range: unknown). CFPB's data dictionary defines only a single "
            "'Purchase APR'; the survey user guide link returned 404 (checked 2026-12-14). "
            "TODO 2 (sentinel): 999 is the issuer-entered 'not offered to this credit tier' "
            "value; it appears as 9.99 in this column (26 rows) and the tier columns, never in "
            "min or max. It is scrubbed to missing, never averaged or medianed."
        ),
        line_item_verified=True,
        # 999 as entered; 9.99 as it appears in the 2025-12-31 release (stored as a fraction).
        missing_sentinels=(9.99, 999.0),
    ),
    SourceField(
        identifier="tccp_periodic_fee_type",
        source=Source.TCCP,
        schedule="TCCP survey data, sheet 'TCCP Survey'",
        line_item="column 'Periodic Fee Type'",
        codes=("Periodic Fee Type",),
        description=(
            "Type of periodic fee charged; multiple selection of Annual, Monthly, Weekly, Other "
            "(semicolon-separated in the release file, e.g. 'Annual; Other'). Blank if none."
        ),
        verified_url=_TCCP_DICT,
        verification=_V,
        line_item_verified=True,
    ),
    SourceField(
        identifier="tccp_annual_fee",
        source=Source.TCCP,
        schedule="TCCP survey data, sheet 'TCCP Survey'",
        line_item="column 'Annual Fee'",
        codes=("Annual Fee",),
        description="Amount of fee that is charged every year, in dollars.",
        verified_url=_TCCP_DICT,
        verification=_V,
        line_item_verified=True,
    ),
)


def _index(fields: tuple[SourceField, ...]) -> MappingProxyType[str, SourceField]:
    out: dict[str, SourceField] = {}
    for f in fields:
        if f.identifier in out:
            raise ValueError(f"duplicate SourceField identifier: {f.identifier}")
        out[f.identifier] = f
    for f in fields:  # every condition must point at declared fields
        for c in f.availability_rule.conditions if f.availability_rule else ():
            for ref in (c.subject, c.of_field):
                if ref is not None and ref not in out:
                    raise ValueError(f"{f.identifier}: condition references unknown {ref}")
    return MappingProxyType(out)


FIELDS: MappingProxyType[str, SourceField] = _index(_FIELDS)


# ---- RC-C Part I loan categories (M5.1: loan-mix Herfindahl for peer grouping) ------------
@dataclass(frozen=True)
class LoanCategory:
    """One RC-C Part I loan category, as the sum of the listed codes on each form.

    The forms itemize RC-C Part I at different depths (e.g. C&I is RCON1766 on the FFIEC
    041 and 051 but RCFD1763 + RCFD1764 on the 031), so a category is declared per form.
    On the FFIEC 031 the consolidated column A is used, matching cr_total_loans_and_leases
    (RCFD2122). Real-estate categories carry ``codes_031_total_only``: in the 2025-12-31 file,
    29 of the 80 FFIEC 031 filers report the column A real-estate total RCFD1410 and leave
    the column A sub-items blank (the other 51 do the reverse; no filer reports both). For
    those 29, real estate is split with the domestic column B sub-items, and the rest of
    RCFD1410 is the category ``re_foreign_offices``. The FFIEC instruction that decides which
    variant a filer uses was not located; the handling is verified by the identity below.

    Verification: every code is in MDRM (current row; caption checked) and in the FFIEC CDR
    XBRL taxonomy (v293, 2025-12-31) reference linkbase at the line and column given. The
    categories partition total loans: for every filer at 2025-12-31 (4,394 of 4,394)
    sum(categories) - unearned income (RC-C 11) == total loans (RC-C 12), exactly.
    """

    identifier: str
    line_item: str
    codes: MappingProxyType[FilingForm, tuple[str, ...]]
    description: str
    verified_url: str
    codes_031_total_only: tuple[str, ...] | None = None


def _cat(
    identifier: str,
    line_item: str,
    f031: tuple[str, ...],
    f041: tuple[str, ...],
    f051: tuple[str, ...],
    description: str,
    total_only_031: tuple[str, ...] | None = None,
) -> LoanCategory:
    return LoanCategory(
        identifier=identifier,
        line_item=line_item,
        codes=MappingProxyType(
            {FilingForm.FFIEC_031: f031, FilingForm.FFIEC_041: f041, FilingForm.FFIEC_051: f051}
        ),
        description=description,
        verified_url=_TAXONOMY,
        codes_031_total_only=total_only_031,
    )


LOAN_CATEGORIES: tuple[LoanCategory, ...] = (
    _cat(
        "re_construction",
        "item 1.a.(1)-(2)",
        ("RCFDF158", "RCFDF159"),
        ("RCONF158", "RCONF159"),
        ("RCONF158", "RCONF159"),
        "Construction, land development and other land loans: 1-4 family residential "
        "construction (F158) and other construction and land (F159).",
        ("RCONF158", "RCONF159"),
    ),
    _cat(
        "re_farmland",
        "item 1.b",
        ("RCFD1420",),
        ("RCON1420",),
        ("RCON1420",),
        "Loans secured by farmland (1420).",
        ("RCON1420",),
    ),
    _cat(
        "re_1to4_family",
        "item 1.c.(1)-(2)(b)",
        ("RCFD1797", "RCFD5367", "RCFD5368"),
        ("RCON1797", "RCON5367", "RCON5368"),
        ("RCON1797", "RCON5367", "RCON5368"),
        "Loans secured by 1-4 family residential properties: revolving open-end (1797), "
        "closed-end first liens (5367) and junior liens (5368).",
        ("RCON1797", "RCON5367", "RCON5368"),
    ),
    _cat(
        "re_multifamily",
        "item 1.d",
        ("RCFD1460",),
        ("RCON1460",),
        ("RCON1460",),
        "Loans secured by multifamily (5 or more) residential properties (1460).",
        ("RCON1460",),
    ),
    _cat(
        "re_nonfarm_nonresidential",
        "item 1.e.(1)-(2)",
        ("RCFDF160", "RCFDF161"),
        ("RCONF160", "RCONF161"),
        ("RCONF160", "RCONF161"),
        "Loans secured by owner-occupied (F160) and other (F161) nonfarm nonresidential "
        "properties.",
        ("RCONF160", "RCONF161"),
    ),
    _cat(
        "depository_institutions",
        "FFIEC 031 items 2.a.(1), 2.a.(2), 2.b, 2.c.(1), 2.c.(2); FFIEC 041 and 051 item 2",
        ("RCFDB532", "RCFDB533", "RCFDB534", "RCFDB536", "RCFDB537"),
        ("RCON1288",),
        ("RCON1288",),
        "Loans to depository institutions and acceptances of other banks.",
    ),
    _cat(
        "agricultural",
        "item 3",
        ("RCFD1590",),
        ("RCON1590",),
        ("RCON1590",),
        "Loans to finance agricultural production and other loans to farmers (1590).",
    ),
    _cat(
        "commercial_industrial",
        "FFIEC 031 items 4.a-4.b; FFIEC 041 and 051 item 4",
        ("RCFD1763", "RCFD1764"),
        ("RCON1766",),
        ("RCON1766",),
        "Commercial and industrial loans (031: to U.S. 1763 and non-U.S. 1764 addressees).",
    ),
    _cat(
        "credit_card",
        "item 6.a",
        ("RCFDB538",),
        ("RCONB538",),
        ("RCONB538",),
        "Consumer loans: credit cards (B538).",
    ),
    _cat(
        "other_revolving",
        "item 6.b",
        ("RCFDB539",),
        ("RCONB539",),
        ("RCONB539",),
        "Consumer loans: other revolving credit plans (B539).",
    ),
    _cat(
        "auto",
        "item 6.c",
        ("RCFDK137",),
        ("RCONK137",),
        ("RCONK137",),
        "Consumer loans: automobile loans (K137).",
    ),
    _cat(
        "other_consumer",
        "item 6.d",
        ("RCFDK207",),
        ("RCONK207",),
        ("RCONK207",),
        "Consumer loans: other consumer loans (K207).",
    ),
    _cat(
        "foreign_governments",
        "FFIEC 031 item 7 (not on the FFIEC 041 or 051)",
        ("RCFD2081",),
        (),
        (),
        "Loans to foreign governments and official institutions (2081).",
    ),
    _cat(
        "states_political_subdivisions",
        "item 8",
        ("RCFD2107",),
        ("RCON2107",),
        ("RCON2107",),
        "Obligations (other than securities and leases) of states and political "
        "subdivisions in the U.S. (2107).",
    ),
    _cat(
        "other_loans",
        "FFIEC 031 items 9.a, 9.b.(1), 9.b.(2); FFIEC 041 and 051 items 9.a, 9.b",
        ("RCFDJ454", "RCFD1545", "RCFDJ451"),
        ("RCONJ454", "RCONJ464"),
        ("RCONJ454", "RCONJ464"),
        "Loans to nondepository financial institutions (J454) and all other loans (031: "
        "loans for purchasing or carrying securities 1545 and all other J451; 041/051: J464).",
    ),
    _cat(
        "leases",
        "FFIEC 031 items 10.a-10.b; FFIEC 041 and 051 item 10",
        ("RCFDF162", "RCFDF163"),
        ("RCON2165",),
        ("RCON2165",),
        "Lease financing receivables (031: to individuals F162 and all other F163).",
    ),
)
# For FFIEC 031 filers reporting only the column A real-estate total: RCFD1410 (item 1,
# column A) minus the domestic column B real-estate sub-items is real estate in foreign
# offices (zero for 25 of the 29 such filers at 2025-12-31).
RE_TOTAL_031 = "RCFD1410"
RE_FOREIGN_OFFICES = "re_foreign_offices"
LOAN_UNEARNED_INCOME = {
    FilingForm.FFIEC_031: "RCFD2123",
    FilingForm.FFIEC_041: "RCON2123",
    FilingForm.FFIEC_051: "RCON2123",
}
LOAN_TOTAL = {
    FilingForm.FFIEC_031: "RCFD2122",
    FilingForm.FFIEC_041: "RCON2122",
    FilingForm.FFIEC_051: "RCON2122",
}
