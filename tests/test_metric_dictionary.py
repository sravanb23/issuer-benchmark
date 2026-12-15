"""Acceptance tests for the metric dictionary (M1)."""

from __future__ import annotations

import dataclasses
import re
from enum import Enum
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest

from issuer_benchmark.cli import main, render_metrics_markdown
from issuer_benchmark.metrics import (
    METRICS,
    Disclosure,
    Family,
    Metric,
    Periodicity,
    Source,
    Unit,
    by_family,
    by_source,
)
from issuer_benchmark.schema import (
    FIELDS,
    AnnualSizeTest,
    AvailabilityRule,
    Condition,
    FilingForm,
    Operator,
    SameReport,
    SourceField,
    ThresholdUnit,
    Verification,
    render_rule,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
METRICS_DOC = REPO_ROOT / "docs" / "metrics.md"
SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")

# The decided list. Adding, dropping or renaming a metric must fail this test.
EXPECTED: dict[Family, tuple[str, ...]] = {
    Family.SCALE_MIX: (
        "total_assets",
        "card_loans",
        "card_share_of_loans",
        "deposits_to_assets",
    ),
    Family.REVENUE: (
        "net_interest_margin",
        "card_interest_yield",
        "interchange_yield",
        "noninterest_income_to_avg_assets",
        "total_revenue_yield",
    ),
    Family.CREDIT: (
        "card_net_chargeoff_rate",
        "card_delinquency_30_89",
        "card_nonaccrual_and_90_plus",
        "allowance_coverage",
        "provision_to_avg_assets",
    ),
    Family.EFFICIENCY: (
        "efficiency_ratio",
        "noninterest_expense_to_avg_assets",
        "salary_expense_to_avg_assets",
        "assets_per_employee",
    ),
    Family.FUNDING_PROFIT: ("cost_of_funds", "return_on_assets"),
    Family.PRICING: ("median_purchase_apr", "annual_fee_prevalence"),
}


def _valid_kwargs(**overrides: object) -> dict[str, object]:
    base = dataclasses.asdict(METRICS["total_assets"])
    base.update(overrides)
    return base


# 1 -------------------------------------------------------------------------------
def test_exactly_22_metrics() -> None:
    assert len(METRICS) == 22


def test_metric_set_and_families_are_the_decided_ones() -> None:
    assert {f: tuple(m.key for m in by_family(f)) for f in Family} == EXPECTED


# 2 -------------------------------------------------------------------------------
def test_keys_unique_and_snake_case() -> None:
    keys = [m.key for m in METRICS.values()]
    assert len(keys) == len(set(keys))
    assert list(METRICS) == keys  # mapping key == Metric.key
    bad = [k for k in keys if not SNAKE.match(k)]
    assert not bad, bad


# 3 -------------------------------------------------------------------------------
@pytest.mark.parametrize("key", list(METRICS))
def test_every_attribute_populated(key: str) -> None:
    m = METRICS[key]
    names = {f.name for f in dataclasses.fields(Metric)}
    assert names == {
        "key",
        "label",
        "family",
        "formula",
        "source_fields",
        "source",
        "unit",
        "periodicity",
        "disclosure",
        "higher_is_better",
        "notes",
        "eligibility",  # added in M3.1; None means meaningful for every institution
    }
    for name in names:
        value = getattr(m, name)
        if name == "higher_is_better":
            assert value is None or isinstance(value, bool)
            continue
        if name == "eligibility":
            continue  # optional by design; validated in __post_init__
        assert value is not None, name
        if isinstance(value, str):
            assert value.strip(), f"{key}.{name} is empty"
        if isinstance(value, tuple):
            assert value, f"{key}.{name} is an empty tuple"


def test_empty_values_are_rejected_at_construction() -> None:
    with pytest.raises(ValueError):
        Metric(**_valid_kwargs(notes="  "))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Metric(**_valid_kwargs(source_fields=()))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Metric(**_valid_kwargs(key="TotalAssets"))  # type: ignore[arg-type]


def test_metrics_are_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        METRICS["total_assets"].label = "x"  # type: ignore[misc]
    with pytest.raises(TypeError):
        METRICS["new"] = METRICS["total_assets"]  # type: ignore[index]


# 4 -------------------------------------------------------------------------------
def test_every_source_field_is_declared() -> None:
    missing = {(m.key, f) for m in METRICS.values() for f in m.source_fields if f not in FIELDS}
    assert not missing, sorted(missing)


def test_formula_identifiers_are_listed_in_source_fields() -> None:
    for m in METRICS.values():
        named = set(re.findall(r"\b(?:cr|ubpr|tccp)_[a-z0-9_]+\b", m.formula))
        assert named <= set(m.source_fields), (m.key, named - set(m.source_fields))


def test_field_source_matches_metric_source() -> None:
    for m in METRICS.values():
        for f in m.source_fields:
            assert FIELDS[f].source is m.source, (m.key, f)


# 5 -------------------------------------------------------------------------------
def test_no_orphan_source_fields() -> None:
    used = {f for m in METRICS.values() for f in m.source_fields}
    orphans = set(FIELDS) - used
    assert not orphans, sorted(orphans)


# 6 -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "key", [m.key for m in METRICS.values() if m.source in (Source.CALL_REPORT, Source.UBPR)]
)
def test_call_report_and_ubpr_metrics_declare_schedule_reference(key: str) -> None:
    for ident in METRICS[key].source_fields:
        f = FIELDS[ident]
        assert f.schedule.strip(), (key, ident)
        assert f.line_item.strip(), (key, ident)
        if f.source is Source.CALL_REPORT:
            assert re.match(r"^Schedule R[A-Z\-]*", f.schedule), (key, ident, f.schedule)
        else:
            assert "UBPR" in f.schedule and f.codes[0].startswith("UBPR"), (key, ident)


