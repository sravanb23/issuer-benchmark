"""Tests for the disclosure layer and the single public evaluator (M3)."""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import issuer_benchmark.metrics.disclosure as disclosure
import tests.synthetic as synthetic
from issuer_benchmark.metrics.disclosure import (
    NullReason,
    condition_holds,
    field_missing_reasons,
    rule_status,
)
from issuer_benchmark.schema import FIELDS, FilingForm, SameReport

REPO = Path(__file__).resolve().parents[1]
OBM = FIELDS["cr_avg_other_borrowed_money"]
IC = FIELDS["cr_interchange_fees"]
assert OBM.availability_rule is not None and IC.availability_rule is not None
(OBM_COND,) = OBM.availability_rule.conditions
THRESHOLD = int(OBM_COND.value)
ABOVE, BELOW = THRESHOLD + 1, THRESHOLD - 1


def _history(assets: dict[str, int], form: FilingForm = FilingForm.FFIEC_041) -> pd.DataFrame:
    dates = [pd.Period(q, freq="Q").to_timestamp(how="end").normalize() for q in assets]
    return pd.DataFrame(
        {
            "rssd_id": 1,
            "report_date": dates,
            "filing_form": form.value,
            OBM_COND.subject: list(assets.values()),
        }
    )


def _status(frame: pd.DataFrame) -> dict[str, object]:
    assert OBM.availability_rule is not None
    s = rule_status(OBM.availability_rule, frame)
    return {
        str(pd.Period(d, freq="Q")): (None if pd.isna(v) else bool(v))
        for d, v in zip(frame["report_date"], s, strict=True)
    }


# ---- the annual size test, against the FFIEC General Instructions' own examples -------
def test_first_example_reporting_starts_in_march_and_ceases_after_four_quarters() -> None:
    """'if June 30, 2019, is the first June 30 as of which an institution reports $10
    billion or more ..., the institution must begin reporting ... as of the March 31, 2020,
    report date. If the institution reports less than $10 billion in total assets each
    quarter-end from September 30, 2019, through June 30, 2020, it may cease reporting ...
    beginning September 30, 2020.' (same mechanism, applied to the $100M test)"""
    assets = {f"2018Q{q}": BELOW for q in range(1, 5)}
    assets.update({"2019Q1": BELOW, "2019Q2": ABOVE, "2019Q3": BELOW, "2019Q4": BELOW})
    assets.update({"2020Q1": BELOW, "2020Q2": BELOW, "2020Q3": BELOW, "2020Q4": BELOW})
    s = _status(_history(assets))
    assert s["2019Q1"] is False  # four known quarter-ends below
    assert s["2019Q2"] is False and s["2019Q3"] is False  # above at June, not yet effective
    assert s["2020Q1"] is True and s["2020Q2"] is True  # effective from March 31, 2020
    assert s["2020Q3"] is False  # may cease September 30, 2020


def test_second_example_ceases_after_four_full_quarters_below() -> None:
    """'if instead the institution reports $10 billion or more in total assets as of
    September 30 and December 31, 2019, but then reports less than $10 billion ... each
    quarter-end from March 31, 2020, through December 31, 2020, it may cease reporting ...
    beginning March 31, 2021.'"""
    assets = {f"2018Q{q}": BELOW for q in range(1, 5)}
    assets.update({"2019Q1": BELOW, "2019Q2": ABOVE, "2019Q3": ABOVE, "2019Q4": ABOVE})
    assets.update({f"2020Q{q}": BELOW for q in range(1, 5)})
    assets.update({"2021Q1": BELOW})
    s = _status(_history(assets))
    assert all(s[f"2020Q{q}"] is True for q in range(1, 5))
    assert s["2021Q1"] is False


def test_status_is_undetermined_without_enough_history() -> None:
    s = _status(_history({"2025Q1": BELOW, "2025Q2": BELOW, "2025Q3": ABOVE}))
    assert set(s.values()) == {None}


def test_condition_does_not_constrain_forms_it_does_not_apply_to() -> None:
    s = _status(_history({"2025Q1": BELOW, "2025Q2": BELOW}, FilingForm.FFIEC_031))
    assert set(s.values()) == {True}


def test_naive_current_quarter_test_differs_from_the_rule() -> None:
    frame = _history({"2019Q2": BELOW, "2019Q3": ABOVE, "2019Q4": ABOVE})
    naive = condition_holds(dataclasses.replace(OBM_COND, timing=SameReport()), frame)
    assert naive.tolist() == [False, True, True]
    assert set(_status(frame).values()) == {None}  # the real rule cannot say yet


