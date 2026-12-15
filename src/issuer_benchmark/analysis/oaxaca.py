"""Oaxaca-Blinder decomposition of the efficiency-ratio gap between two groups of banks,
with an institution-axis bootstrap on every component.

Every choice below is fixed on stated grounds before any real decomposition was run; the
alternatives are computed as robustness, never chosen by which looks cleaner. The reasons
are in docs/methodology.md section 13.

OUTCOME. ``efficiency_ratio`` (UBPR, percent), in levels: no transform. The finding is
stated in percentage points of the efficiency ratio, and only a levels decomposition sums to
that gap; a log decomposition splits the gap in log means (a ratio of geometric means), a
different quantity, and is undefined for a bank with non-positive revenue. Skew is handled
by the bootstrap, which assumes no normality.

GROUPS (``issuer_groups``). A *card issuer* is a bank with a material card business by the
project's existing definition (the M4.1 interchange floor: card loans >= $100 million AND
>= 5% of total loans, ``INTERCHANGE_FLOOR``). Size uses the UBPR's own asset cut-offs on
RC-K average total assets: **mid-size = $10 billion to under $100 billion** (UBPR group 2),
**the comparison group = $100 billion and over** (UBPR group 1). Group A is mid-size, B is
large; the gap is A - B.

CHARACTERISTICS. Structural composition only, the four M5 clustering features
(``peers.features.FEATURES``): log total assets (scale), deposits / assets (funding),
card share of loans and loans / assets (portfolio). No outcome appears on the right-hand
side. Because the groups are cut on assets, part of the scale endowment is built in by the
group boundary; it is reported in the detailed endowment so it can be seen.

FORMULATION. Twofold, with the **pooled reference** of Neumark (1988) estimated, following
Jann (2008), with a group indicator in the pooled regression so the indicator, not the
slopes, absorbs the group difference in levels. Neither group's coefficients is privileged:
the question has no natural "non-discriminated" group. The group-A and group-B references,
and the threefold split (endowment, coefficients, interaction, B as reference), are always
computed alongside. The detailed split is reported for the endowment only; the detailed
coefficient effect depends on each characteristic's origin (the intercept identification
problem) and is not reported.

WEIGHTING. **Equal weight per institution**: the question is how a typical mid-size issuer
compares, the same unit as M6's peer comparisons and bootstrap. Asset-weighted least squares
(weights = RC-K average assets) answers how the dollar-weighted groups compare and can give
the opposite sign; it is always reported as the robustness check.

NULLS. An institution missing the outcome or any characteristic leaves the regression; it is
counted per group with its reason. Nothing is imputed.

UNCERTAINTY. The whole decomposition is recomputed on resamples of institutions, drawn with
replacement within each group (the M6 axis), and every component gets a percentile interval
in percentage points. Shares of the gap, with intervals, are given only when the gap's own
interval excludes 0; otherwise a share divides by values near 0 and is not reported.
A group with fewer than ``MIN_CONTRIBUTORS`` (20) complete
institutions yields **no decomposition**, not a point estimate.

IDENTITY. With an intercept, least squares puts each group's (weighted) mean outcome exactly
on its fitted line, so the twofold and threefold components each sum to the raw gap of
(weighted) means; this is asserted within ``TOLERANCE`` on the point estimate and on every
bootstrap replicate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd

from issuer_benchmark.analysis.bootstrap import DEFAULT_RESAMPLES, percentile_interval, rng_for
from issuer_benchmark.analysis.significance import MIN_CONTRIBUTORS
from issuer_benchmark.metrics.dictionary import INTERCHANGE_FLOOR
from issuer_benchmark.peers.features import FEATURES, FeatureSet
from issuer_benchmark.schema.keys import parse_report_date

__all__ = [
    "CHARACTERISTICS",
    "LARGE_MIN_USD_THOUSANDS",
    "MID_SIZE_MIN_USD_THOUSANDS",
    "OUTCOME",
    "PRIMARY_REFERENCE",
    "PRIMARY_WEIGHTING",
    "TOLERANCE",
    "Decomposition",
    "GroupAssignment",
    "NoDecomposition",
    "OaxacaResult",
    "Panel",
    "build_panel",
    "decompose",
    "issuer_groups",
    "oaxaca",
    "robustness",
]

Reference = Literal["pooled", "A", "B"]
Weighting = Literal["equal", "assets"]
REFERENCES: tuple[Reference, ...] = ("pooled", "A", "B")
WEIGHTINGS: tuple[Weighting, ...] = ("equal", "assets")

OUTCOME = "efficiency_ratio"
CHARACTERISTICS: tuple[str, ...] = tuple(FEATURES)
# UBPR peer group boundaries on RC-K average total assets, in USD thousands.
MID_SIZE_MIN_USD_THOUSANDS = 10_000_000  # $10 billion (UBPR group 2 lower bound)
LARGE_MIN_USD_THOUSANDS = 100_000_000  # $100 billion (UBPR group 1)
GROUP_A, GROUP_B = "mid_size_issuer", "large_issuer"
PRIMARY_REFERENCE: Reference = "pooled"
PRIMARY_WEIGHTING: Weighting = "equal"
# Components are sums of products of means and coefficients of order 1-100 (percent); the
# identity is exact in real arithmetic, so the tolerance only absorbs floating-point error.
TOLERANCE = 1e-8


# Groups -----------------------------------------------------------------------------------
@dataclass(frozen=True)
class GroupAssignment:
    labels: pd.Series  # rssd_id -> GROUP_A | GROUP_B, only for institutions in a group
    issuers: int  # banks meeting the card-issuer definition
    definition: str

    def counts(self) -> pd.Series:
        return self.labels.value_counts().reindex([GROUP_A, GROUP_B], fill_value=0)


def issuer_groups(
    results: pd.DataFrame, bank_quarters: pd.DataFrame, report_date: object
) -> GroupAssignment:
    """Mid-size vs large card issuers on the date (see the module docstring)."""
    date = parse_report_date(report_date)
    r = results[results["report_date"] == date]
    wide = r.pivot(index="rssd_id", columns="metric", values="value").astype("float64")
    card = wide["card_loans"]
    share = wide["card_share_of_loans"]
    issuer = (card >= INTERCHANGE_FLOOR.card_loans_usd_thousands) & (
        share >= float(INTERCHANGE_FLOOR.card_share_of_loans)
    )
    bq = bank_quarters[pd.to_datetime(bank_quarters["report_date"]) == date]
    avg = bq.set_index("rssd_id")["cr_avg_total_assets"].astype("float64")
    avg = avg.reindex(issuer.index[issuer])
    labels = pd.Series(
        np.select(
            [avg >= LARGE_MIN_USD_THOUSANDS, avg >= MID_SIZE_MIN_USD_THOUSANDS],
            [GROUP_B, GROUP_A],
            default="",
        ),
        index=avg.index,
    )
    labels = labels[labels != ""]
    definition = (
        f"card issuer: card loans >= ${INTERCHANGE_FLOOR.card_loans_usd_thousands:,}K and >= "
        f"{float(INTERCHANGE_FLOOR.card_share_of_loans):.0%} of total loans; "
        f"{GROUP_A}: RC-K average assets ${MID_SIZE_MIN_USD_THOUSANDS:,}K to under "
        f"${LARGE_MIN_USD_THOUSANDS:,}K; {GROUP_B}: ${LARGE_MIN_USD_THOUSANDS:,}K and over"
    )
    return GroupAssignment(labels.rename("group"), int(issuer.sum()), definition)


# Panel ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Panel:
    y: pd.Series  # outcome, index rssd_id
    x: pd.DataFrame  # CHARACTERISTICS, index rssd_id
    group: pd.Series  # GROUP_A / GROUP_B
    assets: pd.Series  # RC-K average assets, for the asset-weighted robustness
    dropped: pd.DataFrame  # rssd_id, group, reason: left the regression, counted

    def size(self, g: str) -> int:
        return int((self.group == g).sum())

    def dropped_counts(self) -> pd.Series:
        return self.dropped.groupby("group").size().reindex([GROUP_A, GROUP_B], fill_value=0)


def build_panel(y: pd.Series, features: FeatureSet, groups: pd.Series, assets: pd.Series) -> Panel:
    """Complete cases only. An institution missing the outcome, any characteristic or its
    average assets leaves the regression and is listed in ``dropped`` with its reason."""
    rows, kept = [], []
    excluded = set(features.excluded["rssd_id"]) if len(features.excluded) else set()
    for rssd, g in groups.items():
        if rssd in excluded or rssd not in features.features.index:
            reason = "missing characteristic"
        elif pd.isna(y.get(rssd, np.nan)):
            reason = f"missing {OUTCOME}"
        elif not float(assets.get(rssd, np.nan)) > 0:  # NaN or non-positive
            reason = "missing average assets"
        else:
            kept.append(rssd)
            continue
        rows.append({"rssd_id": rssd, "group": g, "reason": reason})
    idx = pd.Index(kept, name="rssd_id")
    return Panel(
        y=y.reindex(idx).astype("float64"),
        x=features.features.loc[idx, list(CHARACTERISTICS)].astype("float64"),
        group=groups.reindex(idx),
        assets=assets.reindex(idx).astype("float64"),
        dropped=pd.DataFrame(rows, columns=["rssd_id", "group", "reason"]),
    )


# Decomposition ----------------------------------------------------------------------------
def _fit(y: np.ndarray, x1: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Weighted least squares; ``x1`` already carries the intercept column. lstsq returns a
    least-squares solution even when a resample is rank deficient, and the normal equations
    still hold, so the mean identity is preserved."""
    sw = np.sqrt(w)
    beta, *_ = np.linalg.lstsq(x1 * sw[:, None], y * sw, rcond=None)
    return np.asarray(beta)


