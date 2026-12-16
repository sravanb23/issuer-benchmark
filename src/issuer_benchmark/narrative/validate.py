"""The narrative validator: recompute every cited figure from the pipeline and check every
claim against the gate. Exit non-zero on any failure, listing every failure.

    issuer-benchmark validate-narrative DRAFT.md [--date 2025-12-31]

The validator reads the narrative text and nothing else: not which model wrote it, not any
value the writer attached. For each marker (``narrative.markers``) it goes back to the
pipeline by metric key, entity and period, recomputes the figure through the same code the
scorecard uses, and compares. It fails on any of the following:

* a marker that does not parse, or is incomplete;
* a marker naming a metric, entity or period the pipeline does not have;
* a figure that differs from its recomputed value by more than the tolerance for its unit;
* a figure the pipeline did not compute: no value, an underpowered comparison with no gap,
  or a gap for a descriptor;
* a numeral outside any marker, including a spelled-out number;
* gate language (material, significant, above peers, lags, in line with peers, gap,
  quartile, ...) outside a claim marker;
* a claim whose kind contradicts the gate, whose direction contradicts the gap's sign, or
  whose wording overstates its kind;
* any significance, gap or performance claim about a descriptor;
* an escape that fails its own check.

TOLERANCES are per display unit and fixed here. Each is half of the last digit at the
precision the generator is told to write, so a correctly rounded figure always passes and
a figure one displayed digit off always fails. In rate terms bp, pp and pct all allow 0.5 bp:
choosing to write a gap in percentage points does not loosen it. Basis points are not
percentage points, so the tolerance follows the unit: 0.5 in bp, 0.005 in pp.

Claims are judged against the gate the methodology fixes: Benjamini-Hochberg-adjusted
significance at the default materiality floor (``analysis.significance``).
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import pandas as pd

from issuer_benchmark.analysis.bootstrap import DEFAULT_RESAMPLES
from issuer_benchmark.analysis.significance import (
    DEFAULT_FLOOR,
    GATED_FAMILY,
    GapResult,
    cluster_peers_of,
    compare,
    is_descriptor,
    scorecard_from,
)
from issuer_benchmark.metrics.dictionary import METRICS, Unit
from issuer_benchmark.narrative.markers import (
    DISPLAY_UNITS,
    Claim,
    Document,
    Escape,
    Figure,
    parse,
    parse_number,
)
from issuer_benchmark.peers.knn import KnnSpace
from issuer_benchmark.schema.keys import parse_report_date

__all__ = [
    "PIPELINE_SEED",
    "TOLERANCES",
    "FailureKind",
    "PipelineContext",
    "Report",
    "allowed_units",
    "main",
    "real_context",
    "validate",
]

PIPELINE_SEED = 20261215  # the seed every M6+ scorecard uses

# Per display unit. Each is half the last digit at the required precision (see docstring).
TOLERANCES: Mapping[str, float] = {
    "bp": 0.5,  # whole basis points
    "pp": 0.005,  # two decimals: 0.005 pp = 0.5 bp
    "pct": 0.005,  # two decimals of a percent level: 0.5 bp of a rate
    "usd_k": 0.5,  # whole $ thousands
    "usd_mn": 0.5,  # whole $ millions
    "usd_bn": 0.005,  # two decimals of $ billions = $5 million
    "iqr": 0.005,  # two decimals of a multiple of the peer IQR
    "pctile": 0.5,  # whole percentiles
    "count": 0.0,  # counts are exact
}
_SLACK = 1e-9  # floating-point representation only; not a tolerance

# Factor from the pipeline's stored value to each display unit allowed for it.
_LEVEL = {
    Unit.RATIO: {"pct": 100.0, "bp": 10_000.0},
    Unit.PERCENT: {"pct": 1.0},
    Unit.USD_THOUSANDS: {"usd_k": 1.0, "usd_mn": 1e-3, "usd_bn": 1e-6},
}
_DIFF = {
    Unit.RATIO: {"bp": 10_000.0, "pp": 100.0},
    Unit.PERCENT: {"pp": 1.0, "bp": 100.0},
    Unit.USD_THOUSANDS: {"usd_k": 1.0, "usd_mn": 1e-3, "usd_bn": 1e-6},
}


def allowed_units(metric: str, stat: str) -> dict[str, float]:
    """Display units a figure may be written in, with the factor from the stored value."""
    unit = METRICS[metric].unit
    if stat in ("value", "peer_median"):
        return dict(_LEVEL.get(unit, {}))
    if stat == "gap_to_median":
        return dict(_DIFF.get(unit, {}))
    if stat == "gap_to_median_iqr":
        return {"iqr": 1.0}
    if stat == "percentile":
        return {"pctile": 100.0}
    if stat == "peers_contributing":
        return {"count": 1.0}
    raise ValueError(stat)


# --- lexicon ---------------------------------------------------------------------------
# Deliberately over-inclusive: a false positive costs the writer a rephrase; a false
# negative lets an unchecked claim through.
_W = r"(?<!\w)"  # a hyphen is a boundary: "top-quartile", "one-third"
_E = r"(?!\w)"
NUMBER_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy "
    "eighty ninety hundred hundreds thousand thousands million millions billion billions "
    "trillion trillions dozen dozens twice thrice double doubled triple tripled half halved"
).split()
_NUMERAL = re.compile(
    r"\d[\d,.]*\d|\d|%|" + _W + r"(?:" + "|".join(NUMBER_WORDS) + r"|percent|per cent"
    r"|basis points?|bps?|pp|percentage points?)" + _E,
    re.IGNORECASE,
)
_PEER_NOUN = r"(?:peers?|peer group|peer median|median|cluster|group|benchmark|average|norm)"
_GATE = re.compile(
    _W + r"(?:"
    r"material(?:ly|ity)?|meaningful(?:ly)?|significan(?:t|tly|ce)|insignificant"
    r"|substantial(?:ly)?|notabl[ey]|marked(?:ly)?|sizeable|sizable|considerabl[ey]"
    r"|outperform\w*|underperform\w*|lag(?:s|ged|ging)?|trail(?:s|ed|ing)?"
    r"|gaps?|quartiles?|percentiles?|outliers?"
    r"|(?:above|below|under|over|beneath|ahead of|behind|short of|exceed\w*|higher than"
    r"|lower than|better than|worse than|stronger than|weaker than|in line with|on par with"
    r"|comparable to|similar to|consistent with|close to|level with|matches|differ\w*"
    r"|indistinguishable from|distinguishable from)(?:\W+\w+){0,3}?\W+" + _PEER_NOUN + r")" + _E,
    re.IGNORECASE,
)
_MAGNITUDE = re.compile(
    _W + r"(?:material(?:ly)?|meaningful(?:ly)?|substantial(?:ly)?|notabl[ey]|marked(?:ly)?"
    r"|sizeable|sizable|considerabl[ey]|large|wide|sharp(?:ly)?|well (?:above|below)"
    r"|far (?:above|below)|significantly)" + _E,
    re.IGNORECASE,
)
_SIGNIFICANT = re.compile(_W + r"significan(?:t|ce)" + _E, re.IGNORECASE)
_NEGATED_SIG = re.compile(
    _W + r"(?:not (?:statistically )?significan(?:t|tly)|no (?:statistically )?significant"
    r"|insignificant)" + _E,
    re.IGNORECASE,
)
_EQUIVALENCE = re.compile(
    _W + r"(?:in line|on par|similar|comparable|same as|matches|level with|typical|close to"
    r"|consistent with)" + _E,
    re.IGNORECASE,
)
_UP = re.compile(
    _W + r"(?:above|higher|more|over|exceed\w*|ahead|top|upper|greater)" + _E, re.IGNORECASE
)
_DOWN = re.compile(
    _W + r"(?:below|lower|less|under|beneath|short|behind|bottom|smaller|fewer)" + _E,
    re.IGNORECASE,
)
_BETTER = re.compile(
    _W + r"(?:better|stronger|outperform\w*|favou?rabl[ey]|ahead|leads?|leading)" + _E,
    re.IGNORECASE,
)
_WORSE = re.compile(
    _W + r"(?:worse|weaker|underperform\w*|unfavou?rabl[ey]|lag(?:s|ged|ging)?"
    r"|trail(?:s|ed|ing)?)" + _E,
    re.IGNORECASE,
)

_EXPECTED_CELL = {
    "material": "SIGNIFICANT_AND_LARGE",
    "small": "SIGNIFICANT_BUT_SMALL",
    "not_significant": "NOT_SIGNIFICANT",
    "underpowered": "UNDERPOWERED",
}
GATE_COLUMN = f"cell_bh_{DEFAULT_FLOOR:g}"


class FailureKind(Enum):
    PARSE = "marker does not parse"
    UNKNOWN_REFERENCE = "marker names a metric, entity or period the pipeline does not have"
    UNIT = "figure written in a unit that does not fit its metric and stat"
    FIGURE_MISMATCH = "cited figure differs from the recomputed value beyond tolerance"
    NOT_COMPUTED = "the pipeline computed no such figure"
    UNCITED_NUMERAL = "numeral outside any marker"
    UNBOUND_CLAIM = "gate language outside a claim marker"
    GATE_CONTRADICTION = "claim contradicts the gate"
    CLAIM_WORDING = "claim wording overstates or contradicts its kind"
    DESCRIPTOR_CLAIM = "significance, gap or performance claim about a descriptor"
    BAD_ESCAPE = "escape fails its check"


@dataclass(frozen=True)
class Failure:
    kind: FailureKind
    line: int
    col: int
    text: str
    message: str

    def __str__(self) -> str:
        return f"FAIL {self.kind.name:<18} L{self.line}:C{self.col}  {self.text!r}: {self.message}"


@dataclass(frozen=True)
class FigureCheck:
    figure: Figure
    cited: float
    recomputed: float
    tolerance: float

    @property
    def difference(self) -> float:
        return self.cited - self.recomputed

    @property
    def passed(self) -> bool:
        return abs(self.difference) <= self.tolerance * (1 + _SLACK) + _SLACK


@dataclass
class Report:
    failures: list[Failure] = field(default_factory=list)
    figures: list[FigureCheck] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)
    escapes: list[Escape] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    @property
    def exit_code(self) -> int:
        return 0 if self.ok else 1

    def of_kind(self, kind: FailureKind) -> list[Failure]:
        return [f for f in self.failures if f.kind is kind]

    def render(self) -> str:
        lines = [str(f) for f in self.failures]
        lines.append(f"ESCAPES ({len(self.escapes)}), every one listed:")
        for e in self.escapes:
            extra = f" value={e.value}" if e.value else ""
            extra += f" of={','.join(map(str, e.of))}" if e.of else ""
            lines.append(f"  L{e.span.line}:C{e.span.col}  {e.kind:<5} {e.span.display!r}{extra}")
        passed = sum(c.passed for c in self.figures)
        lines.append(
            f"figures recomputed: {len(self.figures)} ({passed} within tolerance); "
            f"claims checked: {len(self.claims)}"
        )
        lines.append(f"RESULT: {'PASS' if self.ok else 'FAIL'} ({len(self.failures)} failures)")
        return "\n".join(lines)


# --- the pipeline the validator recomputes from ------------------------------------------
@dataclass
class PipelineContext:
    """Computed results and peer definitions for recomputation. ``results`` is the
    MetricResults frame; ``groups`` maps RSSD ID to medoid cluster; ``knn`` is the
    nearest-neighbour space (None if not built). Nothing narrative-side is stored here:
    scorecards are computed on first use from these inputs and memoized for the run."""

    results: pd.DataFrame
    groups: pd.Series
    knn: KnnSpace | None = None
    seed: int = PIPELINE_SEED
    resamples: int = DEFAULT_RESAMPLES
    names: pd.Series | None = None
    _cards: dict[tuple[int, str, str], pd.DataFrame] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._periods = {d.date().isoformat() for d in pd.to_datetime(self.results["report_date"])}
        self._entities = set(self.results["rssd_id"].astype("int64").tolist())
        self._metrics = set(self.results["metric"].unique())

    def has_period(self, period: str) -> bool:
        return period in self._periods

    def has_entity(self, rssd: int) -> bool:
        return rssd in self._entities

    def computes(self, metric: str) -> bool:
        return metric in self._metrics

    def own(self, rssd: int, metric: str, period: str) -> tuple[float | None, str]:
        """The institution's own value, or None with its null reason."""
        date = parse_report_date(period)
        r = self.results
        rows = r[(r["rssd_id"] == rssd) & (r["metric"] == metric) & (r["report_date"] == date)]
        if rows.empty:
            return None, "no row in the pipeline results"
        v = rows["value"].iloc[0]
        if pd.isna(v):
            return None, str(rows["null_reason"].iloc[0])
        return float(v), ""

    def _evaluate(self, rssd: int, metric: str, period: str, peers: str) -> GapResult | str:
        if self.own(rssd, metric, period)[1] == "no row in the pipeline results":
            return "no row in the pipeline results"
        if peers == "cluster":
            return compare(
                self.results, rssd, metric, period, cluster_peers_of(self.groups, rssd),
                seed=self.seed, resamples=self.resamples,
            )  # fmt: skip
        assert self.knn is not None
        s = self.knn.peers(self.results, rssd, metric, period)
        return compare(
            self.results, rssd, metric, period, s.peer_ids, seed=self.seed,
            resamples=self.resamples, peer_set="knn", coverage=s.coverage,
        )  # fmt: skip

    def scorecard(self, rssd: int, period: str, peers: str) -> pd.DataFrame:
        """The institution's scorecard against one peer definition, indexed by metric: the
        whole declared BH family plus every other computed bank-level metric."""
        key = (rssd, period, peers)
        if key not in self._cards:
            if peers == "cluster" and rssd not in self.groups.index:
                raise LookupError(f"RSSD {rssd} is in no medoid cluster")
            if peers == "knn" and (self.knn is None or rssd not in set(self.knn.ids.tolist())):
                raise LookupError(f"no kNN peer set for RSSD {rssd}")
            metrics = list(
                dict.fromkeys([*GATED_FAMILY, *(m for m in METRICS if m in self._metrics)])
            )
            metrics = [m for m in metrics if METRICS[m].source.name != "TCCP"]
            card = scorecard_from([(m, self._evaluate(rssd, m, period, peers)) for m in metrics])
            self._cards[key] = card.set_index("metric")
        return self._cards[key]


