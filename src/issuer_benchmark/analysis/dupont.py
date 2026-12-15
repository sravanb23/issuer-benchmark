"""DuPont waterfall: return on assets as an exact sum of components over average assets.

    ROA = revenue yield - noninterest expense - provision + residual

Every term is a dictionary metric read by key; nothing is recomputed here:

======================  ====================================  ======
term                    metric                                sign
======================  ====================================  ======
revenue yield           ``total_revenue_yield``               +
noninterest expense     ``noninterest_expense_to_avg_assets`` -
provision               ``provision_to_avg_assets``           -
(outcome) ROA           ``return_on_assets``
======================  ====================================  ======

All four share the denominator (RC-K average total assets) and are annualized flows, which
is checked at import: additivity is only meaningful over a common denominator.

RESIDUAL = ROA - (revenue yield - noninterest expense - provision). It is what the Call
Report income statement carries between those lines and net income: income taxes, realized
gains and losses on securities, discontinued operations, and net income attributable to
noncontrolling interests. It is not separately identified here, because none of those lines
is a dictionary metric; it is reported, never hidden. Because the residual is defined as the
remainder, the identity holds by construction; what the checks guard against is a component
read from the wrong metric, the wrong row, or the wrong sign.

THE GAP. The institution's ROA gap is decomposed against the **mean** of its peers'
components, not the median: means are additive (the mean of a sum is the sum of the means)
and medians are not, so only a mean gap splits exactly into component contributions. This
ROA gap therefore differs from M6's gap-to-median, and the two are never mixed. Peers missing
any term are excluded from the mean and counted. Equal weight per peer by default; asset
weights may be passed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from issuer_benchmark.metrics.dictionary import METRICS, Periodicity
from issuer_benchmark.schema.keys import parse_report_date

__all__ = [
    "COMPONENTS",
    "OUTCOME",
    "TERMS",
    "TOLERANCE",
    "DupontGap",
    "check_identity",
    "dupont_gap",
    "dupont_table",
]

OUTCOME = "return_on_assets"
# (term, metric key, sign in the ROA identity)
COMPONENTS: tuple[tuple[str, str, int], ...] = (
    ("revenue_yield", "total_revenue_yield", +1),
    ("noninterest_expense", "noninterest_expense_to_avg_assets", -1),
    ("provision", "provision_to_avg_assets", -1),
)
TERMS: tuple[str, ...] = (*(t for t, _, _ in COMPONENTS), "residual")
TOLERANCE = 1e-9
_DENOMINATOR = "cr_avg_total_assets"


def _check_dictionary() -> None:
    for key in (OUTCOME, *(m for _, m, _ in COMPONENTS)):
        m = METRICS[key]
        if not m.formula.replace(" ", "").endswith("/" + _DENOMINATOR):
            raise AssertionError(f"{key} is not over {_DENOMINATOR}: {m.formula}")
        if m.periodicity is not Periodicity.FLOW_ANNUALIZED:
            raise AssertionError(f"{key} is not an annualized flow")


_check_dictionary()


def dupont_table(results: pd.DataFrame, report_date: object) -> pd.DataFrame:
    """One row per institution on the date: ROA, each signed term, the residual, and
    ``complete``. A row missing ROA or any component has no terms (all NaN) and carries the
    first missing metric's null reason; nothing is filled."""
    date = parse_report_date(report_date)
    keys = [OUTCOME, *(m for _, m, _ in COMPONENTS)]
    r = results[(results["report_date"] == date) & results["metric"].isin(keys)]
    value = r.pivot(index="rssd_id", columns="metric", values="value").astype("float64")
    reason = r.pivot(index="rssd_id", columns="metric", values="null_reason")
    value = value.reindex(columns=keys)
    out = pd.DataFrame(index=value.index)
    out["roa"] = value[OUTCOME]
    for term, key, sign in COMPONENTS:
        out[term] = sign * value[key]
    complete = value.notna().all(axis=1)
    out["residual"] = out["roa"] - out[[t for t, _, _ in COMPONENTS]].sum(axis=1, skipna=False)
    out.loc[~complete, list(TERMS)] = np.nan
    out["complete"] = complete
    out["null_reason"] = None
    for rssd in out.index[~complete]:
        missing = [k for k in keys if pd.isna(value.at[rssd, k])]
        out.at[rssd, "null_reason"] = f"{missing[0]}: {reason.at[rssd, missing[0]]!s}"
    check_identity(out)
    return out


def check_identity(table: pd.DataFrame, tolerance: float = TOLERANCE) -> float:
    """Assert every complete row's terms sum to its ROA within ``tolerance``; return the
    largest error."""
    rows = table[table["complete"]]
    if rows.empty:
        return 0.0
    err = float((rows[list(TERMS)].sum(axis=1) - rows["roa"]).abs().max())
    if not err <= tolerance:
        raise AssertionError(f"DuPont terms miss ROA by {err:g} > {tolerance:g}")
    return err


@dataclass(frozen=True)
class DupontGap:
    rssd_id: int
    institution_roa: float
    peer_roa: float  # (weighted) mean of the peers' ROA
    gap: float  # institution_roa - peer_roa
    contributions: pd.DataFrame  # index TERMS; institution, peer_mean, contribution
    peers_used: int
    peers_excluded: int  # peers with any term missing

    def residual_error(self) -> float:
        return abs(float(self.contributions["contribution"].sum()) - self.gap)


def dupont_gap(
    table: pd.DataFrame,
    rssd_id: int,
    peer_ids: pd.Index,
    *,
    weights: pd.Series | None = None,
    tolerance: float = TOLERANCE,
) -> DupontGap:
    """Each term's contribution to the institution's ROA gap against the (weighted) mean of
    its peers. Contributions sum to the gap within ``tolerance``, which is asserted."""
    if rssd_id in peer_ids:
        raise ValueError("an institution is never its own peer")
    own = table.loc[rssd_id]
    if not bool(own["complete"]):
        raise ValueError(f"{rssd_id} has no complete DuPont row: {own['null_reason']}")
    peers = table.reindex(peer_ids)
    usable = peers["complete"].fillna(False).astype(bool)
    p = peers[usable]
    if p.empty:
        raise ValueError("no peer has a complete DuPont row")
    w = np.ones(len(p)) if weights is None else weights.reindex(p.index).to_numpy("float64")
    if np.isnan(w).any() or (w < 0).any() or w.sum() <= 0:
        raise ValueError("weights must be non-negative and present for every usable peer")
    peer_mean = pd.Series(np.average(p[list(TERMS)].to_numpy(), axis=0, weights=w), TERMS)
    contributions = pd.DataFrame(
        {"institution": own[list(TERMS)].astype("float64"), "peer_mean": peer_mean}
    )
    contributions["contribution"] = contributions["institution"] - contributions["peer_mean"]
    peer_roa = float(np.average(p["roa"].to_numpy(), weights=w))
    own_roa = float(table["roa"].to_numpy("float64")[table.index.get_loc(rssd_id)])
    result = DupontGap(
        rssd_id=rssd_id,
        institution_roa=own_roa,
        peer_roa=peer_roa,
        gap=own_roa - peer_roa,
        contributions=contributions,
        peers_used=int(usable.sum()),
        peers_excluded=int((~usable).sum()),
    )
    err = result.residual_error()
    if not err <= tolerance:
        raise AssertionError(f"DuPont contributions miss the ROA gap by {err:g}")
    return result