def test_interchange_status_is_undetermined_when_its_subject_is_withheld() -> None:
    assert IC.availability_rule is not None
    frame = pd.DataFrame(
        {
            "rssd_id": [1, 2],
            "report_date": [pd.Timestamp("2025-06-30")] * 2,
            "filing_form": [FilingForm.FFIEC_041.value] * 2,
            "cr_interchange_fees": pd.array([None, 500], dtype="Int64"),
            "cr_other_noninterest_income": [1000, 1000],
        }
    )
    s = rule_status(IC.availability_rule, frame)
    assert pd.isna(s.iloc[0]) and bool(s.iloc[1]) is True


# ---- missing-field reasons --------------------------------------------------------
@pytest.fixture(scope="module")
def panel() -> pd.DataFrame:
    p, _ = synthetic.generate(3, synthetic.GeneratorConfig(n_institutions=120, n_quarters=8))
    return p.bank_quarters


def test_withheld_interchange_is_threshold_gated_never_absent(panel: pd.DataFrame) -> None:
    reasons = field_missing_reasons(IC, panel)
    withheld = panel[IC.identifier].isna().to_numpy()
    assert withheld.any()
    assert all(r is NullReason.THRESHOLD_GATED for r in reasons[withheld])
    assert all(r is None for r in reasons[~withheld])


def test_other_borrowed_money_missing_although_required_is_absent(panel: pd.DataFrame) -> None:
    assert OBM.availability_rule is not None
    required = rule_status(OBM.availability_rule, panel).to_numpy(dtype=bool, na_value=False)
    is_041 = (panel["filing_form"] == FilingForm.FFIEC_041.value).to_numpy()
    row = np.flatnonzero(required & is_041 & panel[OBM.identifier].notna().to_numpy())[0]
    broken = panel.copy()
    broken.loc[row, OBM.identifier] = pd.NA
    assert field_missing_reasons(OBM, broken)[row] is NullReason.ABSENT


def test_foreign_field_on_041_is_a_true_zero_not_missing(panel: pd.DataFrame) -> None:
    for ident in ("cr_deposits_foreign", "cr_avg_ib_deposits_foreign"):
        f = FIELDS[ident]
        assert f.zero_where_not_on_form
        assert not disclosure.is_missing(f, panel).any()


def test_declared_sentinel_is_missing() -> None:
    f = FIELDS["tccp_purchase_apr_median"]
    frame = pd.DataFrame({"filing_form": "", f.identifier: [0.21, 9.99, 999.0, None]})
    assert disclosure.is_missing(f, frame).tolist() == [False, True, True, True]


# ---- one evaluator, no exceptions --------------------------------------------------
def test_generator_imports_the_public_evaluator() -> None:
    assert synthetic.rule_status is disclosure.rule_status
    for private in ("_compare", "_annual", "_reported"):
        assert not hasattr(synthetic, private), f"generator still defines {private}"


_ALLOWED = {
    REPO / "src" / "issuer_benchmark" / "metrics" / "disclosure.py",  # the evaluator
    REPO / "src" / "issuer_benchmark" / "schema" / "fields.py",  # declarations + prose
}
_ORDERING = (ast.Gt, ast.GtE, ast.Lt, ast.LtE)


def _evaluators_in(path: Path) -> list[str]:
    """Functions that look like a rule evaluator: they read a Condition's ``operator`` and
    make an ordering comparison, or they read the annual test's persistence parameter."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        attrs = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
        orders = any(
            isinstance(op, _ORDERING)
            for n in ast.walk(node)
            if isinstance(n, ast.Compare)
            for op in n.ops
        )
        if ("operator" in attrs and orders) or "cease_after_consecutive_quarters_below" in attrs:
            found.append(getattr(node, "name", "<lambda>"))
    return found


def test_no_second_evaluation_routine_exists() -> None:
    offenders = {
        str(p.relative_to(REPO)): names
        for root in (REPO / "src", REPO / "tests")
        for p in root.rglob("*.py")
        if p not in _ALLOWED and (names := _evaluators_in(p))
    }
    assert not offenders, f"availability rules evaluated outside disclosure.py: {offenders}"


def test_the_guard_would_catch_a_copy(tmp_path: Path) -> None:
    copy = tmp_path / "copy.py"
    copy.write_text(
        "def holds(c, x):\n    return x > c.value if c.operator.name == 'GT' else x >= c.value\n"
    )
    assert _evaluators_in(copy) == ["holds"]