# --- checks ------------------------------------------------------------------------------
def _fail(report: Report, kind: FailureKind, span: object, message: str) -> None:
    s = span  # a markers._Span
    report.failures.append(
        Failure(kind, s.line, s.col, s.display, message)  # type: ignore[attr-defined]
    )


def _reference_problem(ctx: PipelineContext, metric: str, rssd: int, period: str) -> str | None:
    if metric not in METRICS:
        return f"unknown metric key {metric!r}"
    if not ctx.computes(metric) or METRICS[metric].source.name == "TCCP":
        return f"metric {metric!r} is not computed at bank level by the pipeline"
    if not ctx.has_period(period):
        return f"no such period in the pipeline: {period}"
    if not ctx.has_entity(rssd):
        return f"no such entity in the pipeline: RSSD {rssd}"
    return None


def _row(ctx: PipelineContext, rssd: int, period: str, peers: str, metric: str) -> pd.Series:
    card = ctx.scorecard(rssd, period, peers)
    return card.loc[[metric]].iloc[0] if metric in card.index else pd.Series(
        {"significance_raw": "NO_VALUE", "null_reason": "not on the scorecard"}
    )  # fmt: skip


def _get(row: pd.Series, col: str) -> float | None:
    v = row.get(col)
    if v is None or (isinstance(v, float) and math.isnan(v)) or pd.isna(v):
        return None
    return float(v)


