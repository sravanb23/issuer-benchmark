"""The headline findings, recomputed from the pipeline on every run and written as JSON.

Nothing here is new analysis. Each number the README and docs/methodology.md state about the
peer-grouping result and the decompositions is computed by the modules that own it
(``peers.*``, ``analysis.oaxaca``) and collected in one place, so the write-up can be checked
against a file the run produced rather than against an earlier report.

* **Peer grouping.** The M5.1 medoid clusters at UBPR's granularity; the card cluster (the
  one holding the most of UBPR's credit card specialty banks, groups X201-X203) with each
  member's structural features; whether the same banks form one cluster at every k in
  ``STABILITY_K``; agreement with UBPR (ARI, NMI, homogeneity, completeness).
* **Distance scale.** In the standardized feature space the clusters and the kNN peer sets
  share: every included bank's distance to its 20th-nearest other bank, and the named
  institutions' nearest and 20th-nearest distances against the median of that.
* **Pricing (TCCP).** The two survey metrics joined through the reviewed RSSD crosswalk:
  how many TCCP institutions resolve to panel banks, their share of card loans, why the rest
  are unmatched, each metric's distribution, and the card cluster's values.
* **Decompositions.** The declared mid-size vs large card-issuer groups (M7), and the
  all-banks contrast on the same UBPR size boundaries, which M7 ran only as a dry run: the
  same ``oaxaca`` on every bank with average assets of $10 billion and over, split at $100
  billion. It is reported whatever it shows; shares of the gap exist only when the gap's own
  interval excludes zero.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from issuer_benchmark.analysis.bootstrap import DEFAULT_RESAMPLES
from issuer_benchmark.analysis.oaxaca import (
    GROUP_A,
    GROUP_B,
    LARGE_MIN_USD_THOUSANDS,
    MID_SIZE_MIN_USD_THOUSANDS,
    OUTCOME,
    NoDecomposition,
    build_panel,
    issuer_groups,
    oaxaca,
)
from issuer_benchmark.analysis.significance import MIN_CONTRIBUTORS
from issuer_benchmark.metrics.dictionary import METRICS
from issuer_benchmark.peers.cluster import PeerGroups, cluster_peers, pairwise_distances
from issuer_benchmark.peers.features import FeatureSet, standardize
from issuer_benchmark.peers.validate import agreement

__all__ = [
    "KNN_RANK",
    "STABILITY_K",
    "TargetPeers",
    "all_banks_groups",
    "card_cluster_id",
    "decomposition_findings",
    "distance_scale",
    "peer_findings",
    "pricing_findings",
]

# The k values at which every run checks the card cluster's membership, besides UBPR's
# granularity: the two named in the M10 brief. The full sweep over k = 5-30 is
# scripts/card_cluster_stability.py (about a minute per k, so not part of every run). It finds
# the same 14 banks at every k from 8 to 23; k = 7 depends on the CDR vintage.
STABILITY_K: tuple[int, ...] = (7, 9)
KNN_RANK = MIN_CONTRIBUTORS  # the kNN peer set's size: the 20th-nearest bank is its edge


@dataclass(frozen=True)
class TargetPeers:
    """The peer grouping on the target quarter, computed once and shared with the bundle."""

    features: FeatureSet
    groups: PeerGroups
    ubpr: pd.Series  # rssd_id -> UBPR peer group code


def _f(x: Any) -> float:
    return float(x)


def card_cluster_id(labels: pd.Series, ubpr: pd.Series) -> int | None:
    """The cluster holding the most UBPR credit card specialty banks (codes starting X)."""
    common = labels.index.intersection(ubpr.index)
    card = ubpr.loc[common].astype(str).str.startswith("X").to_numpy()
    if not card.any():
        return None
    top: Any = labels.loc[common][card].value_counts().idxmax()
    return int(top)


def _labels(pg: PeerGroups) -> pd.Series:
    return pg.assignments.set_index("rssd_id")["cluster"].astype("int64")


def peer_findings(
    tp: TargetPeers, panel: pd.DataFrame, *, seed: int, stability_k: Sequence[int] = STABILITY_K
) -> dict[str, Any]:
    labels = _labels(tp.groups)
    ubpr = tp.ubpr
    ids = labels.index
    classes = ubpr.reindex(ids)
    specialists = sorted(int(r) for r in ids[classes.astype(str).str.startswith("X").to_numpy()])
    cid = card_cluster_id(labels, ubpr)
    members = sorted(int(r) for r in ids[labels == cid]) if cid is not None else []
    g = agreement(labels.to_numpy(), classes.to_numpy())

    feats = tp.features.features
    assets = panel.set_index("rssd_id")["cr_total_assets"].astype("float64")
    medoids = set(tp.groups.assignments.loc[tp.groups.assignments["is_medoid"], "rssd_id"])
    rows: list[dict[str, Any]] = []
    for r in members:
        rows.append(
            {
                "rssd_id": r,
                "name": str(tp.features.names.get(r, "")),
                "ubpr_group": str(ubpr.get(r, "")),
                "ubpr_card_specialist": str(ubpr.get(r, "")).startswith("X"),
                "card_share_of_loans": _f(feats.at[r, "card_share_of_loans"]),
                "loans_to_assets": _f(feats.at[r, "loans_to_assets"]),
                "deposits_to_assets": _f(feats.at[r, "deposits_to_assets"]),
                "total_assets_usd_thousands": float(assets[r]),
                "medoid": r in medoids,
            }
        )
    rows.sort(key=lambda x: -x["card_share_of_loans"])

    stability: dict[str, Any] = {str(tp.groups.k): members}
    for k in stability_k:
        if k == tp.groups.k:
            continue
        lk = _labels(cluster_peers(tp.features, seed=seed, k_range=(k,)))
        ck = card_cluster_id(lk, ubpr)
        stability[str(k)] = sorted(int(r) for r in lk.index[lk == ck]) if ck is not None else []
    same = all(v == members for v in stability.values())

    return {
        "k": tp.groups.k,
        "k_rule": "number of UBPR peer groups among the clustered banks",
        "clustered": int(len(labels)),
        "not_clustered": int(len(tp.features.excluded)),
        "agreement_with_ubpr": {
            "ari": g.ari,
            "nmi": g.nmi,
            "homogeneity": g.homogeneity,
            "completeness": g.completeness,
        },
        "ubpr_card_specialists": specialists,
        "card_cluster": {
            "id": cid,
            "size": len(members),
            "ubpr_specialists_inside": sum(1 for r in specialists if r in members),
            "added_by_clustering": [x for x in rows if not x["ubpr_card_specialist"]],
            "members": rows,
        },
        "card_cluster_membership_by_k": stability,
        "card_cluster_identical_across_k": same,
    }


def distance_scale(
    tp: TargetPeers, institutions: Sequence[int], *, rank: int = KNN_RANK
) -> dict[str, Any]:
    """Distances in the standardized feature space: every bank's ``rank``-th nearest other
    bank (the edge of a kNN peer set), and each named institution's nearest and
    ``rank``-th nearest against the median of that."""
    z, _ = standardize(tp.features.features)
    d = pairwise_distances(z)
    np.fill_diagonal(d, np.inf)
    ordered = np.sort(d, axis=1)
    edge = ordered[:, rank - 1]
    median = float(np.median(edge))
    pos = {int(r): i for i, r in enumerate(tp.features.features.index)}
    out: dict[str, Any] = {
        "rank": rank,
        "banks": int(len(edge)),
        "median_rank_distance": median,
        "p90_rank_distance": float(np.quantile(edge, 0.9)),
        "max_rank_distance": float(edge.max()),
        "institutions": {},
    }
    for r in institutions:
        i = pos[int(r)]
        nearest, nth = float(ordered[i, 0]), float(ordered[i, rank - 1])
        out["institutions"][str(int(r))] = {
            "name": str(tp.features.names.get(int(r), "")),
            "nearest": nearest,
            "rank_distance": nth,
            "nearest_over_median_rank_distance": nearest / median,
            "rank_distance_over_median": nth / median,
        }
    return out


def all_banks_groups(panel: pd.DataFrame) -> pd.Series:
    """Every bank on UBPR's size boundaries (RC-K average assets): $10-100 billion as group
    A, $100 billion and over as group B. No card-issuer filter."""
    avg = panel.set_index("rssd_id")["cr_avg_total_assets"].astype("float64")
    labels = pd.Series(
        np.select(
            [avg >= LARGE_MIN_USD_THOUSANDS, avg >= MID_SIZE_MIN_USD_THOUSANDS],
            [GROUP_B, GROUP_A],
            default="",
        ),
        index=avg.index,
        name="group",
    )
    return labels[labels != ""]


def _oaxaca_summary(
    y: pd.Series,
    fs: FeatureSet,
    labels: pd.Series,
    assets: pd.Series,
    *,
    seed: int,
    resamples: int,
) -> dict[str, Any]:
    op = build_panel(y, fs, labels, assets)
    res = oaxaca(op, seed=seed, resamples=resamples)
    out: dict[str, Any] = {
        "n_a": op.size(GROUP_A),
        "n_b": op.size(GROUP_B),
        "dropped": op.dropped.to_dict(orient="records"),
        "minimum": MIN_CONTRIBUTORS,
    }
    if isinstance(res, NoDecomposition):
        return out | {"decomposed": False, "reason": res.reason}
    iv = res.intervals
    gap = iv.loc["gap"]
    return out | {
        "decomposed": True,
        "mean_a": res.point.mean_a,
        "mean_b": res.point.mean_b,
        "gap": _f(gap["estimate"]),
        "gap_low": _f(gap["low"]),
        "gap_high": _f(gap["high"]),
        "gap_width": _f(gap["width"]),
        "gap_excludes_zero": bool(gap["gap_excludes_zero"]),
        "components": {
            str(c): {"estimate": _f(r["estimate"]), "low": _f(r["low"]), "high": _f(r["high"])}
            for c, r in iv.iterrows()
        },
        "max_identity_error": res.max_identity_error,
        "resamples": res.resamples,
    }


def decomposition_findings(
    results: pd.DataFrame,
    panel: pd.DataFrame,
    fs: FeatureSet,
    target: str,
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
) -> dict[str, Any]:
    r = results[results["metric"] == OUTCOME]
    y = r.set_index("rssd_id")["value"].astype("float64")
    assets = panel.set_index("rssd_id")["cr_avg_total_assets"].astype("float64")
    og = issuer_groups(results, panel, target)
    issuers = _oaxaca_summary(y, fs, og.labels, assets, seed=seed, resamples=resamples)
    everyone = _oaxaca_summary(
        y, fs, all_banks_groups(panel), assets, seed=seed, resamples=resamples
    )
    return {
        "outcome": OUTCOME,
        "groups": {"a": GROUP_A, "b": GROUP_B, "gap": "A - B, percentage points"},
        "issuers": {"definition": og.definition, "card_issuers": og.issuers, **issuers},
        "all_banks": {
            "definition": "every bank with RC-K average assets of $10 billion and over; A: "
            "under $100 billion, B: $100 billion and over (no card-issuer filter)",
            **everyone,
        },
    }


def vintages(entries: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    """One row per source file the run read: source, report date, retrieval time, origin and
    SHA-256, de-duplicated (a UBPR year file serves four quarters)."""
    seen: dict[tuple[object, object, object], dict[str, object]] = {}
    for e in entries:
        key = (e.get("source"), e.get("report_date"), e.get("sha256"))
        if key not in seen:
            seen[key] = {
                k: e.get(k)
                for k in ("source", "report_date", "filename", "retrieved_at", "origin",
                          "sha256", "size", "stale_when_used")
            }  # fmt: skip
    return sorted(seen.values(), key=lambda x: (str(x["source"]), str(x["report_date"])))


PRICING_METRICS: tuple[str, ...] = ("median_purchase_apr", "annual_fee_prevalence")


def _distribution(v: pd.Series) -> dict[str, float | int]:
    v = v.astype("float64")
    if v.empty:
        return {"n": 0}
    q = v.quantile([0.0, 0.25, 0.5, 0.75, 1.0]).to_numpy()
    return {
        "n": int(v.size),
        "min": float(q[0]),
        "q1": float(q[1]),
        "median": float(q[2]),
        "q3": float(q[3]),
        "max": float(q[4]),
        "mean": float(v.mean()),
    }


def pricing_findings(
    tccp_products: pd.DataFrame,
    crosswalk: pd.DataFrame,
    panel: pd.DataFrame,
    *,
    card_cluster: Sequence[int] = (),
) -> dict[str, Any]:
    """Coverage and distributions of the two TCCP pricing metrics on the panel's quarter,
    joined through the reviewed crosswalk (confirmed rows only). Unmatched TCCP respondents
    are counted by why they are unmatched, never dropped silently."""
    from issuer_benchmark.metrics.compute import compute_metrics
    from issuer_benchmark.sources.tccp import MAPPED_BASES, confirmed_mapping

    mapping = confirmed_mapping(crosswalk)
    names = set(tccp_products["tccp_institution_name"].astype(str))
    cw = crosswalk[crosswalk["tccp_institution_name"].isin(names)]
    missing = names - set(cw["tccp_institution_name"])
    if missing:
        raise KeyError(f"TCCP institutions absent from the crosswalk: {sorted(missing)[:10]}")
    mapped_ids = {mapping[n] for n in names if n in mapping}
    in_panel = set(panel["rssd_id"].astype("int64"))
    cards = panel.set_index("rssd_id")["cr_card_loans"].astype("float64")
    total_cards = float(cards.sum())

    def card_share(ids: Any) -> float:
        return float(cards.reindex(sorted({int(i) for i in ids})).fillna(0).sum()) / total_cards

    results = compute_metrics(
        panel, tccp_products, {k: METRICS[k] for k in PRICING_METRICS}, tccp_rssd=mapping
    ).frame
    names_by_id = panel.set_index("rssd_id")["institution_name"]
    metrics: dict[str, Any] = {}
    for key in PRICING_METRICS:
        r = results[results["metric"] == key].set_index("rssd_id")
        has = r["value"].notna()
        valued = r.index[has]
        reasons = r.loc[~has, "null_reason"].astype(str).value_counts().to_dict()
        metrics[key] = {
            "banks_with_value": int(has.sum()),
            "card_loan_share_with_value": card_share(valued),
            "null_reasons": {k: int(v) for k, v in reasons.items()},
            "distribution": _distribution(r.loc[has, "value"]),
            "card_cluster": {
                str(int(i)): {
                    "name": str(names_by_id.get(i, "")),
                    "value": None if pd.isna(r.at[i, "value"]) else _f(r.at[i, "value"]),
                    "null_reason": None
                    if pd.notna(r.at[i, "value"])
                    else str(r.at[i, "null_reason"]),
                }
                for i in card_cluster
            },
        }
    basis = cw["match_basis"]
    return {
        "join": "TCCP institution -> RSSD ID through data/reference/tccp_crosswalk.csv, "
        "confirmed rows only; names are never matched",
        "tccp_institutions": len(cw),
        "resolved_to_panel_banks": len(mapped_ids & in_panel),
        "mapped_not_in_panel": sorted(mapped_ids - in_panel),
        "card_loan_share_resolved": card_share(mapped_ids & in_panel),
        "unmatched": {
            "credit_unions": int((basis == "unmatched_credit_union").sum()),
            "no_call_report_filer": int((basis == "unmatched_no_call_report_filer").sum()),
            "proposed_not_confirmed": int(
                (basis.isin(MAPPED_BASES) & (cw["status"] == "proposed")).sum()
            ),
            "rejected": int((basis.isin(MAPPED_BASES) & (cw["status"] == "rejected")).sum()),
        },
        "metrics": metrics,
    }