# 7 -------------------------------------------------------------------------------
def test_interchange_yield_is_the_only_threshold_gated_metric() -> None:
    gated = [m.key for m in METRICS.values() if m.disclosure is Disclosure.THRESHOLD_GATED]
    assert gated == ["interchange_yield"]
    notes = METRICS["interchange_yield"].notes
    assert "$100,000" in notes
    assert "7 percent" in notes
    assert "BOTH" in notes and "AND" in notes  # both conditions, not either


# 8 -------------------------------------------------------------------------------
def test_pricing_family_is_exactly_the_two_tccp_metrics() -> None:
    pricing = by_family(Family.PRICING)
    assert {m.key for m in pricing} == {"median_purchase_apr", "annual_fee_prevalence"}
    assert by_source(Source.TCCP) == pricing
    assert all(m.disclosure is Disclosure.SURVEY_OPTIONAL for m in pricing)


# 9 -------------------------------------------------------------------------------
def test_enum_members_are_exactly_the_decided_ones() -> None:
    assert {e.name for e in Family} == {
        "SCALE_MIX",
        "REVENUE",
        "CREDIT",
        "EFFICIENCY",
        "FUNDING_PROFIT",
        "PRICING",
    }
    assert {e.name for e in Source} == {"CALL_REPORT", "UBPR", "Y9C", "TCCP"}
    assert {e.name for e in Unit} == {
        "USD_THOUSANDS",
        "RATIO",
        "PERCENT",
        "BPS",
        "COUNT",
        "YEARS",
    }
    assert {e.name for e in Periodicity} == {
        "POINT_IN_TIME",
        "FLOW_QUARTERLY",
        "FLOW_ANNUALIZED",
    }
    assert {e.name for e in Disclosure} == {
        "ALWAYS_REPORTED",
        "THRESHOLD_GATED",
        "SURVEY_OPTIONAL",
        "CONDITIONAL",  # added in M1.2 for reporting-threshold availability
    }


def test_every_metric_carries_enum_members() -> None:
    for m in METRICS.values():
        assert isinstance(m.family, Family)
        assert isinstance(m.source, Source)
        assert isinstance(m.unit, Unit)
        assert isinstance(m.periodicity, Periodicity)
        assert isinstance(m.disclosure, Disclosure)


class _Rogue(Enum):
    MARKETING = "marketing"


@pytest.mark.parametrize(
    "override",
    [
        {"family": "CREDIT"},
        {"family": _Rogue.MARKETING},
        {"source": "CALL_REPORT"},
        {"source": _Rogue.MARKETING},
        {"unit": "percent"},
        {"periodicity": None},
        {"disclosure": 1},
    ],
)
def test_values_outside_the_enums_are_rejected(override: dict[str, object]) -> None:
    with pytest.raises(TypeError):
        Metric(**_valid_kwargs(**override))  # type: ignore[arg-type]


# 10 ------------------------------------------------------------------------------
def test_metrics_doc_regenerates_byte_identically() -> None:
    assert METRICS_DOC.read_bytes() == render_metrics_markdown().encode("utf-8"), (
        "docs/metrics.md is stale; run: issuer-benchmark docs"
    )