@dataclass(frozen=True)
class Decomposition:
    """One decomposition of mean(y_A) - mean(y_B) (weighted means under asset weighting)."""

    mean_a: float
    mean_b: float
    gap: float
    endowment: float  # twofold, explained by characteristics: (xbar_A - xbar_B) . beta_ref
    unexplained: float  # twofold, coefficients: xbar_A.(b_A - b_ref) - xbar_B.(b_B - b_ref)
    endowment_3: float  # threefold, B reference: (xbar_A - xbar_B) . b_B
    coefficients_3: float  # xbar_B . (b_A - b_B)
    interaction_3: float  # (xbar_A - xbar_B) . (b_A - b_B)
    detailed_endowment: pd.Series  # per characteristic, sums to endowment
    reference: Reference
    weighting: Weighting

    def identity_error(self) -> float:
        return max(
            abs(self.endowment + self.unexplained - self.gap),
            abs(self.endowment_3 + self.coefficients_3 + self.interaction_3 - self.gap),
            abs(float(self.detailed_endowment.sum()) - self.endowment),
        )

    def components(self) -> dict[str, float]:
        return {
            "gap": self.gap,
            "endowment": self.endowment,
            "unexplained": self.unexplained,
            "endowment_3": self.endowment_3,
            "coefficients_3": self.coefficients_3,
            "interaction_3": self.interaction_3,
            **{f"endowment[{k}]": float(v) for k, v in self.detailed_endowment.items()},
        }


