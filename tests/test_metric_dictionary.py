"""Acceptance tests for the metric dictionary (M1)."""

from __future__ import annotations

import dataclasses
import re
from enum import Enum
from fractions import Fraction
from pathlib import Path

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
    FilingForm,
    ItemizationThreshold,
    SizeThreshold,
    SourceField,
    Verification,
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
    }
    for name in names:
        value = getattr(m, name)
        if name == "higher_is_better":
            assert value is None or isinstance(value, bool)
            continue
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
        ("cr_avg_card_loans", "FFIEC 041 item 6.d.(1); FFIEC 031 item 6.a.(5)(a)"),
        ("cr_avg_ib_transaction_accounts", "item 10"),
        ("cr_avg_savings_deposits", "item 11.a"),
        ("cr_avg_time_deposits_le_250k", "item 11.b"),
        ("cr_avg_time_deposits_gt_250k", "item 11.c"),
        ("cr_avg_ib_deposits_foreign", "FFIEC 031 item 12 (not on FFIEC 041)"),
        ("cr_avg_fed_funds_purchased_repos", "FFIEC 041 item 12; FFIEC 031 item 13"),
        ("cr_avg_other_borrowed_money", "FFIEC 041 item 13; FFIEC 031 item 14"),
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
def test_conditional_fields_carry_a_structured_rule() -> None:
    for f in FIELDS.values():
        assert f.is_conditional == (f.availability_rule is not None)
        assert bool(f.availability_condition.strip()) == f.is_conditional, f.identifier


def test_other_borrowed_money_size_threshold() -> None:
    rule = FIELDS["cr_avg_other_borrowed_money"].availability_rule
    assert isinstance(rule, SizeThreshold)
    assert rule.forms == frozenset({FilingForm.FFIEC_041})
    assert rule.measure == "cr_total_assets" and rule.measure in FIELDS
    assert rule.at_least_usd_thousands == 100_000  # $100 million, amounts in USD thousands
    assert rule.test_quarter_month == 6  # previous calendar year's June 30 report
    assert rule.effective_from_quarter == 1  # begins with the March report
    assert rule.cease_after_consecutive_quarters_below == 4
    assert "general-instructions" in rule.source_url


def test_interchange_itemization_threshold() -> None:
    rule = FIELDS["cr_interchange_fees"].availability_rule
    assert isinstance(rule, ItemizationThreshold)
    assert rule.greater_than_abs_usd_thousands == 100  # $100,000
    assert rule.parent == "cr_other_noninterest_income" and rule.parent in FIELDS
    assert rule.greater_than_share_of_parent == Fraction(7, 100)


def test_form_scope_of_call_report_fields() -> None:
    only_031 = {i for i, f in FIELDS.items() if f.forms == frozenset({FilingForm.FFIEC_031})}
    assert only_031 == {"cr_deposits_foreign", "cr_avg_ib_deposits_foreign"}
    for f in FIELDS.values():
        if f.source is Source.CALL_REPORT:
            assert f.forms, f.identifier
        else:
            assert not f.forms, f.identifier