def test_docs_command_writes_the_same_bytes(tmp_path: Path) -> None:
    out = tmp_path / "metrics.md"
    assert main(["docs", "--output", str(out)]) == 0
    assert out.read_bytes() == METRICS_DOC.read_bytes()
    assert main(["docs", "--check", "--output", str(out)]) == 0
    out.write_bytes(out.read_bytes() + b"drift\n")
    assert main(["docs", "--check", "--output", str(out)]) == 1


# Source-field hygiene ------------------------------------------------------------
def test_unverified_fields_carry_a_todo() -> None:
    for f in FIELDS.values():
        if f.verification is Verification.UNVERIFIED or not f.line_item_verified:
            assert f.todo.strip(), f.identifier


def test_fields_cite_an_agency_url() -> None:
    # fdic.gov hosts the FFIEC Call Report instructions (FDIC is an FFIEC member agency).
    agency = ("federalreserve.gov", "ffiec.gov", "consumerfinance.gov", "fdic.gov")
    for f in FIELDS.values():
        assert f.verified_url.startswith("https://"), f.identifier
        assert any(d in f.verified_url for d in agency), (f.identifier, f.verified_url)


def test_unverified_field_cannot_be_declared_without_todo() -> None:
    with pytest.raises(ValueError, match="TODO"):
        SourceField(
            identifier="cr_example",
            source=Source.CALL_REPORT,
            schedule="Schedule RC",
            line_item="item 1",
            codes=("RCON0000",),
            description="example",
            verified_url="https://www.federalreserve.gov/",
            verification=Verification.UNVERIFIED,
            line_item_verified=True,
            forms=frozenset(FilingForm),
        )


# M1 follow-up -------------------------------------------------------------------
def test_verified_fields_carry_a_verification_url() -> None:
    agency = ("federalreserve.gov", "ffiec.gov", "consumerfinance.gov", "fdic.gov")
    for f in FIELDS.values():
        if f.verification is Verification.VERIFIED:
            assert f.verified_url.strip(), f.identifier
            assert f.verified_url.startswith("https://"), f.identifier
            assert any(d in f.verified_url for d in agency), (f.identifier, f.verified_url)


def test_unverified_set_is_exactly_the_known_open_items() -> None:
    # Changing this set must be a deliberate, reviewed decision.
    unverified = {i for i, f in FIELDS.items() if f.verification is Verification.UNVERIFIED}
    assert unverified == {"tccp_purchase_apr_median"}


@pytest.mark.parametrize(
    ("identifier", "line_item"),
    [
        ("cr_avg_total_assets", "item 9"),
        ("cr_avg_card_loans", "FFIEC 041 and 051 item 6.d.(1); FFIEC 031 item 6.a.(5)(a)"),
        ("cr_avg_ib_transaction_accounts", "item 10"),
        ("cr_avg_savings_deposits", "item 11.a"),
        ("cr_avg_time_deposits_le_250k", "item 11.b"),
        ("cr_avg_time_deposits_gt_250k", "item 11.c"),
        ("cr_avg_ib_deposits_foreign", "FFIEC 031 item 12 (not on FFIEC 041 or 051)"),
        ("cr_avg_fed_funds_purchased_repos", "FFIEC 041 and 051 item 12; FFIEC 031 item 13"),
        ("cr_avg_other_borrowed_money", "FFIEC 041 and 051 item 13; FFIEC 031 item 14"),
    ],
)
def test_rc_k_line_numbers_match_the_ffiec_instructions(identifier: str, line_item: str) -> None:
    f = FIELDS[identifier]
    assert f.schedule == "Schedule RC-K"
    assert f.line_item == line_item
    assert f.line_item_verified
    assert f.verification is Verification.VERIFIED
    assert not f.todo


def test_interchange_notes_carry_the_net_loss_rule_and_reject_mdrm_threshold() -> None:
    notes = METRICS["interchange_yield"].notes
    assert "absolute value" in notes
    assert "minus sign" in notes
    assert "not assume a disclosed interchange figure is positive" in notes
    assert "superseded 1-percent" in notes and "must not be used" in notes
    assert "RI-E" in notes and "fdic.gov" in notes


def test_tccp_median_apr_todos_cover_meaning_and_999_sentinel() -> None:
    todo = FIELDS["tccp_purchase_apr_median"].todo
    assert "TODO 1" in todo and "credit-score tier" in todo
    assert "NOT computed" in todo and "undocumented" in todo  # M4 finding
    assert "TODO 2" in todo and "999" in todo and "never averaged" in todo