def decompose(
    y_a: np.ndarray,
    x_a: np.ndarray,
    y_b: np.ndarray,
    x_b: np.ndarray,
    *,
    w_a: np.ndarray | None = None,
    w_b: np.ndarray | None = None,
    reference: Reference = PRIMARY_REFERENCE,
    weighting: Weighting = PRIMARY_WEIGHTING,
    names: tuple[str, ...] = CHARACTERISTICS,
    tolerance: float = TOLERANCE,
) -> Decomposition:
    """Twofold (with the chosen reference) and threefold decompositions of the gap A - B."""
    w_a = np.ones(len(y_a)) if w_a is None else np.asarray(w_a, "float64")
    w_b = np.ones(len(y_b)) if w_b is None else np.asarray(w_b, "float64")
    xa1 = np.column_stack([np.ones(len(y_a)), x_a])
    xb1 = np.column_stack([np.ones(len(y_b)), x_b])
    b_a, b_b = _fit(y_a, xa1, w_a), _fit(y_b, xb1, w_b)
    mx_a, mx_b = np.average(xa1, axis=0, weights=w_a), np.average(xb1, axis=0, weights=w_b)
    m_a, m_b = float(np.average(y_a, weights=w_a)), float(np.average(y_b, weights=w_b))
    if reference == "A":
        b_ref = b_a
    elif reference == "B":
        b_ref = b_b
    elif reference == "pooled":
        # Pooled over both groups with a group indicator (Jann 2008); the indicator's
        # coefficient is dropped from the reference vector.
        pooled = np.vstack([xa1, xb1])
        indicator = np.r_[np.ones(len(y_a)), np.zeros(len(y_b))]
        coef = _fit(np.r_[y_a, y_b], np.column_stack([pooled, indicator]), np.r_[w_a, w_b])
        b_ref = coef[:-1]
    else:
        raise ValueError(f"unknown reference {reference!r}")
    dx = mx_a - mx_b  # intercept entry is 0
    detailed = pd.Series(dx[1:] * b_ref[1:], index=list(names))
    d = Decomposition(
        mean_a=m_a,
        mean_b=m_b,
        gap=m_a - m_b,
        endowment=float(dx @ b_ref),
        unexplained=float(mx_a @ (b_a - b_ref) - mx_b @ (b_b - b_ref)),
        endowment_3=float(dx @ b_b),
        coefficients_3=float(mx_b @ (b_a - b_b)),
        interaction_3=float(dx @ (b_a - b_b)),
        detailed_endowment=detailed,
        reference=reference,
        weighting=weighting,
    )
    err = d.identity_error()
    if not err <= tolerance:
        raise AssertionError(f"Oaxaca components miss the gap by {err:g} > {tolerance:g}")
    return d