def _check_figure(
    ctx: PipelineContext, f: Figure, tolerances: Mapping[str, float], report: Report
) -> None:
    problem = _reference_problem(ctx, f.metric, f.rssd, f.period)
    if problem:
        _fail(report, FailureKind.UNKNOWN_REFERENCE, f.span, problem)
        return
    units = allowed_units(f.metric, f.stat)
    if f.unit not in units:
        _fail(
            report,
            FailureKind.UNIT,
            f.span,
            f"{f.stat} of {f.metric} ({METRICS[f.metric].unit.name}) cannot be written in "
            f"{f.unit}; allowed: {', '.join(units) or 'none'}",
        )
        return
    parsed = parse_number(f.span.display)
    assert not isinstance(parsed, str)
    rest = parsed[1]
    if not re.fullmatch(DISPLAY_UNITS[f.unit].words, rest, re.IGNORECASE):
        _fail(
            report,
            FailureKind.UNIT,
            f.span,
            f"display text {rest!r} does not read as {DISPLAY_UNITS[f.unit].description}",
        )
        return
    if "$" in f.span.display and not f.unit.startswith("usd"):
        _fail(report, FailureKind.UNIT, f.span, "a dollar sign on a figure that is not dollars")
        return
    raw: float | None
    if f.stat == "value":
        raw, reason = ctx.own(f.rssd, f.metric, f.period)
        if raw is None:
            _fail(report, FailureKind.NOT_COMPUTED, f.span, f"no value: {reason}")
            return
    else:
        try:
            row = _row(ctx, f.rssd, f.period, f.peers, f.metric)
        except LookupError as exc:
            _fail(report, FailureKind.NOT_COMPUTED, f.span, str(exc))
            return
        sig = row["significance_raw"]
        if sig == "NO_VALUE":
            _fail(report, FailureKind.NOT_COMPUTED, f.span, f"no value: {row['null_reason']}")
            return
        if f.stat in ("gap_to_median", "gap_to_median_iqr") and sig == "DESCRIPTOR":
            _fail(
                report,
                FailureKind.DESCRIPTOR_CLAIM,
                f.span,
                f"{f.metric} is a descriptor (higher_is_better is None): it has no gap",
            )
            return
        col = {
            "peer_median": "peer_median",
            "gap_to_median": "gap",
            "gap_to_median_iqr": "standardized_gap",
            "percentile": "rank",
            "peers_contributing": "contributing",
        }[f.stat]
        raw = _get(row, col)
        if raw is None:
            why = (
                "underpowered: no gap, median or position is computed"
                if (sig == "UNDERPOWERED")
                else "not computed"
            )
            _fail(report, FailureKind.NOT_COMPUTED, f.span, f"{f.stat}: {why}")
            return
    expected = raw * units[f.unit]
    check = FigureCheck(f, f.number, expected, tolerances[f.unit])
    report.figures.append(check)
    if not check.passed:
        _fail(
            report,
            FailureKind.FIGURE_MISMATCH,
            f.span,
            f"{f.metric} RSSD {f.rssd} {f.period} {f.stat}/{f.peers}: cited {f.number:g} "
            f"{f.unit}, recomputed {expected:.6g} {f.unit}, |difference| "
            f"{abs(check.difference):.6g} > tolerance {tolerances[f.unit]:g} {f.unit}",
        )