# M1.2: conditional availability -------------------------------------------------
NULL_PHRASE = "evaluates to null"
HANDLES_CONDITION = (Disclosure.CONDITIONAL, Disclosure.THRESHOLD_GATED)


def _condition_handling_violations(m: Metric) -> list[str]:
    """A metric that references a CONDITIONAL field must (a) carry a disclosure value
    that signals conditional availability and (b) state in its notes, naming the field,
    that it evaluates to null when the field is unavailable. This keeps the rule from
    being forgotten at compute time (M3)."""
    conditional = [f for f in m.source_fields if FIELDS[f].is_conditional]
    problems: list[str] = []
    if not conditional:
        return problems
    if m.disclosure not in HANDLES_CONDITION:
        problems.append(f"disclosure is {m.disclosure.name}, not CONDITIONAL/THRESHOLD_GATED")
    if NULL_PHRASE not in m.notes:
        problems.append(f"notes do not say the metric {NULL_PHRASE!r}")
    problems += [
        f"notes do not name conditional field {f}" for f in conditional if f not in m.notes
    ]
    return problems


@pytest.mark.parametrize("key", list(METRICS))
def test_metric_using_a_conditional_field_declares_how_it_is_handled(key: str) -> None:
    assert _condition_handling_violations(METRICS[key]) == []


def test_conditional_disclosure_is_backed_by_a_conditional_field() -> None:
    for m in METRICS.values():
        if m.disclosure is Disclosure.CONDITIONAL:
            assert any(FIELDS[f].is_conditional for f in m.source_fields), m.key


def test_conditional_fields_are_exactly_the_known_ones() -> None:
    conditional = {i for i, f in FIELDS.items() if f.is_conditional}
    assert conditional == {"cr_avg_other_borrowed_money", "cr_interchange_fees"}
    cond = FIELDS["cr_avg_other_borrowed_money"].availability_condition
    assert "$100 million" in cond and "FFIEC 041" in cond


def test_cost_of_funds_is_conditional_and_never_partial() -> None:
    m = METRICS["cost_of_funds"]
    assert m.disclosure is Disclosure.CONDITIONAL
    assert "cr_avg_other_borrowed_money" in m.source_fields
    assert NULL_PHRASE in m.notes
    assert "never computed over a partial denominator" in m.notes


def test_conditional_metric_without_null_rule_is_caught() -> None:
    """The guard itself must fail when the handling statement is missing."""
    bad = Metric(
        **_valid_kwargs(
            key="bad_cost_of_funds",
            source_fields=("cr_avg_other_borrowed_money",),
            formula="cr_avg_other_borrowed_money",
            disclosure=Disclosure.ALWAYS_REPORTED,
            notes="Forgot to say what happens below the threshold.",
        )
    )  # type: ignore[arg-type]
    problems = _condition_handling_violations(bad)
    assert len(problems) == 3, problems  # wrong disclosure, no null rule, field not named


# M1.3: machine-readable thresholds -----------------------------------------------
RULES = {i: f.availability_rule for i, f in FIELDS.items() if f.availability_rule is not None}


def test_conditional_fields_carry_a_structured_rule() -> None:
    for f in FIELDS.values():
        assert f.is_conditional == (f.availability_rule is not None)
        assert bool(f.availability_condition.strip()) == f.is_conditional, f.identifier


def test_availability_prose_is_rendered_from_the_rule_not_stored() -> None:
    names = {fld.name for fld in dataclasses.fields(SourceField)}
    assert "availability_condition" not in names  # no hand-maintained copy can exist
    for ident, rule in RULES.items():
        assert FIELDS[ident].availability_condition == render_rule(rule)


def _expected_numeral(c: Condition) -> str:
    """The numeral a condition's prose must contain, derived independently of the renderer."""
    if c.unit is ThresholdUnit.USD_THOUSANDS:
        return f"${int(c.value) * 1000:,}"
    pct = Fraction(c.value) * 100
    return f"{pct.numerator} percent" if pct.denominator == 1 else f"{float(pct):g} percent"


@pytest.mark.parametrize("ident", sorted(RULES))
def test_every_threshold_prose_contains_its_own_numeral(ident: str) -> None:
    prose = FIELDS[ident].availability_condition
    for c in RULES[ident].conditions:
        assert _expected_numeral(c) in prose, (ident, _expected_numeral(c), prose)
        assert c.subject in prose and f"[{c.operator.value}]" in prose
        if c.of_field:
            assert c.of_field in prose


