"""The materiality gate: is an institution's distance from its peers real AND large?

For one institution, metric, report date and peer set:

* **gap** = the institution's value - the median of its peers' values (peers with a value;
  the institution is never its own peer). It is reported in two forms: in reading units
  (basis points for ratios, percentage points for UBPR percentages, dollars for amounts)
  and **standardized**, as gap / the peers' interquartile range (IQR).
* **Significance** (M6, unchanged): resample the peer institutions (``analysis.bootstrap``);
  SIGNIFICANT when the 95% percentile interval of the gap excludes 0; UNDERPOWERED, with no
  interval, when fewer than ``MIN_CONTRIBUTORS`` peers contribute.
* **The gate is a conjunction** (M6.1): a gap is **material** only when it is significant
  AND |standardized gap| >= the floor. Every tested result lands in exactly one of four
  cells, and all four are reported:

  - SIGNIFICANT_AND_LARGE: material;
  - SIGNIFICANT_BUT_SMALL: real but economically trivial, which is common in large peer
    groups, where the median is pinned down precisely;
  - NOT_SIGNIFICANT;
  - UNDERPOWERED: not tested, never read as "no gap".

  An institution with no value of its own is not tested, and its null reason is reported.

* **Descriptors are not gated** (M6.2). A metric declared ``higher_is_better = None``
  (total assets, card loans, card share of loans, deposits / assets, allowance coverage)
  says what kind of bank this is, not how well it performs: JPMorgan at 65 IQRs above its
  peers' median on total assets is a statement that it is large, not a finding. Such a
  metric gets no significance, no effect size and no cell. It is reported descriptively
  (value, peer median, percentile position and quartile, with coverage) and marked
  DESCRIPTOR in every gate column, so the exclusion is visible rather than silent. It is
  outside the BH family and outside the underpowered census, because it is never tested.

FLOOR: 0.5 IQR by default. In a symmetric peer distribution the quartiles lie half an IQR
from the median, so a gap of at least 0.5 IQR places the institution outside its peers'
middle half: it is not a typical peer on that metric. Results are reported at 0.25, 0.5 and
1.0 so the dependence on the floor is visible. The floor is not tuned to a count of
findings. Where the peer IQR is 0 (e.g. card loans among banks most of which have none),
any nonzero gap is infinitely large relative to the peers' spread, and the standardized
gap is +-inf.

MINIMUM CONTRIBUTORS = 20 (M6). Set before any real result was seen, by simulation: the
smallest peer count at which the 95% percentile-bootstrap interval for a median covered the
true median at least 93% of the time under normal, log-normal (sigma 1) and t(3) data, at
that count and every larger count tested (5-40). Coverage at 20 was 0.938 / 0.938 / 0.944.

PEER SETS. ``gap_test`` compares against the medoid-cluster peer group, the primary and
explainable one. ``compare`` takes any explicit peer set; ``peers.knn`` builds the
nearest-neighbour one, used alongside the cluster, never instead of it.

MULTIPLE COMPARISONS. Benjamini-Hochberg at q = 0.05 within each institution's scorecard
(one peer definition at a time).

THE FAMILY IS DECLARED, NOT INCIDENTAL (M7 step 0). The correction runs over
``GATED_FAMILY``: every bank-level dictionary metric with a declared direction, fixed in
code, for one institution, one period and one peer definition. A family member that is
UNDERPOWERED or has no value for that institution is absent from the set, never counted
as a non-rejection. So the denominator m is the number of family members actually tested,
and it can only differ between institutions through coverage, which is reported
(``bh_family_tested``). What a caller asks to see never changes it: ``scorecard`` always
evaluates the whole family and only then selects the requested rows, and ``scorecard_from``
refuses a result set that omits a family member or tests a metric outside the family.

Raw and adjusted results are both reported; **the narrative
uses the BH-adjusted significance inside the gate**, because a scorecard is read as a set.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np
import pandas as pd

from issuer_benchmark.analysis.bootstrap import (
    DEFAULT_RESAMPLES,
    bootstrap_medians,
    percentile_interval,
    rng_for,
)
from issuer_benchmark.analysis.quartiles import quartile_position
from issuer_benchmark.metrics.aggregate import Coverage
from issuer_benchmark.metrics.dictionary import METRICS, Unit
from issuer_benchmark.schema.keys import parse_report_date

__all__ = [
    "ALPHA",
    "DEFAULT_FLOOR",
    "FDR_Q",
    "FLOORS",
    "GATED_FAMILY",
    "MIN_CONTRIBUTORS",
    "Cell",
    "GapResult",
    "Significance",
    "benjamini_hochberg",
    "cell_of",
    "is_descriptor",
    "cluster_peers_of",
    "compare",
    "gap_in_units",
    "gap_test",
    "scorecard",
    "underpowered_census",
]

MIN_CONTRIBUTORS = 20
ALPHA = 0.05  # two-sided; the interval is the 1 - ALPHA percentile interval
FDR_Q = 0.05
# Materiality floor on |gap| / peer IQR (M6.1). 0.5 is the default: in a symmetric peer
# distribution the quartiles sit half an IQR from the median, so a gap of at least 0.5 IQR
# puts the institution beyond its peers' middle half, i.e. not a typical peer. 0.25 and 1.0
# are reported alongside so a reader sees how much the conclusion depends on the floor.
DEFAULT_FLOOR = 0.5
FLOORS = (0.25, 0.5, 1.0)


class Significance(Enum):
    SIGNIFICANT = "the interval of the gap excludes 0"
    NOT_SIGNIFICANT = "the interval of the gap includes 0"
    UNDERPOWERED = f"fewer than {MIN_CONTRIBUTORS} contributing peers: no interval produced"
    DESCRIPTOR = "higher_is_better is None: reported descriptively, never gated"


def _gated_family() -> tuple[str, ...]:
    return tuple(
        m for m, d in METRICS.items() if d.higher_is_better is not None and d.source.name != "TCCP"
    )


def is_descriptor(metric: str) -> bool:
    """True for a dictionary metric whose direction is declared not meaningful. A metric
    outside the dictionary has no declaration and is gated."""
    return metric in METRICS and METRICS[metric].higher_is_better is None


class Cell(Enum):
    """The four outcomes of the materiality gate. Exactly one applies to every tested
    (institution, metric, peer set). Only SIGNIFICANT_AND_LARGE is "material"."""

    SIGNIFICANT_AND_LARGE = "interval excludes 0 and |gap| / peer IQR >= floor: material"
    SIGNIFICANT_BUT_SMALL = "interval excludes 0 but |gap| / peer IQR < floor: real, trivial"
    NOT_SIGNIFICANT = "interval includes 0"
    UNDERPOWERED = f"fewer than {MIN_CONTRIBUTORS} contributing peers: not tested"


# The Benjamini-Hochberg family, fixed in code: bank-level metrics with a declared direction.
GATED_FAMILY: tuple[str, ...] = _gated_family()


def cell_of(significance: Significance, standardized_gap: float | None, floor: float) -> Cell:
    """The gate: material only when significant AND large. A descriptor has no gate
    outcome, so asking for its cell is an error rather than a default."""
    if significance is Significance.DESCRIPTOR:
        raise ValueError("a descriptor (higher_is_better is None) is not gated")
    if significance is Significance.UNDERPOWERED:
        return Cell.UNDERPOWERED
    if significance is Significance.NOT_SIGNIFICANT:
        return Cell.NOT_SIGNIFICANT
    assert standardized_gap is not None
    return (
        Cell.SIGNIFICANT_AND_LARGE if abs(standardized_gap) >= floor else Cell.SIGNIFICANT_BUT_SMALL
    )


def gap_in_units(gap: float, unit: Unit) -> tuple[float, str]:
    """The gap in reading units: basis points for ratios, percentage points for UBPR
    percentages, dollars for amounts reported in USD thousands."""
    if unit is Unit.RATIO:
        return gap * 10_000, "bp"
    if unit is Unit.PERCENT:
        return gap, "pp"
    if unit is Unit.USD_THOUSANDS:
        return gap * 1_000, "USD"
    raise ValueError(f"no reading unit for {unit}")


@dataclass(frozen=True)
class GapResult:
    rssd_id: int
    metric: str
    report_date: pd.Timestamp
    value: float
    coverage: Coverage
    significance: Significance
    peer_set: str = "cluster"
    peer_median: float | None = None
    gap: float | None = None
    peer_iqr: float | None = None
    standardized_gap: float | None = None  # gap / IQR; +-inf when the IQR is 0 and gap != 0
    interval: tuple[float, float] | None = None
    p_value: float | None = None
    rank: float | None = None
    quartile: int | None = None
    rank_interval: tuple[float, float] | None = None

    @property
    def gated(self) -> bool:
        return self.significance is not Significance.DESCRIPTOR

    def cell(self, floor: float = DEFAULT_FLOOR) -> Cell:
        return cell_of(self.significance, self.standardized_gap, floor)


def _metric_rows(results: pd.DataFrame, metric: str, date: pd.Timestamp) -> pd.DataFrame:
    rows = results[(results["metric"] == metric) & (results["report_date"] == date)]
    return rows.set_index("rssd_id")


def cluster_peers_of(groups: pd.Series, rssd_id: int) -> pd.Index:
    """The other members of the institution's medoid-cluster peer group."""
    if rssd_id not in groups.index:
        raise KeyError(f"{rssd_id} is not in any peer group")
    members = groups.index[(groups == groups.loc[rssd_id]).to_numpy()]
    return members.drop(rssd_id)


