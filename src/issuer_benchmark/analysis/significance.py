"""The materiality gate: is an institution's distance from its peer median real?

For one institution, metric, report date and peer group:

* **gap** = the institution's value - the median of its peers' values. Peers are the other
  members of its peer group with a value for that metric and date (it is never its own peer).
* The peers are resampled with replacement (axis: institution; see ``analysis.bootstrap``),
  giving a bootstrap distribution of the gap and its 95% percentile interval.
* **Three decisions, never two:**
  - MATERIAL: the interval excludes 0, i.e. the institution sits outside the interval of
    the peer median;
  - NOT_MATERIAL: the interval includes 0;
  - UNDERPOWERED: fewer than ``MIN_CONTRIBUTORS`` peers contribute. No interval is
    produced, because a wide interval would read as "no gap", and missing data is not
    evidence of no gap.

  An institution with no value of its own for the metric is not tested at all, and its
  null reason is reported.
* **Coverage** travels with every result: peers contributing, peers eligible but not
  contributing (e.g. interchange not disclosed), and peers not eligible (NOT_APPLICABLE).
  Peers not eligible are outside the resampling universe. A threshold-gated metric is
  bootstrapped over its disclosers only.

What "material" means: the peer median is known precisely enough to say the institution is
above or below it. It is a statement about sampling noise in the peer median, not about how
large or important the gap is. In a big peer group a small gap can be material; the
quartile position and the size of the gap say how far apart they are.

MINIMUM CONTRIBUTORS = 20. Set before any real result was seen, by simulation: the
smallest peer count at which the 95% percentile-bootstrap interval for a median covered the
true median at least 93% of the time (within 2 points of nominal) under normal, log-normal
(sigma 1) and t(3) data, at that count and at every larger count tested (5, 6, 8, 10, 12,
15, 20, 25, 30, 40; 2,000 replications each, B = 999). Coverage at 20 was 0.938 / 0.938 /
0.944; at 15 it was 0.923 / 0.921 / 0.916.

MULTIPLE COMPARISONS. A scorecard tests up to 22 metrics for one institution; at 5% about
one in twenty flags by chance. Benjamini-Hochberg controls the false discovery rate at
q = 0.05 within each institution's scorecard (the family: that institution's tested
metrics on the date). Both decisions are reported. **The narrative uses the BH-adjusted
decision**, because a scorecard is read as a set: a reader acts on "these metrics are
material for this bank". Without the adjustment, every scorecard would reliably show a
spurious material finding. The family is per institution, not per deck: a deck comparing
many institutions answers a separate question for each one.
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
from issuer_benchmark.schema.keys import parse_report_date

__all__ = [
    "ALPHA",
    "FDR_Q",
    "MIN_CONTRIBUTORS",
    "Decision",
    "GapResult",
    "benjamini_hochberg",
    "gap_test",
    "scorecard",
    "underpowered_census",
]

MIN_CONTRIBUTORS = 20
ALPHA = 0.05  # two-sided; the interval is the 1 - ALPHA percentile interval
FDR_Q = 0.05


class Decision(Enum):
    MATERIAL = "the interval of the gap excludes 0"
    NOT_MATERIAL = "the interval of the gap includes 0"
    UNDERPOWERED = f"fewer than {MIN_CONTRIBUTORS} contributing peers: no interval produced"


@dataclass(frozen=True)
class GapResult:
    rssd_id: int
    metric: str
    report_date: pd.Timestamp
    value: float
    coverage: Coverage
    decision: Decision
    peer_median: float | None = None
    gap: float | None = None
    interval: tuple[float, float] | None = None
    p_value: float | None = None
    rank: float | None = None
    quartile: int | None = None
    rank_interval: tuple[float, float] | None = None


def _peers(
    results: pd.DataFrame, groups: pd.Series, rssd_id: int, metric: str, date: pd.Timestamp
) -> tuple[float, str | None, np.ndarray, Coverage]:
    rows = results[(results["metric"] == metric) & (results["report_date"] == date)]
    rows = rows.set_index("rssd_id")
    if rssd_id not in rows.index:
        raise KeyError(f"{rssd_id} has no {metric} row on {date.date()}")
    if rssd_id not in groups.index:
        raise KeyError(f"{rssd_id} is not in any peer group")
    members = groups.index[(groups == groups.loc[rssd_id]).to_numpy()]
    peers = rows.reindex(members.drop(rssd_id))
    value = peers["value"].astype("Float64")
    reason = peers["null_reason"].astype("object")
    contributing = value.notna().to_numpy()
    not_eligible = (reason == "NOT_APPLICABLE").to_numpy() & ~contributing
    cov = Coverage(
        contributing=int(contributing.sum()),
        eligible_not_contributing=int((~contributing & ~not_eligible).sum()),
        not_eligible=int(not_eligible.sum()),
    )
    own = rows["value"].astype("Float64").to_numpy(dtype="float64", na_value=np.nan)
    own_value = float(own[rows.index.get_loc(rssd_id)])
    own_reason = None if not np.isnan(own_value) else str(rows["null_reason"].loc[rssd_id])
    vals = value[contributing].to_numpy(dtype="float64")
    return own_value, own_reason, vals, cov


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
    """The gate for one (institution, metric, date). Returns the institution's null reason
    (a string) if it has no value of its own: there is nothing to test."""
    date = parse_report_date(report_date)
    value, own_reason, peers, cov = _peers(results, groups, rssd_id, metric, date)
    if own_reason is not None:
        return own_reason
    if cov.contributing < MIN_CONTRIBUTORS:
        return GapResult(rssd_id, metric, date, value, cov, Decision.UNDERPOWERED)
    rng = rng_for(seed, rssd_id, metric, date.date())
    medians = bootstrap_medians(peers, rng, resamples)
    gaps = value - medians
    interval = percentile_interval(gaps, 1 - ALPHA)
    below, above = float((gaps <= 0).mean()), float((gaps >= 0).mean())
    p = min(1.0, 2 * min(below, above))
    material = interval[0] > 0 or interval[1] < 0
    pos = quartile_position(
        value, peers, rng_for(seed, "rank", rssd_id, metric, date.date()), resamples
    )
    return GapResult(
        rssd_id,
        metric,
        date,
        value,
        cov,
        Decision.MATERIAL if material else Decision.NOT_MATERIAL,
        peer_median=float(np.median(peers)),
        gap=float(value - np.median(peers)),
        interval=interval,
        p_value=p,
        rank=pos.rank,
        quartile=pos.quartile,
        rank_interval=pos.rank_interval,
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


def scorecard(
    results: pd.DataFrame,
    groups: pd.Series,
    rssd_id: int,
    report_date: object,
    metrics: list[str],
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    q: float = FDR_Q,
) -> pd.DataFrame:
    """One institution's scorecard: per metric the raw decision and the BH-adjusted one.

    The BH family is the metrics tested for this institution (not underpowered, and with a
    value of its own). UNDERPOWERED stays UNDERPOWERED under both decisions.
    """
    rows: list[dict[str, object]] = []
    for metric in metrics:
        r = gap_test(results, groups, rssd_id, metric, report_date, seed=seed, resamples=resamples)
        if isinstance(r, str):
            rows.append({"metric": metric, "decision_raw": "NO_VALUE", "null_reason": r})
            continue
        rows.append(
            {
                "metric": metric,
                "value": r.value,
                "peer_median": r.peer_median,
                "gap": r.gap,
                "ci_low": None if r.interval is None else r.interval[0],
                "ci_high": None if r.interval is None else r.interval[1],
                "p_value": r.p_value,
                "rank": r.rank,
                "quartile": r.quartile,
                "contributing": r.coverage.contributing,
                "eligible_not_contributing": r.coverage.eligible_not_contributing,
                "not_eligible": r.coverage.not_eligible,
                "decision_raw": r.decision.name,
            }
        )
    out = pd.DataFrame(rows)
    tested = out["decision_raw"].isin([Decision.MATERIAL.name, Decision.NOT_MATERIAL.name])
    out["p_adjusted"] = np.nan
    out["decision_bh"] = out["decision_raw"]
    if tested.any():
        rejected, adjusted = benjamini_hochberg(out.loc[tested, "p_value"].to_numpy(), q)
        out.loc[tested, "p_adjusted"] = adjusted
        out.loc[tested, "decision_bh"] = np.where(
            rejected, Decision.MATERIAL.name, Decision.NOT_MATERIAL.name
        )
    return out


def underpowered_census(
    results: pd.DataFrame, groups: pd.Series, report_date: object
) -> pd.DataFrame:
    """For every (institution, metric) on the date where the institution has a value: how
    many peers contribute, and whether the pair is underpowered. No bootstrap is run."""
    date = parse_report_date(report_date)
    r = results[results["report_date"] == date].copy()
    r = r[r["rssd_id"].isin(groups.index)]
    r["group"] = r["rssd_id"].map(groups)
    r["has_value"] = r["value"].notna()
    contributing = r.groupby(["group", "metric"])["has_value"].transform("sum")
    tested = r[r["has_value"]].copy()
    tested["contributing_peers"] = (contributing[r["has_value"]] - 1).astype(int)
    tested["underpowered"] = tested["contributing_peers"] < MIN_CONTRIBUTORS
    return tested[["rssd_id", "metric", "group", "contributing_peers", "underpowered"]]