def _claim_words(c: Claim) -> str:
    """The claim's own words, with its nested figures blanked."""
    d = c.span.display
    for f in c.figures:
        a = f.span.start - c.span.display_start
        d = d[:a] + " " * (f.span.end - f.span.start) + d[a + f.span.end - f.span.start :]
    return d


def _check_claim(ctx: PipelineContext, c: Claim, report: Report) -> None:
    report.claims.append(c)
    problem = _reference_problem(ctx, c.metric, c.rssd, c.period)
    if problem:
        _fail(report, FailureKind.UNKNOWN_REFERENCE, c.span, problem)
        return
    for f in c.figures:
        if (f.metric, f.rssd, f.period) != (c.metric, c.rssd, c.period) or (
            f.peers not in (c.peers, "none")
        ):
            _fail(
                report,
                FailureKind.GATE_CONTRADICTION,
                f.span,
                "a figure inside a claim must cite the claim's metric, entity, period and peers",
            )
    words = _claim_words(c)
    descriptor = is_descriptor(c.metric)
    if descriptor:
        if c.kind != "position":
            _fail(
                report,
                FailureKind.DESCRIPTOR_CLAIM,
                c.span,
                f"{c.metric} is a descriptor: it is never gated, so no {c.kind} claim exists",
            )
            return
        hit = _BETTER.search(words) or _WORSE.search(words) or _MAGNITUDE.search(words)
        if hit:
            _fail(
                report,
                FailureKind.DESCRIPTOR_CLAIM,
                c.span,
                f"performance or magnitude language ({hit.group(0)!r}) about a descriptor",
            )
            return
    try:
        row = _row(ctx, c.rssd, c.period, c.peers, c.metric)
    except LookupError as exc:
        _fail(report, FailureKind.NOT_COMPUTED, c.span, str(exc))
        return
    if row["significance_raw"] == "NO_VALUE":
        _fail(report, FailureKind.NOT_COMPUTED, c.span, f"no value: {row['null_reason']}")
        return
    if c.kind == "position":
        q = _get(row, "quartile")
        if q is None:
            _fail(report, FailureKind.NOT_COMPUTED, c.span, "no position is computed")
        elif int(q) != c.quartile:
            _fail(
                report,
                FailureKind.GATE_CONTRADICTION,
                c.span,
                f"claim says quartile {c.quartile}; the pipeline says quartile {int(q)}",
            )
        bad = _SIGNIFICANT.search(words) or _EQUIVALENCE.search(words)
        if bad:
            _fail(
                report,
                FailureKind.CLAIM_WORDING,
                c.span,
                f"{bad.group(0)!r} in a position claim: position says nothing about the gate",
            )
        return
    cell = row[GATE_COLUMN]
    if cell != _EXPECTED_CELL[c.kind]:
        _fail(
            report,
            FailureKind.GATE_CONTRADICTION,
            c.span,
            f"claim says {c.kind}; the gate (BH-adjusted, floor {DEFAULT_FLOOR:g}) says {cell}",
        )
        return
    gap = _get(row, "gap")
    if c.dir is not None and gap is not None and (gap > 0) != (c.dir == "above"):
        _fail(
            report,
            FailureKind.GATE_CONTRADICTION,
            c.span,
            f"claim says {c.dir} peers; the gap to the peer median is {gap:+.6g}",
        )
    # Wording must not overstate the kind.
    if c.kind != "material" and (m := _MAGNITUDE.search(words)):
        _fail(
            report,
            FailureKind.CLAIM_WORDING,
            c.span,
            f"{m.group(0)!r} in a {c.kind} claim: only a material gap may be called large",
        )
    if c.kind in ("not_significant", "underpowered"):
        if c.kind == "underpowered" and (m := _SIGNIFICANT.search(words)):
            _fail(report, FailureKind.CLAIM_WORDING, c.span, f"{m.group(0)!r}: nothing was tested")
        elif c.kind == "not_significant":
            stripped = _NEGATED_SIG.sub(" ", words)
            if m := _SIGNIFICANT.search(stripped):
                _fail(report, FailureKind.CLAIM_WORDING, c.span, f"{m.group(0)!r} unnegated")
        for rx, what in ((_UP, "direction"), (_DOWN, "direction"), (_EQUIVALENCE, "equivalence")):
            if m := rx.search(words):
                _fail(
                    report,
                    FailureKind.CLAIM_WORDING,
                    c.span,
                    f"{what} language {m.group(0)!r} in a {c.kind} claim: "
                    + (
                        "too few peers were available to test anything"
                        if c.kind == "underpowered"
                        else "no difference from peers was established, and none is denied"
                    ),
                )
        return
    # material / small: direction words must agree with dir.
    hib = METRICS[c.metric].higher_is_better
    up = (
        bool(_UP.search(words))
        or bool(hib and _BETTER.search(words))
        or bool(hib is False and _WORSE.search(words))
    )
    down = (
        bool(_DOWN.search(words))
        or bool(hib and _WORSE.search(words))
        or bool(hib is False and _BETTER.search(words))
    )
    if (c.dir == "above" and down and not up) or (c.dir == "below" and up and not down):
        _fail(
            report,
            FailureKind.CLAIM_WORDING,
            c.span,
            f"wording points the other way from dir={c.dir} (higher_is_better={hib})",
        )


