"""Computed results for the exhibits, written once and read by the app and the deck.

``build_bundle`` runs the existing pipeline code, unchanged, and stores what it produced:

* metric results for the target quarter (``metrics.compute``);
* M5.1 medoid clusters and the kNN space (``peers``), with UBPR's published groups beside them;
* each selected institution's scorecard against both peer definitions, built by the same
  ``narrative.validate.PipelineContext.scorecard`` that the M8 validator recomputes from;
* the peer set behind every scorecard row;
* the DuPont split against each peer definition (``analysis.dupont``);
* the Oaxaca-Blinder split for the declared issuer groups (``analysis.oaxaca``);
* twelve-quarter percentile ranks, against the target quarter's peer set, with the reason
  for every missing quarter;
* interchange coverage per peer group for each December in the span;
* the panel count and the exclusions for every quarter.

The exhibits read these tables. Nothing in ``exhibits.render``, the app or the deck computes a
metric, a gate or an interval.

The rank migration holds the peer set fixed at the target quarter, so a rank moves only
because values moved. A quarter in which the institution has no value is stored as missing,
with its reason. It is never filled, and the prior rank is never carried forward.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from issuer_benchmark.analysis.bootstrap import DEFAULT_RESAMPLES
from issuer_benchmark.analysis.dupont import TERMS, dupont_gap, dupont_table
from issuer_benchmark.analysis.oaxaca import (
    GROUP_A,
    GROUP_B,
    NoDecomposition,
    build_panel,
    issuer_groups,
    oaxaca,
)
from issuer_benchmark.analysis.oaxaca import OUTCOME as OAXACA_OUTCOME
from issuer_benchmark.analysis.quartiles import percentile_rank
from issuer_benchmark.analysis.significance import MIN_CONTRIBUTORS, cluster_peers_of
from issuer_benchmark.metrics.compute import compute_metrics
from issuer_benchmark.metrics.dictionary import METRICS
from issuer_benchmark.narrative.validate import GATE_COLUMN, PIPELINE_SEED, PipelineContext
from issuer_benchmark.peers.cluster import PeerGroups
from issuer_benchmark.peers.features import FEATURES, build_features
from issuer_benchmark.peers.knn import KnnSpace
from issuer_benchmark.peers.validate import cluster_at_ubpr_granularity, compare_with_ubpr

__all__ = [
    "BUNDLE_VERSION",
    "INTERCHANGE_METRICS",
    "PEER_DEFINITIONS",
    "Bundle",
    "build_bundle",
    "card_cluster",
]

BUNDLE_VERSION = 1
PEER_DEFINITIONS = ("cluster", "knn")
# Metrics computed from RI-E interchange, which FFIEC 051 filers report in December only.
INTERCHANGE_METRICS: frozenset[str] = frozenset(
    k for k, m in METRICS.items() if "cr_interchange_fees" in m.source_fields
)
_TABLES = (
    "results",
    "banks",
    "scorecards",
    "peer_sets",
    "dupont",
    "oaxaca",
    "ranks",
    "interchange",
    "exclusions",
    "panel_counts",
    "contingency",
)


@dataclass
class Bundle:
    meta: dict[str, object]
    results: pd.DataFrame  # target quarter: rssd_id, metric, value, null_reason
    banks: pd.DataFrame  # every clustered bank: name, cluster, medoid, UBPR group, features
    scorecards: pd.DataFrame  # rssd_id, peers, metric, ... gate
    peer_sets: pd.DataFrame  # rssd_id, peers, metric ("*" for the cluster), peer_rssd, order
    dupont: pd.DataFrame  # rssd_id, peers, term, institution, peer_mean, contribution, ...
    oaxaca: pd.DataFrame  # component, estimate, low, high, ... (empty: no decomposition)
    ranks: pd.DataFrame  # rssd_id, peers, metric, report_date, value, rank, contributing, why
    interchange: pd.DataFrame  # report_date, cluster, disclosers, eligible_non, not_applicable
    exclusions: pd.DataFrame  # the exclusions table rows for the span
    panel_counts: pd.DataFrame  # report_date, banks, excluded
    contingency: pd.DataFrame  # ubpr_group, cluster, banks
    root: Path | None = field(default=None, repr=False)

    # -- convenience readers (no computation) ----------------------------------------------
    @property
    def target(self) -> str:
        return str(self.meta["target"])

    @property
    def quarters(self) -> list[str]:
        return list(self.meta["quarters"])  # type: ignore[call-overload]

    @property
    def institutions(self) -> list[int]:
        return [int(x) for x in self.meta["institutions"]]  # type: ignore[attr-defined]

    def name(self, rssd: int) -> str:
        names: dict[str, str] = self.meta["names"]  # type: ignore[assignment]
        return names.get(str(rssd), f"RSSD {rssd}")

    def card(self, rssd: int, peers: str) -> pd.DataFrame:
        s = self.scorecards
        return s[(s["rssd_id"] == rssd) & (s["peers"] == peers)].set_index("metric")

    def peers_of(self, rssd: int, peers: str, metric: str) -> list[int]:
        p = self.peer_sets
        key = "*" if peers == "cluster" else metric
        rows = p[(p["rssd_id"] == rssd) & (p["peers"] == peers) & (p["metric"] == key)]
        return rows.sort_values("order")["peer_rssd"].astype("int64").tolist()

    # -- storage ---------------------------------------------------------------------------
    def save(self, root: Path | str) -> Path:
        out = Path(root)
        out.mkdir(parents=True, exist_ok=True)
        for t in _TABLES:
            getattr(self, t).to_parquet(out / f"{t}.parquet", index=False)
        (out / "meta.json").write_text(json.dumps(self.meta, indent=2, sort_keys=True), "utf-8")
        self.root = out
        return out

    @classmethod
    def load(cls, root: Path | str) -> Bundle:
        r = Path(root)
        meta = json.loads((r / "meta.json").read_text("utf-8"))
        if meta.get("version") != BUNDLE_VERSION:
            raise ValueError(f"{r}: bundle version {meta.get('version')}, need {BUNDLE_VERSION}")
        tables = {t: pd.read_parquet(r / f"{t}.parquet") for t in _TABLES}
        return cls(meta=meta, root=r, **tables)


# ---- building ----------------------------------------------------------------------------
def card_cluster(groups: pd.Series, ubpr: pd.Series) -> int | None:
    """The medoid cluster holding the most of UBPR's credit card specialty banks (groups
    X201-X203), or None when the panel has none."""
    common = groups.index.intersection(ubpr.index)
    card = ubpr.loc[common].str.startswith("X")
    if not card.any():
        return None
    return int(groups.loc[common][card.to_numpy()].value_counts().idxmax())  # type: ignore[call-overload]


def _results_frame(panel: pd.DataFrame) -> pd.DataFrame:
    r = compute_metrics(panel).frame
    bank_metrics = [k for k, m in METRICS.items() if m.source.name != "TCCP"]
    r = r[r["metric"].isin(bank_metrics)]
    out = r[["rssd_id", "report_date", "metric", "value", "null_reason"]].copy()
    out["rssd_id"] = out["rssd_id"].astype("int64")
    out["value"] = out["value"].astype("float64")
    out["null_reason"] = out["null_reason"].astype("object")
    return out.reset_index(drop=True)


def _scorecard_rows(ctx: PipelineContext, rssd: int, peers: str, target: str) -> pd.DataFrame:
    card = ctx.scorecard(rssd, target, peers).reset_index()
    card.insert(0, "peers", peers)
    card.insert(0, "rssd_id", rssd)
    card["gate"] = card[GATE_COLUMN].astype("object")
    keep = [
        "rssd_id",
        "peers",
        "metric",
        "value",
        "null_reason",
        "contributing",
        "eligible_not_contributing",
        "not_eligible",
        "peer_median",
        "gap",
        "gap_in_units",
        "units",
        "peer_iqr",
        "standardized_gap",
        "ci_low",
        "ci_high",
        "p_value",
        "p_adjusted",
        "rank",
        "rank_low",
        "rank_high",
        "quartile",
        "significance_raw",
        "significance_bh",
        "gate",
    ]
    for c in keep:
        if c not in card:
            card[c] = np.nan
    out = card[keep].copy()
    for c in ("null_reason", "units", "significance_raw", "significance_bh", "gate"):
        out[c] = out[c].astype("object").where(out[c].notna(), None)
    return out


def _rank_rows(
    results: Mapping[str, pd.DataFrame],
    panels: Mapping[str, pd.DataFrame],
    excluded: Mapping[tuple[int, str], str],
    rssd: int,
    peers: str,
    metric: str,
    peer_ids: list[int],
) -> list[dict[str, object]]:
    out = []
    for q, r in results.items():
        rows = r[r["metric"] == metric].set_index("rssd_id")
        peer_vals = rows["value"].reindex(peer_ids).dropna().to_numpy("float64")
        why = ""
        value = np.nan
        if (rssd, q) in excluded:
            why = f"excluded: {excluded[(rssd, q)]}"
        elif rssd not in set(panels[q]["rssd_id"]):
            why = "not in the panel (no Call Report this quarter)"
        else:
            cell: Any = rows.at[rssd, "value"]
            value = float(cell) if pd.notna(cell) else np.nan
            if np.isnan(value):
                why = f"no value: {rows.at[rssd, 'null_reason']!s}"
        if metric in INTERCHANGE_METRICS and pd.Timestamp(q).month != 12 and not why:
            why = "not plotted: interchange is a December series for FFIEC 051 filers"
            value = np.nan
        rank = np.nan
        if not np.isnan(value) and peer_vals.size:
            rank = percentile_rank(value, peer_vals)
        elif not why:
            why = "no peer has a value this quarter"
        out.append(
            {
                "rssd_id": rssd,
                "peers": peers,
                "metric": metric,
                "report_date": q,
                "value": value,
                "rank": rank,
                "contributing": int(peer_vals.size),
                "why_missing": why or None,
            }
        )
    return out


def _dupont_rows(
    table: pd.DataFrame, rssd: int, peers: str, peer_ids: list[int]
) -> list[dict[str, object]]:
    try:
        g = dupont_gap(table, rssd, pd.Index(peer_ids))
    except ValueError as exc:
        return [{"rssd_id": rssd, "peers": peers, "term": None, "note": str(exc)}]
    rows = []
    for term in TERMS:
        c: Any = g.contributions.loc[term]
        rows.append(
            {
                "rssd_id": rssd,
                "peers": peers,
                "term": term,
                "institution": float(c["institution"]),
                "peer_mean": float(c["peer_mean"]),
                "contribution": float(c["contribution"]),
                "institution_roa": g.institution_roa,
                "peer_roa": g.peer_roa,
                "gap": g.gap,
                "peers_used": g.peers_used,
                "peers_excluded": g.peers_excluded,
                "note": None,
            }
        )
    return rows


def build_bundle(
    panels: Mapping[str, pd.DataFrame],
    ubpr_groups: pd.Series,
    *,
    target: str,
    exclusions: Sequence[Mapping[str, str]] = (),
    institutions: Sequence[int] | None = None,
    also: Sequence[int] = (),
    seed: int = PIPELINE_SEED,
    resamples: int = DEFAULT_RESAMPLES,
    notes: Mapping[str, object] | None = None,
    peer_groups: PeerGroups | None = None,
) -> Bundle:
    """Run the pipeline on ``panels`` (ISO report date -> validated bank-quarter panel, after
    exclusions) and collect what the exhibits show. ``institutions`` defaults to the card
    cluster's members; ``also`` adds institutions to whichever set is used.
    ``peer_groups``, if given, must be ``cluster_at_ubpr_granularity`` on the target panel's
    features with the same seed; it saves recomputing them."""
    quarters = sorted(panels)
    if target not in panels:
        raise ValueError(f"target quarter {target} is not among the panels")
    results = {q: _results_frame(panels[q]) for q in quarters}
    panel = panels[target]
    fs = build_features(panel)
    pg = peer_groups or cluster_at_ubpr_granularity(fs, ubpr_groups, seed=seed)
    if pg.seed != seed or len(pg.assignments) != len(fs.features):
        raise ValueError("peer_groups were not computed on this panel with this seed")
    groups = pg.assignments.set_index("rssd_id")["cluster"].astype("int64")
    knn = KnnSpace(fs)
    card_id = card_cluster(groups, ubpr_groups)

    if institutions is None:
        if card_id is None:
            raise ValueError("no card cluster: pass institutions explicitly")
        institutions = sorted(int(x) for x in groups.index[groups == card_id])
    institutions = list(dict.fromkeys([*institutions, *(int(a) for a in also)]))
    missing = [r for r in institutions if r not in groups.index]
    if missing:
        raise ValueError(
            f"not in the target quarter's peer groups (no features or not in the panel): {missing}"
        )

    ctx = PipelineContext(
        results[target], groups, knn, seed=seed, resamples=resamples, names=fs.names
    )
    excluded = {(int(e["rssd_id"]), str(e["report_date"])): str(e["check"]) for e in exclusions}
    table = dupont_table(results[target], target)
    cards, peer_rows, ranks, dupont = [], [], [], []
    for rssd in institutions:
        for peers in PEER_DEFINITIONS:
            card = _scorecard_rows(ctx, rssd, peers, target)
            cards.append(card)
            cluster_ids = [int(x) for x in cluster_peers_of(groups, rssd)]
            if peers == "cluster":
                peer_rows += [
                    {"rssd_id": rssd, "peers": peers, "metric": "*", "peer_rssd": p, "order": i}
                    for i, p in enumerate(cluster_ids)
                ]
            for metric in card["metric"]:
                if peers == "knn":
                    ids = [
                        int(x) for x in knn.peers(results[target], rssd, metric, target).peer_ids
                    ]
                    peer_rows += [
                        {"rssd_id": rssd, "peers": peers, "metric": metric, "peer_rssd": p,
                         "order": i}
                        for i, p in enumerate(ids)
                    ]  # fmt: skip
                else:
                    ids = cluster_ids
                ranks += _rank_rows(results, panels, excluded, rssd, peers, metric, ids)
                if metric == "return_on_assets":
                    dupont += _dupont_rows(table, rssd, peers, ids)

    # Oaxaca-Blinder: the declared issuer groups on the target quarter (M7), or none.
    og = issuer_groups(results[target], panel, target)
    rt = results[target]
    y = rt[rt["metric"] == OAXACA_OUTCOME].set_index("rssd_id")["value"].astype("float64")
    assets = panel.set_index("rssd_id")["cr_avg_total_assets"].astype("float64")
    op = build_panel(y, fs, og.labels, assets)
    ores = oaxaca(op, seed=seed, resamples=resamples)
    oaxaca_meta: dict[str, object] = {
        "outcome": OAXACA_OUTCOME,
        "definition": og.definition,
        "issuers": og.issuers,
        "group_a": GROUP_A,
        "group_b": GROUP_B,
        "n_a": op.size(GROUP_A),
        "n_b": op.size(GROUP_B),
        "dropped": int(len(op.dropped)),
        "minimum": MIN_CONTRIBUTORS,
        "resamples": resamples,
    }
    if isinstance(ores, NoDecomposition):
        oaxaca_meta |= {"decomposed": False, "reason": ores.reason}
        otab = pd.DataFrame(columns=["component", "estimate", "low", "high", "gap_excludes_zero"])
    else:
        oaxaca_meta |= {
            "decomposed": True,
            "max_identity_error": ores.max_identity_error,
            "mean_a": ores.point.mean_a,
            "mean_b": ores.point.mean_b,
        }
        otab = ores.intervals.reset_index()

    # Interchange coverage per peer group, each December.
    ich = []
    for q in quarters:
        if pd.Timestamp(q).month != 12:
            continue
        r = results[q][results[q]["metric"] == "interchange_yield"].set_index("rssd_id")
        grp = groups.reindex(r.index)
        has = r["value"].notna()
        na = (~has) & (r["null_reason"] == "NOT_APPLICABLE")
        frame = pd.DataFrame(
            {
                "cluster": grp.fillna(-1).astype("int64"),
                "disclosers": has.astype(int),
                "eligible_non_disclosers": ((~has) & ~na).astype(int),
                "not_applicable": na.astype(int),
            }
        )
        agg = frame.groupby("cluster").sum().reset_index()
        agg.insert(0, "report_date", q)
        ich.append(agg)

    v = compare_with_ubpr(pg.assignments, ubpr_groups)
    contingency = (
        pd.Series(v.contingency.stack(), name="banks")
        .reset_index()
        .query("banks > 0")
        .reset_index(drop=True)
    )
    raw = fs.features.copy()
    banks = pg.assignments.set_index("rssd_id").join(raw, how="left")
    banks["ubpr_group"] = ubpr_groups.reindex(banks.index)
    banks["total_assets"] = (
        panel.set_index("rssd_id")["cr_total_assets"].reindex(banks.index).astype("float64")
    )
    banks = banks.reset_index()

    names: dict[str, str] = {}
    for q in quarters:  # latest name wins
        names |= {str(int(a)): str(b) for a, b in zip(panels[q]["rssd_id"],
                  panels[q]["institution_name"], strict=True)}  # fmt: skip
    panel_counts = pd.DataFrame(
        {
            "report_date": quarters,
            "banks": [len(panels[q]) for q in quarters],
            "excluded": [sum(1 for k in excluded if k[1] == q) for q in quarters],
        }
    )
    exc = pd.DataFrame(list(exclusions)) if exclusions else pd.DataFrame(
        columns=["rssd_id", "report_date", "institution_name", "check", "reason",
                 "failed_values", "reviewed", "assessment"]
    )  # fmt: skip
    exc = exc[exc["report_date"].isin(quarters)].reset_index(drop=True)

    meta: dict[str, object] = {
        "version": BUNDLE_VERSION,
        "target": target,
        "quarters": quarters,
        "seed": seed,
        "resamples": resamples,
        "institutions": [int(x) for x in institutions],
        "card_cluster": card_id,
        "k": pg.k,
        "clustered": int(len(groups)),
        "not_clustered": int(len(fs.excluded)),
        "ari": v.ari,
        "features": list(FEATURES),
        "names": names,
        "oaxaca": oaxaca_meta,
        "min_contributors": MIN_CONTRIBUTORS,
        "gate": "Benjamini-Hochberg at q = 0.05 over the gated family; floor 0.5 peer IQR; "
        f"at least {MIN_CONTRIBUTORS} contributing peers",
        "notes": dict(notes or {}),
    }
    return Bundle(
        meta=meta,
        results=results[target].drop(columns="report_date"),
        banks=banks,
        scorecards=pd.concat(cards, ignore_index=True),
        peer_sets=pd.DataFrame(
            peer_rows, columns=["rssd_id", "peers", "metric", "peer_rssd", "order"]
        ),  # fmt: skip
        dupont=pd.DataFrame(dupont),
        oaxaca=otab,
        ranks=pd.DataFrame(ranks),
        interchange=pd.concat(ich, ignore_index=True) if ich else pd.DataFrame(),
        exclusions=exc,
        panel_counts=panel_counts,
        contingency=contingency,
    )
