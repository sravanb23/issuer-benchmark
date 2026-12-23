"""Apply the metric dictionary to a panel.

Formulas are evaluated from the dictionary's ``formula`` strings, never restated here.
The grammar is deliberately small:

* bank-quarter metrics: field identifiers, numbers, ``+ - * /`` and parentheses, evaluated
  on each institution-quarter row;
* survey metrics: the same, plus ``median(expr)``, ``mean(expr)`` over the institution's
  product rows and ``contains(text_field, 'literal')`` on a product row.

The survey join (TCCP). TCCP carries no RSSD ID and its names never equal a Call Report name,
so survey rows reach a bank only through the reviewed crosswalk: ``tccp_rssd`` maps a TCCP
institution name to an RSSD ID (``sources.tccp.confirmed_mapping``: confirmed rows only).
Product rows are joined to bank rows on (RSSD ID, report date). Names are never compared. A
TCCP institution the mapping does not name reaches no bank: it stays unmatched, and a bank
with no mapped survey record is NOT_SURVEYED.

Null propagation (the core rule). A metric is null, never a number, when any field in its
formula has no usable value (missing, a declared sentinel, or a conditional field the
rule withheld) or a denominator is zero. Nothing is substituted, no term is dropped. The
only zero ever used for a missing value is one the dictionary declares a true zero
(``zero_where_not_on_form``). Every null carries a ``NullReason`` and a detail naming the
field(s) or denominator responsible.

Annualization. For FLOW_ANNUALIZED metrics, every calendar-YTD field in the formula
(``schema.panel.YTD_FLOW_FIELDS``) is scaled by 4/q, q = quarter of the report date.
Scaling the fields rather than the result means a flow over a balance is annualized and
a flow over a flow is not double-counted. Fields that are not YTD flows, including UBPR
ratios that FFIEC already annualizes, are left as reported.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from issuer_benchmark.metrics.dictionary import METRICS, Metric, Periodicity
from issuer_benchmark.metrics.disclosure import (
    NullReason,
    eligibility_status,
    field_missing_reasons,
    is_missing,
)
from issuer_benchmark.schema.fields import FIELDS, Source
from issuer_benchmark.schema.panel import (
    YTD_FLOW_FIELDS,
    validate_bank_quarters,
    validate_tccp_products,
)

__all__ = ["RESULT_COLUMNS", "MetricResults", "compute_metrics", "formula_fields", "map_tccp"]

RESULT_COLUMNS = ("rssd_id", "report_date", "metric", "value", "null_reason", "null_detail")
_AGGREGATES = {"median", "mean"}
_SURVEY_KEY = ("tccp_rssd_id", "tccp_report_date")
_PRECEDENCE = list(NullReason)  # declaration order = most specific first


def formula_fields(formula: str) -> tuple[str, ...]:
    """Field identifiers referenced by a formula, in order of first appearance."""
    seen: dict[str, None] = {}
    for node in ast.walk(ast.parse(formula, mode="eval")):
        if isinstance(node, ast.Name) and node.id in FIELDS:
            seen[node.id] = None
    return tuple(seen)


@dataclass(frozen=True)
class MetricResults:
    """Long-format results: one row per institution, report date and metric.

    Invariants (checked on construction): ``value`` is null exactly where ``null_reason``
    is set; non-null values are finite (no NaN, no inf); every metric appears for every
    institution-quarter.
    """

    frame: pd.DataFrame = field(repr=False)

    def __post_init__(self) -> None:
        f = self.frame
        if tuple(f.columns) != RESULT_COLUMNS:
            raise ValueError(f"result columns must be {RESULT_COLUMNS}")
        null = f["value"].isna().to_numpy()
        if not (null == f["null_reason"].notna().to_numpy()).all():
            raise ValueError("value must be null exactly where null_reason is set")
        vals = f["value"].to_numpy(dtype="float64", na_value=0.0)
        if not np.isfinite(vals).all():
            raise ValueError("non-null values must be finite")
        if f.duplicated(["rssd_id", "report_date", "metric"]).any():
            raise ValueError("duplicate (rssd_id, report_date, metric)")
        per_metric = f.groupby("metric").size()
        if per_metric.nunique() > 1:
            raise ValueError("every metric must cover every institution-quarter")

    def for_metric(self, key: str) -> pd.DataFrame:
        if key not in METRICS:
            raise KeyError(key)
        return self.frame[self.frame["metric"] == key].reset_index(drop=True)


# ---- expression evaluation ------------------------------------------------------------
@dataclass
class _Evaluation:
    values: np.ndarray  # float64; NaN marks null
    zero_div: np.ndarray  # bool: a denominator was zero
    zero_div_expr: np.ndarray  # object: source text of the first zero denominator


class _Evaluator:
    """Evaluates one parsed formula over arrays. ``names`` maps a field to row values."""

    def __init__(
        self,
        names: Mapping[str, np.ndarray],
        texts: Mapping[str, pd.Series],
        n: int,
        groups: np.ndarray | None = None,
        n_groups: int = 0,
    ) -> None:
        self.names, self.texts, self.n = names, texts, n
        self.groups, self.n_groups = groups, n_groups

    def run(self, node: ast.expr) -> tuple[_Evaluation, str]:
        ev, level = self._eval(node)
        return ev, level

    def _blank(self, size: int) -> _Evaluation:
        return _Evaluation(
            np.zeros(size), np.zeros(size, dtype=bool), np.full(size, None, dtype=object)
        )

    def _eval(self, node: ast.expr) -> tuple[_Evaluation, str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            ev = self._blank(1)
            ev.values = np.array([float(node.value)])
            return ev, "const"
        if isinstance(node, ast.Name):
            if node.id not in self.names:
                raise ValueError(f"unknown or non-numeric field in formula: {node.id}")
            ev = self._blank(self.n)
            ev.values = self.names[node.id]
            return ev, "row"
        if isinstance(node, ast.BinOp) and isinstance(
            node.op, ast.Add | ast.Sub | ast.Mult | ast.Div
        ):
            (a, la), (b, lb) = self._eval(node.left), self._eval(node.right)
            level = self._join(la, lb)
            av, bv = a.values, b.values
            zero_div = a.zero_div | b.zero_div
            expr = np.where(a.zero_div, a.zero_div_expr, b.zero_div_expr)
            if isinstance(node.op, ast.Div):
                zero = (bv == 0) & ~np.isnan(bv)
                with np.errstate(divide="ignore", invalid="ignore"):
                    out = np.where(zero, np.nan, av / np.where(zero, 1.0, bv))
                new = zero & ~zero_div
                expr = np.where(new, ast.unparse(node.right), expr)
                zero_div = zero_div | zero
            else:
                out = {ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply}[type(node.op)](
                    av, bv
                )
            return _Evaluation(np.asarray(out, dtype="float64"), zero_div, expr), level
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return self._call(node)
        raise ValueError(f"unsupported formula syntax: {ast.unparse(node)}")

    @staticmethod
    def _join(a: str, b: str) -> str:
        levels = {a, b} - {"const"}
        if len(levels) > 1:
            raise ValueError("formula mixes product-level and aggregated terms")
        return levels.pop() if levels else "const"

    def _call(self, node: ast.Call) -> tuple[_Evaluation, str]:
        assert isinstance(node.func, ast.Name)
        name = node.func.id
        if name == "contains":
            field_node, literal = node.args
            if not (isinstance(field_node, ast.Name) and isinstance(literal, ast.Constant)):
                raise ValueError("contains(field, 'literal') expects a field and a string")
            text = self.texts[field_node.id]
            # A blank text field contains nothing (see the metric's notes for the field's
            # blank semantics); it is a value of False, not a missing value.
            hit = text.str.split(";").map(
                lambda parts: any(p.strip() == literal.value for p in parts),
                na_action="ignore",
            )
            ev = self._blank(self.n)
            ev.values = hit.astype("boolean").to_numpy(dtype="float64", na_value=0.0)
            return ev, "row"
        if name in _AGGREGATES:
            if self.groups is None:
                raise ValueError(f"{name}() is only valid in survey formulas")
            ((inner, level),) = (self._eval(a) for a in node.args)
            if level != "row":
                raise ValueError(f"{name}() needs a product-level argument")
            s = pd.Series(inner.values)
            grouped = s.groupby(self.groups)
            agg = grouped.median() if name == "median" else grouped.mean()  # skips NaN
            values = agg.reindex(range(self.n_groups)).to_numpy(dtype="float64")
            return (
                _Evaluation(
                    values,
                    np.zeros(self.n_groups, dtype=bool),
                    np.full(self.n_groups, None, dtype=object),
                ),
                "group",
            )
        raise ValueError(f"unsupported function in formula: {name}")


# ---- per-source computation ------------------------------------------------------------
def _reasons_detail(
    names: tuple[str, ...], reasons: Mapping[str, np.ndarray], rows: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Primary reason (by precedence) and 'field:REASON;...' detail for each row."""
    primary = np.full(rows.size, None, dtype=object)
    detail = np.full(rows.size, None, dtype=object)
    for i, r in enumerate(rows):
        found = [(f, reasons[f][r]) for f in names if reasons[f][r] is not None]
        if found:
            primary[i] = min((rsn for _, rsn in found), key=_PRECEDENCE.index).name
            detail[i] = ";".join(f"{f}:{rsn.name}" for f, rsn in found)
    return primary, detail