def test_changing_a_threshold_changes_its_prose() -> None:
    rule = RULES["cr_interchange_fees"]
    moved = dataclasses.replace(
        rule, conditions=(dataclasses.replace(rule.conditions[0], value=250), rule.conditions[1])
    )
    assert "$250,000" in render_rule(moved) and "$100,000" not in render_rule(moved)


def test_no_hand_typed_threshold_numerals_in_source() -> None:
    """Prose numerals for thresholds may only come from render_rule, never typed by hand."""
    src = REPO_ROOT / "src" / "issuer_benchmark"
    numerals = {_expected_numeral(c) for r in RULES.values() for c in r.conditions}
    numerals |= {"$100 million", "100 million"}
    for path in (src / "schema" / "fields.py", src / "metrics" / "dictionary.py"):
        text = path.read_text(encoding="utf-8")
        for numeral in numerals:
            assert numeral not in text, f"{path.name} hand-types threshold numeral {numeral!r}"


def test_other_borrowed_money_rule_is_one_explicit_condition() -> None:
    rule = RULES["cr_avg_other_borrowed_money"]
    assert isinstance(rule, AvailabilityRule) and len(rule.conditions) == 1
    (c,) = rule.conditions
    assert c.subject == "cr_total_assets" and c.subject in FIELDS
    assert (c.operator, c.value, c.unit) == (Operator.GE, 100_000, ThresholdUnit.USD_THOUSANDS)
    # FFIEC 051 General Instructions, Shifts in Reporting Status, item (1): same test.
    assert c.forms == frozenset({FilingForm.FFIEC_041, FilingForm.FFIEC_051})
    assert not c.absolute
    assert c.timing == AnnualSizeTest(
        test_quarter_month=6, effective_from_quarter=1, cease_after_consecutive_quarters_below=4
    )
    assert "general-instructions" in rule.source_url


def test_interchange_rule_is_two_separate_conditions_joined_by_and() -> None:
    rule = RULES["cr_interchange_fees"]
    absolute, relative = rule.conditions
    assert (absolute.subject, absolute.operator, absolute.value, absolute.unit) == (
        "cr_interchange_fees",
        Operator.GT,
        100,
        ThresholdUnit.USD_THOUSANDS,
    )
    assert absolute.absolute and absolute.of_field is None
    assert (relative.subject, relative.operator, relative.value, relative.unit) == (
        "cr_interchange_fees",
        Operator.GT,
        Fraction(7, 100),
        ThresholdUnit.SHARE_OF_FIELD,
    )
    assert relative.absolute and relative.of_field == "cr_other_noninterest_income"
    for c in rule.conditions:
        assert c.forms == frozenset(FilingForm) and c.timing == SameReport()
    assert " AND " in FIELDS["cr_interchange_fees"].availability_condition


@pytest.mark.parametrize(
    ("ic", "ri5l", "expected"),
    [
        (101, 1000, True),  # clears both
        (100, 1000, False),  # not greater than $100,000
        (150, 3000, False),  # 150 is 5% of 3000: fails the share test
        (700, 10000, False),  # exactly 7%: "exceeds" is strict
        (-150, 1000, True),  # net loss: tested on its absolute value
    ],
)
def test_interchange_rule_evaluates_against_one_row(ic: int, ri5l: int, expected: bool) -> None:
    """The public evaluator handles the interchange rule from one row, with no
    interchange-specific code anywhere."""
    from issuer_benchmark.metrics.disclosure import rule_status

    row = pd.DataFrame(
        {
            "rssd_id": [1],
            "report_date": [pd.Timestamp("2025-06-30")],
            "filing_form": [FilingForm.FFIEC_041.value],
            "cr_interchange_fees": [ic],
            "cr_other_noninterest_income": [ri5l],
        }
    )
    assert bool(rule_status(RULES["cr_interchange_fees"], row).iloc[0]) is expected


def test_conditions_reject_malformed_thresholds() -> None:
    forms = frozenset(FilingForm)
    with pytest.raises(ValueError):
        Condition(
            "cr_total_assets", Operator.GT, Fraction(1, 2), ThresholdUnit.USD_THOUSANDS, forms
        )
    with pytest.raises(ValueError):
        Condition(
            "cr_interchange_fees",
            Operator.GT,
            Fraction(7, 100),
            ThresholdUnit.SHARE_OF_FIELD,
            forms,
        )
    with pytest.raises(ValueError):
        Condition("cr_total_assets", Operator.GT, 100, ThresholdUnit.USD_THOUSANDS, frozenset())