def _check_escape(ctx: PipelineContext, e: Escape, report: Report) -> None:
    report.escapes.append(e)
    d = e.span.display.strip()
    if e.kind == "year":
        if not (re.fullmatch(r"\d{4}", d) and 1900 <= int(d) <= 2100):
            _fail(report, FailureKind.BAD_ESCAPE, e.span, "a year escape must be a year, 1900-2100")
    elif e.kind == "date":
        try:
            ok = pd.Timestamp(d).date().isoformat() == e.value
        except (ValueError, TypeError):
            ok = False
        if not ok:
            _fail(report, FailureKind.BAD_ESCAPE, e.span, f"display does not read as {e.value}")
    elif e.kind == "rssd":
        if not d.isdigit() or not ctx.has_entity(int(d)):
            _fail(report, FailureKind.BAD_ESCAPE, e.span, "not an RSSD ID in the pipeline")
    else:  # count
        if len(set(e.of)) != len(e.of):
            _fail(report, FailureKind.BAD_ESCAPE, e.span, "count lists an entity twice")
        elif not d.isdigit() or int(d) != len(e.of):
            _fail(
                report,
                FailureKind.BAD_ESCAPE,
                e.span,
                f"count escape says {d}; {len(e.of)} entities are listed",
            )
        missing = [i for i in e.of if not ctx.has_entity(i)]
        if missing:
            _fail(report, FailureKind.BAD_ESCAPE, e.span, f"unknown entities counted: {missing}")