def compare(
    results: pd.DataFrame,
    rssd_id: int,
    metric: str,
    report_date: object,
    peer_ids: pd.Index,
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    peer_set: str = "cluster",
    coverage: Coverage | None = None,
) -> GapResult | str:
    """The gate for one (institution, metric, date) against an explicit peer set. Returns
    the institution's null reason (a string) if it has no value of its own.

    ``coverage`` may be supplied by a peer definition that already chose its contributors
    (kNN); otherwise it is computed over ``peer_ids``.
    """
    date = parse_report_date(report_date)
    rows = _metric_rows(results, metric, date)
    if rssd_id not in rows.index:
        raise KeyError(f"{rssd_id} has no {metric} row on {date.date()}")
    if rssd_id in peer_ids:
        raise ValueError("an institution is never its own peer")
    own = rows["value"].astype("Float64").to_numpy(dtype="float64", na_value=np.nan)
    value = float(own[rows.index.get_loc(rssd_id)])
    if np.isnan(value):
        return str(rows["null_reason"].loc[rssd_id])
    peers = rows.reindex(peer_ids)
    vals = peers["value"].astype("Float64")
    contributing = vals.notna().to_numpy()
    if coverage is None:
        reason = peers["null_reason"].astype("object")
        not_eligible = (reason == "NOT_APPLICABLE").to_numpy() & ~contributing
        coverage = Coverage(
            contributing=int(contributing.sum()),
            eligible_not_contributing=int((~contributing & ~not_eligible).sum()),
            not_eligible=int(not_eligible.sum()),
        )
    x = vals[contributing].to_numpy(dtype="float64")
    if is_descriptor(metric):
        # Position only: no gap, no effect size, no interval, no p-value, no cell.
        if x.size == 0:
            return GapResult(
                rssd_id, metric, date, value, coverage, Significance.DESCRIPTOR, peer_set
            )
        pos = quartile_position(
            value, x, rng_for(seed, "rank", rssd_id, metric, date.date()), resamples
        )
        return GapResult(
            rssd_id,
            metric,
            date,
            value,
            coverage,
            Significance.DESCRIPTOR,
            peer_set,
            peer_median=float(np.median(x)),
            rank=pos.rank,
            quartile=pos.quartile,
            rank_interval=pos.rank_interval,
        )
    if x.size < MIN_CONTRIBUTORS:
        return GapResult(
            rssd_id, metric, date, value, coverage, Significance.UNDERPOWERED, peer_set
        )
    rng = rng_for(seed, rssd_id, metric, date.date())
    gaps = value - bootstrap_medians(x, rng, resamples)
    interval = percentile_interval(gaps, 1 - ALPHA)
    p = min(1.0, 2 * min(float((gaps <= 0).mean()), float((gaps >= 0).mean())))
    median = float(np.median(x))
    q1, q3 = np.quantile(x, [0.25, 0.75])
    iqr = float(q3 - q1)
    gap = value - median
    if iqr > 0:
        std_gap = gap / iqr
    else:  # no spread in the peers' middle half: any nonzero gap is large relative to it
        std_gap = 0.0 if gap == 0 else float(np.sign(gap) * np.inf)
    pos = quartile_position(
        value, x, rng_for(seed, "rank", rssd_id, metric, date.date()), resamples
    )
    significant = interval[0] > 0 or interval[1] < 0
    return GapResult(
        rssd_id,
        metric,
        date,
        value,
        coverage,
        Significance.SIGNIFICANT if significant else Significance.NOT_SIGNIFICANT,
        peer_set,
        peer_median=median,
        gap=gap,
        peer_iqr=iqr,
        standardized_gap=std_gap,
        interval=interval,
        p_value=p,
        rank=pos.rank,
        quartile=pos.quartile,
        rank_interval=pos.rank_interval,
    )