def _bank_metric(
    m: Metric, bank: pd.DataFrame, quarter: np.ndarray, cache: dict[str, tuple]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    names = formula_fields(m.formula)
    annualize = m.periodicity is Periodicity.FLOW_ANNUALIZED
    if m.periodicity is Periodicity.FLOW_QUARTERLY:
        raise NotImplementedError("FLOW_QUARTERLY metrics need de-cumulation (not defined)")
    arrays: dict[str, np.ndarray] = {}
    reasons: dict[str, np.ndarray] = {}
    for f in names:
        if f not in cache:
            fld = FIELDS[f]
            missing = is_missing(fld, bank)
            vals = bank[f].astype("Float64").to_numpy(dtype="float64", na_value=np.nan)
            vals = np.where(np.isnan(vals) & ~missing, 0.0, vals)  # declared true zeros
            vals = np.where(missing, np.nan, vals)
            cache[f] = (vals, field_missing_reasons(fld, bank))
        vals, rsn = cache[f]
        if annualize and f in YTD_FLOW_FIELDS:
            vals = vals * 4.0 / quarter
        arrays[f], reasons[f] = vals, rsn
    ev, _ = _Evaluator(arrays, {}, len(bank)).run(ast.parse(m.formula, mode="eval").body)
    values = np.broadcast_to(ev.values, (len(bank),)).astype("float64")
    null = np.isnan(values)
    rows = np.flatnonzero(null)
    primary, detail = _reasons_detail(names, reasons, rows)
    zd = np.broadcast_to(ev.zero_div, (len(bank),))[rows]
    zde = np.broadcast_to(ev.zero_div_expr, (len(bank),))[rows]
    unexplained = (primary == None) & ~zd  # noqa: E711
    if unexplained.any():
        raise RuntimeError(f"{m.key}: null without a reason (internal error)")
    take_zd = primary == None  # noqa: E711
    primary[take_zd] = NullReason.ZERO_DENOMINATOR.name
    detail[take_zd] = [f"denominator {e} is zero" for e in zde[take_zd]]
    reason = np.full(len(bank), None, dtype=object)
    det = np.full(len(bank), None, dtype=object)
    reason[rows], det[rows] = primary, detail
    return values, reason, det


def _survey_metric(
    m: Metric, bank: pd.DataFrame, tccp: pd.DataFrame | None
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``tccp`` carries ``tccp_rssd_id`` (from the crosswalk) and only mapped rows."""
    n = len(bank)
    names = formula_fields(m.formula)
    not_surveyed = (
        np.full(n, NullReason.NOT_SURVEYED.name, dtype=object),
        np.full(n, f"no {m.source.name} record for this institution and report date", object),
    )
    if tccp is None or tccp.empty:
        return np.full(n, np.nan), *not_surveyed
    keys = pd.MultiIndex.from_frame(tccp[list(_SURVEY_KEY)])
    codes, uniques = pd.factorize(keys)
    numeric = {}
    texts = {}
    for f in names:
        fld = FIELDS[f]
        if pd.api.types.is_numeric_dtype(tccp[f]):
            vals = tccp[f].astype("Float64").to_numpy(dtype="float64", na_value=np.nan)
            frame = tccp.assign(filing_form="")  # survey fields carry no form scope
            numeric[f] = np.where(is_missing(fld, frame), np.nan, vals)
        else:
            texts[f] = tccp[f]
    ev, level = _Evaluator(numeric, texts, len(tccp), codes, len(uniques)).run(
        ast.parse(m.formula, mode="eval").body
    )
    if level != "group":
        raise ValueError(f"{m.key}: survey formula must aggregate to the institution")
    group_vals = pd.Series(np.broadcast_to(ev.values, (len(uniques),)), index=uniques)
    bank_keys = pd.MultiIndex.from_arrays([bank["rssd_id"].astype("int64"), bank["report_date"]])
    matched = bank_keys.isin(uniques)
    values = np.full(n, np.nan)
    values[matched] = group_vals.reindex(bank_keys[matched]).to_numpy()
    reason, detail = not_surveyed[0].copy(), not_surveyed[1].copy()
    reason[matched], detail[matched] = None, None
    empty = matched & np.isnan(values)
    reason[empty] = NullReason.ABSENT.name
    detail[empty] = ";".join(f"{f}:ABSENT" for f in names) + " (no product with a usable value)"
    return values, reason, detail


def map_tccp(tccp_products: pd.DataFrame, tccp_rssd: Mapping[str, int]) -> pd.DataFrame:
    """The product rows whose institution the crosswalk maps, with ``tccp_rssd_id``."""
    ids = tccp_products["tccp_institution_name"].map(dict(tccp_rssd))
    out = tccp_products[ids.notna()].copy()
    out["tccp_rssd_id"] = ids[ids.notna()].astype("int64")
    return out


def compute_metrics(
    bank_quarters: pd.DataFrame,
    tccp_products: pd.DataFrame | None = None,
    metrics: Mapping[str, Metric] = METRICS,
    *,
    tccp_rssd: Mapping[str, int] | None = None,
) -> MetricResults:
    """Compute every metric for every institution-quarter, with null reasons.

    Survey products join through ``tccp_rssd`` (TCCP name -> RSSD ID, reviewed crosswalk),
    which is required whenever ``tccp_products`` is given: there is no name-matching
    fallback."""
    validate_bank_quarters(bank_quarters)
    if tccp_products is not None:
        validate_tccp_products(tccp_products)
        if tccp_rssd is None:
            raise ValueError(
                "TCCP products join to banks only through the reviewed RSSD crosswalk: pass "
                "tccp_rssd (sources.tccp.confirmed_mapping); names are never matched"
            )
        tccp_products = map_tccp(tccp_products, tccp_rssd)
    bank = bank_quarters.reset_index(drop=True)
    quarter = bank["report_date"].dt.quarter.to_numpy(dtype="float64")
    cache: dict[str, tuple] = {}
    parts = []
    for m in metrics.values():
        if m.source is Source.TCCP:
            values, reason, detail = _survey_metric(m, bank, tccp_products)
        else:
            values, reason, detail = _bank_metric(m, bank, quarter, cache)
        if m.eligibility is not None:
            # Known-ineligible rows are NOT_APPLICABLE whatever else is true of them: the
            # metric is not meaningful there, so they are not non-disclosers. Undetermined
            # eligibility leaves the row to the ordinary null reasons.
            ineligible = ~eligibility_status(m.eligibility, bank).to_numpy(
                dtype=bool, na_value=True
            )
            values = np.where(ineligible, np.nan, values)
            reason = np.where(ineligible, NullReason.NOT_APPLICABLE.name, reason)
            detail = np.where(ineligible, m.eligibility.text, detail)
        null = np.isnan(values)
        parts.append(
            pd.DataFrame(
                {
                    "rssd_id": bank["rssd_id"].to_numpy(),
                    "report_date": bank["report_date"].to_numpy(),
                    "metric": m.key,
                    "value": pd.array(np.where(null, 0.0, values), dtype="Float64"),
                    "null_reason": pd.array(reason, dtype="string"),
                    "null_detail": pd.array(detail, dtype="string"),
                }
            )
        )
        parts[-1].loc[null, "value"] = pd.NA
    frame = pd.concat(parts, ignore_index=True)
    frame["metric"] = frame["metric"].astype("string")
    return MetricResults(frame[list(RESULT_COLUMNS)])