def _scan(doc: Document, text: str, rx: re.Pattern[str]) -> list[tuple[int, int, str]]:
    out = []
    for m in rx.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        col = m.start() - (text.rfind("\n", 0, m.start()) + 1) + 1
        out.append((line, col, m.group(0)))
    return out


def validate(
    text: str, context: PipelineContext, tolerances: Mapping[str, float] = TOLERANCES
) -> Report:
    """Validate a narrative against the pipeline. Takes the text only: which model, person
    or tool wrote it is not an input. Every failure is collected; nothing stops at the
    first."""
    report = Report()
    doc = parse(text)
    for err in doc.errors:
        report.failures.append(Failure(FailureKind.PARSE, err.line, err.col, err.raw, err.message))
    for f in doc.figures:
        _check_figure(context, f, tolerances, report)
    for c in doc.claims:
        _check_claim(context, c, report)
    for e in doc.escapes:
        _check_escape(context, e, report)
    for line, col, tok in _scan(doc, doc.bare, _NUMERAL):
        report.failures.append(
            Failure(
                FailureKind.UNCITED_NUMERAL,
                line,
                col,
                tok,
                "a figure must carry a fig marker; a non-figure numeral needs an explicit escape",
            )
        )
    for line, col, tok in _scan(doc, doc.unbound, _GATE):
        report.failures.append(
            Failure(
                FailureKind.UNBOUND_CLAIM,
                line,
                col,
                tok,
                "comparison or gate language must sit inside a claim marker the gate can check",
            )
        )
    report.failures.sort(key=lambda f: (f.line, f.col))
    return report