def gap_test(
    results: pd.DataFrame,
    groups: pd.Series,
    rssd_id: int,
    metric: str,
    report_date: object,
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
) -> GapResult | str:
    """The gate against the institution's medoid-cluster peer group (the primary peers)."""
    return compare(
        results,
        rssd_id,
        metric,
        report_date,
        cluster_peers_of(groups, rssd_id),
        seed=seed,
        resamples=resamples,
    )


def benjamini_hochberg(p_values: np.ndarray, q: float = FDR_Q) -> tuple[np.ndarray, np.ndarray]:
    """Benjamini-Hochberg step-up procedure. Returns (rejected, adjusted p-values).

    Sort the m p-values ascending; find the largest i with p_(i) <= i * q / m; reject the
    hypotheses with the i smallest p-values. Adjusted p_(i) = min over j >= i of
    m * p_(j) / j, capped at 1.
    """
    p = np.asarray(p_values, dtype="float64")
    m = p.size
    if m == 0:
        return np.zeros(0, dtype=bool), np.zeros(0)
    order = np.argsort(p, kind="stable")
    ranked = p[order]
    passes = ranked <= (np.arange(1, m + 1) * q / m)
    rejected = np.zeros(m, dtype=bool)
    if passes.any():
        rejected[order[: int(np.max(np.flatnonzero(passes))) + 1]] = True
    adjusted_sorted = np.minimum.accumulate((ranked * m / np.arange(1, m + 1))[::-1])[::-1]
    adjusted = np.empty(m)
    adjusted[order] = np.minimum(adjusted_sorted, 1.0)
    return rejected, adjusted


