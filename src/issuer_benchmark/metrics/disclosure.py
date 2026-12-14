"""Disclosure layer: the one public evaluator of availability rules, and the reasons a
field is missing.

Every consumer of an ``AvailabilityRule`` (the compute layer, the synthetic generator,
the tests) evaluates it here. There is no second implementation.

Evaluation is three-valued (pandas ``boolean`` dtype):
  True   the condition holds / the field is required to be reported
  False  it does not / the field is not required
  <NA>   it cannot be determined from the data given (an input is missing, or the
         history does not reach back far enough for an annual size test)
Kleene logic combines conditions, so a known False is never masked by an unknown.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum
from fractions import Fraction
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from issuer_benchmark.schema.fields import (
    AnnualSizeTest,
    AvailabilityRule,
    Condition,
    Operator,
    SourceField,
)

if TYPE_CHECKING:  # avoid an import cycle: the dictionary imports nothing from here
    from issuer_benchmark.metrics.dictionary import Eligibility

__all__ = [
    "NullReason",
    "condition_holds",
    "conditions_hold",
    "eligibility_status",
    "field_missing_reasons",
    "is_missing",
    "rule_status",
]

KEY = ("rssd_id", "report_date")


class NullReason(Enum):
    """Why a value is null. Precedence (most specific first) follows declaration order."""

    NOT_APPLICABLE = "metric is not meaningful for this institution (eligibility not met)"
    THRESHOLD_GATED = "conditional field not reported: its availability rule is not met"
    NOT_SURVEYED = "institution has no record in the survey release for this date"
    ABSENT = "field missing from the data"
    ZERO_DENOMINATOR = "a denominator is zero"


def _same_report(c: Condition, frame: pd.DataFrame) -> pd.Series:
    """[abs](subject) <op> value | value * of_field, on each row. NA if an input is NA."""
    lhs = frame[c.subject].astype("Float64")
    if c.absolute:
        lhs = lhs.abs()
    if c.of_field is None:
        left, right = lhs, pd.Series(float(c.value), index=frame.index, dtype="Float64")
    else:
        share = Fraction(c.value)
        left = lhs * share.denominator
        right = frame[c.of_field].astype("Float64") * share.numerator
    out = left > right if c.operator is Operator.GT else left >= right
    return out.astype("boolean")


def _annual(holds: pd.Series, frame: pd.DataFrame, t: AnnualSizeTest) -> pd.Series:
    """In-effect status of an annual size test, per institution, from its own history.

    Starts with the ``effective_from_quarter`` report after the condition held on the
    previous calendar year's ``test_quarter_month`` report. Once in effect, ends after the
    condition is known to fail on ``cease_after_consecutive_quarters_below`` consecutive
    quarter-ends. Unknown until the history establishes either.
    """
    period = frame["report_date"].dt.to_period("Q")
    k = t.cease_after_consecutive_quarters_below
    known: dict[object, bool | None] = {
        i: (None if pd.isna(v) else bool(v)) for i, v in holds.items()
    }
    result: dict[object, bool | None] = {}
    for _, idx in frame.groupby("rssd_id", sort=False).groups.items():
        p = period.loc[idx].sort_values(kind="stable")
        by_period = {q: known[i] for i, q in p.items()}
        state: bool | None = None
        for row, q in p.items():
            if q.quarter == t.effective_from_quarter:
                test = pd.Period(year=q.year - 1, quarter=t.test_quarter_month // 3, freq="Q")
                if by_period.get(test) is True:
                    state = True
            if all(by_period.get(q - j) is False for j in range(1, k + 1)):
                state = False
            result[row] = state
    out = pd.Series([result[i] for i in frame.index], index=frame.index, dtype="boolean")
    return out


def condition_holds(condition: Condition, frame: pd.DataFrame) -> pd.Series:
    """Evaluate one Condition on every row of ``frame`` (boolean, NA = undetermined).

    ``frame`` needs ``rssd_id``, ``report_date`` and the fields the condition names.
    Same-report conditions use each row alone; annual size tests use each institution's
    history within ``frame``.
    """
    holds = _same_report(condition, frame)
    if isinstance(condition.timing, AnnualSizeTest):
        holds = _annual(holds, frame, condition.timing)
    return holds


def conditions_hold(conditions: Iterable[Condition], frame: pd.DataFrame) -> pd.Series:
    """Kleene AND of ``conditions`` on each row (boolean, NA = undetermined). A condition
    does not constrain a row whose filing form it does not apply to."""
    status = pd.Series(True, index=frame.index, dtype="boolean")
    for c in conditions:
        applies = frame["filing_form"].isin([f.value for f in c.forms])
        holds = condition_holds(c, frame)
        status = status & (holds | ~applies.astype("boolean"))
    return status


def rule_status(rule: AvailabilityRule, frame: pd.DataFrame) -> pd.Series:
    """Whether an availability rule requires the field to be reported on each row."""
    return conditions_hold(rule.conditions, frame)


def eligibility_status(eligibility: Eligibility | None, frame: pd.DataFrame) -> pd.Series:
    """Whether a metric is meaningful on each row (boolean, NA = undetermined). A metric
    without an eligibility condition is meaningful everywhere."""
    if eligibility is None:
        return pd.Series(True, index=frame.index, dtype="boolean")
    return conditions_hold(eligibility.conditions, frame)


def field_missing_reasons(field: SourceField, frame: pd.DataFrame) -> np.ndarray:
    """For each row of a bank-quarter ``frame``, why ``field`` has no usable value.

    Returns an object array of ``NullReason`` (None where the field has a usable value).
    A field absent from the filer's form that the dictionary marks
    ``zero_where_not_on_form`` has a usable value (zero), so it is not missing.
    """
    missing = is_missing(field, frame)
    reasons = np.full(len(frame), None, dtype=object)
    reasons[missing] = NullReason.ABSENT
    rule = field.availability_rule
    if rule is not None and missing.any():
        applies = frame["filing_form"].isin([f.value for f in rule.forms]).to_numpy()
        known_required = rule_status(rule, frame).to_numpy(dtype=bool, na_value=False)
        # Missing and not known to be required: the rule withheld it (or the data cannot
        # show it was required). Missing although known to be required: a data gap.
        gated = missing & applies & ~known_required
        reasons[gated] = NullReason.THRESHOLD_GATED
    return reasons


def is_missing(field: SourceField, frame: pd.DataFrame) -> np.ndarray:
    """Rows where ``field`` has no usable value. A declared sentinel is missing; a field
    absent from the filer's form is missing unless the dictionary marks it a true zero."""
    values = frame[field.identifier].astype("Float64")
    missing = values.isna().to_numpy().copy()
    if field.missing_sentinels:
        missing |= values.isin(field.missing_sentinels).to_numpy(dtype=bool, na_value=False)
    if field.zero_where_not_on_form:
        on_form = frame["filing_form"].isin([f.value for f in field.forms]).to_numpy()
        missing &= on_form
    return missing