@dataclass(frozen=True)
class NoDecomposition:
    """A group too small to bootstrap: no point estimate is produced."""

    n_a: int
    n_b: int
    minimum: int = MIN_CONTRIBUTORS
    reason: str = field(default="")


@dataclass(frozen=True)
class OaxacaResult:
    point: Decomposition
    intervals: pd.DataFrame  # index component; estimate, low, high, width, and as share of gap
    n_a: int
    n_b: int
    resamples: int
    max_identity_error: float  # over the point estimate and every replicate


def _arrays(panel: Panel, g: str, weighting: Weighting) -> tuple[np.ndarray, ...]:
    m = (panel.group == g).to_numpy()
    w = np.ones(int(m.sum())) if weighting == "equal" else panel.assets.to_numpy()[m]
    return panel.y.to_numpy()[m], panel.x.to_numpy()[m], w


def oaxaca(
    panel: Panel,
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    reference: Reference = PRIMARY_REFERENCE,
    weighting: Weighting = PRIMARY_WEIGHTING,
    level: float = 0.95,
) -> OaxacaResult | NoDecomposition:
    """The decomposition with bootstrap intervals, or ``NoDecomposition`` when either group
    has fewer than MIN_CONTRIBUTORS complete institutions."""
    n_a, n_b = panel.size(GROUP_A), panel.size(GROUP_B)
    if min(n_a, n_b) < MIN_CONTRIBUTORS:
        return NoDecomposition(
            n_a,
            n_b,
            reason=f"each group needs >= {MIN_CONTRIBUTORS} complete institutions",
        )
    y_a, x_a, w_a = _arrays(panel, GROUP_A, weighting)
    y_b, x_b, w_b = _arrays(panel, GROUP_B, weighting)
    names = tuple(panel.x.columns)
    kw = {"reference": reference, "weighting": weighting, "names": names}
    point = decompose(y_a, x_a, y_b, x_b, w_a=w_a, w_b=w_b, **kw)  # type: ignore[arg-type]
    rng = rng_for(seed, "oaxaca", reference, weighting)
    draws: list[dict[str, float]] = []
    worst = point.identity_error()
    for _ in range(resamples):
        ia, ib = rng.integers(0, n_a, n_a), rng.integers(0, n_b, n_b)
        d = decompose(
            y_a[ia],
            x_a[ia],
            y_b[ib],
            x_b[ib],
            w_a=w_a[ia],
            w_b=w_b[ib],
            **kw,  # type: ignore[arg-type]
        )
        worst = max(worst, d.identity_error())
        draws.append(d.components())
    boot = pd.DataFrame(draws)
    est = point.components()
    # Shares of the gap are defined only when the gap itself is distinguishable from 0: if
    # its interval includes 0, replicates divide by values near 0 and a "share" interval is
    # meaningless (and would look like a finding). Then shares are NaN and the flag says why.
    g_lo, g_hi = percentile_interval(boot["gap"].to_numpy(), level)
    gap_excludes_zero = g_lo > 0 or g_hi < 0
    rows = []
    for name, value in est.items():
        lo, hi = percentile_interval(boot[name].to_numpy(), level)
        s_lo, s_hi, s = np.nan, np.nan, np.nan
        if gap_excludes_zero:
            s = value / est["gap"]
            s_lo, s_hi = percentile_interval((boot[name] / boot["gap"]).to_numpy(), level)
        rows.append(
            {
                "component": name,
                "estimate": value,
                "low": lo,
                "high": hi,
                "width": hi - lo,
                "share_of_gap": s,
                "share_low": s_lo,
                "share_high": s_hi,
                "gap_excludes_zero": gap_excludes_zero,
            }
        )
    return OaxacaResult(
        point=point,
        intervals=pd.DataFrame(rows).set_index("component"),
        n_a=n_a,
        n_b=n_b,
        resamples=resamples,
        max_identity_error=worst,
    )


def robustness(
    panel: Panel, *, seed: int, resamples: int = DEFAULT_RESAMPLES
) -> dict[tuple[Weighting, Reference], OaxacaResult | NoDecomposition]:
    """Every weighting x reference combination; the primary is ("equal", "pooled")."""
    return {
        (w, r): oaxaca(panel, seed=seed, resamples=resamples, reference=r, weighting=w)
        for w in WEIGHTINGS
        for r in REFERENCES
    }