def scorecard_from(
    gap_results: list[tuple[str, GapResult | str]],
    *,
    family: tuple[str, ...] = GATED_FAMILY,
    floors: tuple[float, ...] = FLOORS,
    q: float = FDR_Q,
) -> pd.DataFrame:
    """Rows for one institution and one peer definition: significance raw and after
    Benjamini-Hochberg, effect size in reading units and standardized, and the four-cell
    gate at every floor, raw and after BH. The BH family is the metrics tested here.

    A descriptor gets a row with value, peer median, rank and quartile, and DESCRIPTOR in
    every significance and cell column: excluded from the gate, visibly.

    The BH family is ``family`` (default ``GATED_FAMILY``). Every member must be present in
    ``gap_results``; a tested metric outside it is an error. The denominator is the number
    of members tested here (``bh_family_tested``)."""
    present = [m for m, _ in gap_results]
    missing = [m for m in family if m not in present]
    if missing:
        raise ValueError(f"family members not evaluated: {missing}; m would be incidental")
    rows: list[dict[str, object]] = []
    for metric, r in gap_results:
        if isinstance(r, str):
            rows.append({"metric": metric, "significance_raw": "NO_VALUE", "null_reason": r})
            continue
        row: dict[str, object] = {
            "metric": metric,
            "peer_set": r.peer_set,
            "value": r.value,
            "contributing": r.coverage.contributing,
            "eligible_not_contributing": r.coverage.eligible_not_contributing,
            "not_eligible": r.coverage.not_eligible,
            "significance_raw": r.significance.name,
        }
        if r.rank_interval is not None:  # 95% bootstrap interval of the percentile rank
            row |= {"rank_low": r.rank_interval[0], "rank_high": r.rank_interval[1]}
        if not r.gated:
            row |= {"peer_median": r.peer_median, "rank": r.rank, "quartile": r.quartile}
        elif r.gap is not None:
            # A metric outside the dictionary has no declared unit: standardized gap only.
            units, label = (
                gap_in_units(r.gap, METRICS[metric].unit) if metric in METRICS else (np.nan, "")
            )
            row |= {
                "peer_median": r.peer_median,
                "gap": r.gap,
                "gap_in_units": units,
                "units": label,
                "peer_iqr": r.peer_iqr,
                "standardized_gap": r.standardized_gap,
                "ci_low": r.interval[0] if r.interval else None,
                "ci_high": r.interval[1] if r.interval else None,
                "p_value": r.p_value,
                "rank": r.rank,
                "quartile": r.quartile,
            }
        rows.append(row)
    out = pd.DataFrame(rows)
    tested = out["significance_raw"].isin(
        [Significance.SIGNIFICANT.name, Significance.NOT_SIGNIFICANT.name]
    )
    outside = out.loc[tested & ~out["metric"].isin(family), "metric"].tolist()
    if outside:
        raise ValueError(f"gated metrics outside the declared family: {outside}")
    out["bh_family_tested"] = int(tested.sum())
    out["p_adjusted"] = np.nan
    out["significance_bh"] = out["significance_raw"]
    if tested.any():
        rejected, adjusted = benjamini_hochberg(out.loc[tested, "p_value"].to_numpy(), q)
        out.loc[tested, "p_adjusted"] = adjusted
        out.loc[tested, "significance_bh"] = np.where(
            rejected, Significance.SIGNIFICANT.name, Significance.NOT_SIGNIFICANT.name
        )
    std = out["standardized_gap"] if "standardized_gap" in out else pd.Series(np.nan, out.index)
    for f in floors:
        for kind in ("raw", "bh"):
            out[f"cell_{kind}_{f:g}"] = [
                s
                if s in ("NO_VALUE", Significance.DESCRIPTOR.name)
                else cell_of(Significance[s], None if pd.isna(g) else float(g), f).name
                for s, g in zip(out[f"significance_{kind}"], std, strict=True)
            ]
    return out