def test_form_scope_of_call_report_fields() -> None:
    only_031 = {i for i, f in FIELDS.items() if f.forms == frozenset({FilingForm.FFIEC_031})}
    assert only_031 == {"cr_deposits_foreign", "cr_avg_ib_deposits_foreign"}
    for f in FIELDS.values():
        if f.source is Source.CALL_REPORT:
            assert f.forms, f.identifier
        else:
            assert not f.forms, f.identifier


# M3.1: eligibility ---------------------------------------------------------------
def test_interchange_yield_declares_card_loan_eligibility_and_its_bias() -> None:
    m = METRICS["interchange_yield"]
    assert m.eligibility is not None
    nonzero, size, share = m.eligibility.conditions
    assert (nonzero.subject, nonzero.operator, nonzero.value) == (
        "cr_avg_card_loans",
        Operator.GT,
        0,
    )
    assert all(c.subject in m.source_fields for c in m.eligibility.conditions)
    assert "cr_avg_card_loans" in m.eligibility.text and "[>]" in m.eligibility.text
    assert "Bank card" in m.label and "credit card" in m.label
    for phrase in ("debit", "upward-biased", "bias grows as card share falls"):
        assert phrase in m.notes, phrase
    others = [k for k, x in METRICS.items() if x.eligibility is not None]
    assert others == ["interchange_yield"]


def test_interchange_materiality_floor_is_two_parameterised_conditions() -> None:
    """M4.1: card_loans >= floor AND card_loans >= share * total loans, built from the
    INTERCHANGE_FLOOR parameters through Condition objects (no special case anywhere)."""
    from issuer_benchmark.metrics.dictionary import (
        INTERCHANGE_FLOOR,
        MaterialityFloor,
        interchange_eligibility,
    )

    m = METRICS["interchange_yield"]
    assert m.eligibility == interchange_eligibility(INTERCHANGE_FLOOR)
    assert INTERCHANGE_FLOOR == MaterialityFloor(
        card_loans_usd_thousands=100_000, card_share_of_loans=Fraction(5, 100)
    )
    _, size, share = m.eligibility.conditions
    assert (size.subject, size.operator, size.unit) == (
        "cr_card_loans",
        Operator.GE,
        ThresholdUnit.USD_THOUSANDS,
    )
    assert size.value == INTERCHANGE_FLOOR.card_loans_usd_thousands
    assert (share.subject, share.operator, share.unit, share.of_field) == (
        "cr_card_loans",
        Operator.GE,
        ThresholdUnit.SHARE_OF_FIELD,
        "cr_total_loans_and_leases",
    )
    assert share.value == INTERCHANGE_FLOOR.card_share_of_loans
    other = interchange_eligibility(MaterialityFloor(250_000, Fraction(1, 10)))
    assert other != m.eligibility and "$250,000,000" in other.text and "10 percent" in other.text
    assert m.eligibility.text in m.notes  # the notes carry the rendered conditions
    assert m.formula == "cr_interchange_fees / cr_avg_card_loans"  # the formula is unchanged


def test_interchange_notes_record_f555_as_a_net_line_and_031_scope() -> None:
    notes = METRICS["interchange_yield"].notes
    for phrase in ("net line", "-1.0%", "-2.3%", "+21%", "never filtered, winsorized"):
        assert phrase in notes, phrase
    for key in ("interchange_yield", "card_interest_yield", "card_net_chargeoff_rate"):
        n = METRICS[key].notes
        assert "FFIEC 031 scope" in n and "80 FFIEC 031 filers" in n, key
        assert "Capital One NA 3.0%" in n and "Citibank NA 3.7%" in n, key


def test_eligibility_must_reference_the_metrics_own_fields() -> None:
    from issuer_benchmark.metrics import Eligibility

    stray = Condition(
        "cr_total_assets", Operator.GT, 0, ThresholdUnit.USD_THOUSANDS, frozenset(FilingForm)
    )
    with pytest.raises(ValueError, match="eligibility references"):
        Metric(
            **{
                **_valid_kwargs(),
                "eligibility": Eligibility((stray,)),
                "source_fields": ("cr_card_loans",),
                "formula": "cr_card_loans",
            }
        )  # type: ignore[arg-type]