# --- command line ------------------------------------------------------------------------
def real_context(report_date: str, *, seed: int = PIPELINE_SEED) -> PipelineContext:
    """The pipeline on one cached quarter, offline: metric results, M5.1 medoid clusters
    and the kNN space, exactly as the scorecard scripts build them."""
    from issuer_benchmark.metrics.compute import compute_metrics
    from issuer_benchmark.peers.features import build_features
    from issuer_benchmark.peers.validate import (
        cluster_at_ubpr_granularity,
        load_ubpr_peer_groups,
    )
    from issuer_benchmark.sources import assemble_bank_quarters
    from issuer_benchmark.sources.base import Cache, RefreshPolicy
    from issuer_benchmark.sources.call_report import load_call_report
    from issuer_benchmark.sources.ubpr import load_ubpr

    cache, policy = Cache(), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(report_date, cache, policy)
    ub, uv = load_ubpr(report_date, cache, policy)
    bank = assemble_bank_quarters(cr, ub)
    results = compute_metrics(bank).frame
    fs = build_features(bank)
    pg = cluster_at_ubpr_granularity(fs, load_ubpr_peer_groups(uv.path, report_date), seed=seed)
    groups = pg.assignments.set_index("rssd_id")["cluster"]
    return PipelineContext(results, groups, KnnSpace(fs), seed=seed, names=fs.names)


def main(
    argv: Sequence[str] | None = None,
    *,
    context_factory: Callable[[str], PipelineContext] | None = None,
) -> int:
    ap = argparse.ArgumentParser(
        prog="issuer-benchmark validate-narrative",
        description="Recompute every cited figure and check every claim; exit 1 on any failure.",
    )
    ap.add_argument("draft", type=Path)
    ap.add_argument("--date", default="2025-12-31", help="report date whose pipeline to load")
    args = ap.parse_args(argv)
    ctx = (context_factory or real_context)(args.date)
    report = validate(args.draft.read_text(encoding="utf-8"), ctx)
    print(report.render())
    return report.exit_code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