def scorecard(
    results: pd.DataFrame,
    groups: pd.Series,
    rssd_id: int,
    report_date: object,
    metrics: list[str],
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    family: tuple[str, ...] = GATED_FAMILY,
    q: float = FDR_Q,
    floors: tuple[float, ...] = FLOORS,
) -> pd.DataFrame:
    """One institution's scorecard against its medoid-cluster peers: the rows for
    ``metrics``, with BH computed over the whole declared ``family`` whichever rows are
    requested."""
    evaluated = list(dict.fromkeys([*family, *metrics]))
    card = scorecard_from(
        [
            (m, gap_test(results, groups, rssd_id, m, report_date, seed=seed, resamples=resamples))
            for m in evaluated
        ],
        family=family,
        floors=floors,
        q=q,
    )
    card = card.set_index("metric").loc[list(metrics)].reset_index()
    return card


def underpowered_census(
    results: pd.DataFrame, groups: pd.Series, report_date: object
) -> pd.DataFrame:
    """For every (institution, metric) on the date where the institution has a value: how
    many peers contribute, and whether the pair is underpowered. No bootstrap is run.

    Descriptors are listed with ``gated`` False and are never underpowered: they are not
    tested, so there is no power to lack."""
    date = parse_report_date(report_date)
    r = results[results["report_date"] == date].copy()
    r = r[r["rssd_id"].isin(groups.index)]
    r["group"] = r["rssd_id"].map(groups)
    r["has_value"] = r["value"].notna()
    contributing = r.groupby(["group", "metric"])["has_value"].transform("sum")
    tested = r[r["has_value"]].copy()
    tested["contributing_peers"] = (contributing[r["has_value"]] - 1).astype(int)
    tested["gated"] = ~tested["metric"].map(is_descriptor).astype(bool)
    tested["underpowered"] = tested["gated"] & (tested["contributing_peers"] < MIN_CONTRIBUTORS)
    return tested[["rssd_id", "metric", "group", "contributing_peers", "gated", "underpowered"]]
