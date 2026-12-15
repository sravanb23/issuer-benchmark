"""M6/M6.1/M6.2 on the real quarter: underpowered census, the conjunction gate for megabanks, and
the card specialists against both peer definitions.

    python scripts/scorecards.py [--date 2025-12-31]

Offline (cached data). Primary peers are M5.1's medoid clusters (k = number of UBPR groups
present, four structural features, seed 20261215); the kNN peer set is built in the same
standardized feature space. Nothing is tuned: floors, minimum and seed are fixed in
issuer_benchmark.analysis.significance.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from issuer_benchmark.analysis.significance import (
    FLOORS,
    MIN_CONTRIBUTORS,
    compare,
    scorecard,
    scorecard_from,
    underpowered_census,
)
from issuer_benchmark.metrics import METRICS
from issuer_benchmark.metrics.compute import compute_metrics
from issuer_benchmark.peers.features import build_features
from issuer_benchmark.peers.knn import KnnSpace
from issuer_benchmark.peers.validate import cluster_at_ubpr_granularity, load_ubpr_peer_groups
from issuer_benchmark.sources import assemble_bank_quarters
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.ubpr import load_ubpr

MEGABANKS = {852218: "JPMorgan Chase Bank NA", 476810: "Citibank NA", 480228: "Bank of America NA"}
SPECIALISTS = {1216022: "Synchrony Bank", 1394676: "American Express NB", 112837: "Capital One NA"}
SEED = 20261215
CELLS = ("SIGNIFICANT_AND_LARGE", "SIGNIFICANT_BUT_SMALL", "NOT_SIGNIFICANT", "UNDERPOWERED")
# M6.2: not a cell. Metrics with higher_is_better = None, counted so the exclusion shows.
NOT_GATED = ("DESCRIPTOR",)


def cell_counts(card: pd.DataFrame) -> pd.DataFrame:
    out = {}
    for f in FLOORS:
        for kind in ("raw", "bh"):
            vc = card[f"cell_{kind}_{f:g}"].value_counts()
            out[(f"floor {f:g}", kind)] = [int(vc.get(c, 0)) for c in CELLS + NOT_GATED]
    return pd.DataFrame(
        out,
        index=[c.lower() + ("  (not gated)" if c in NOT_GATED else "") for c in CELLS + NOT_GATED],
    )


def descriptors(card: pd.DataFrame) -> str:
    d = card[card["significance_raw"] == "DESCRIPTOR"]
    return d[["metric", "value", "peer_median", "rank", "quartile"]].to_string(index=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", default="2025-12-31")
    args = ap.parse_args()
    pd.set_option("display.width", 240)
    pd.set_option("display.max_rows", 200)
    pd.set_option("display.max_columns", 40)
    cache, policy = Cache(), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(args.date, cache, policy)
    ub, uv = load_ubpr(args.date, cache, policy)
    bank = assemble_bank_quarters(cr, ub)
    results = compute_metrics(bank).frame
    fs = build_features(bank)
    pg = cluster_at_ubpr_granularity(fs, load_ubpr_peer_groups(uv.path, args.date), seed=SEED)
    groups = pg.assignments.set_index("rssd_id")["cluster"]
    names = fs.names
    metrics = [m for m in METRICS if METRICS[m].source.name != "TCCP"]

    census = underpowered_census(results, groups, args.date)
    n, u = len(census), int(census["underpowered"].sum())
    g = census[census["gated"]]
    print(
        f"UNDERPOWERED (< {MIN_CONTRIBUTORS} peers), medoid clusters: {u} of {len(g)} gated "
        f"pairs ({u / len(g):.1%}); {n - len(g)} descriptor pairs not gated"
    )

    print("\n=== MEGABANKS against their medoid cluster: four cells at each floor, raw / BH")
    for rssd, name in MEGABANKS.items():
        card = scorecard(results, groups, rssd, args.date, metrics, seed=SEED)
        c = groups.loc[rssd]
        print(f"\n{name} (cluster {c}, {int((groups == c).sum())} banks)")
        print(cell_counts(card).to_string())
        print("descriptors (reported, not gated):" + chr(10) + descriptors(card))
        cols = ["metric", "gap_in_units", "units", "standardized_gap", "p_adjusted", "cell_bh_0.5"]
        print(card[[c for c in cols if c in card]].round(4).to_string(index=False))

    space = KnnSpace(fs)
    # Reference scale: how far is the 20th nearest bank for a typical bank?
    sample = fs.features.index.to_numpy()[:: max(1, len(fs.features) // 400)]
    d20 = np.array([space.ordered_neighbours(int(r))[1][MIN_CONTRIBUTORS - 1] for r in sample])
    print(
        f"\nreference: 20th-neighbour distance over {len(sample)} banks: median "
        f"{np.median(d20):.2f}, 90th pct {np.quantile(d20, 0.9):.2f}, max {d20.max():.2f}"
    )

    print("\n=== CARD SPECIALISTS: medoid cluster vs kNN, side by side")
    for rssd, name in SPECIALISTS.items():
        c = groups.loc[rssd]
        mates = set(groups.index[groups == c]) - {rssd}
        by_cluster = scorecard(results, groups, rssd, args.date, metrics, seed=SEED)
        knn_results = []
        sets = {}
        for m in metrics:
            s = space.peers(results, rssd, m, args.date)
            sets[m] = s
            knn_results.append(
                (
                    m,
                    compare(
                        results,
                        rssd,
                        m,
                        args.date,
                        s.peer_ids,
                        seed=SEED,
                        peer_set="knn",
                        coverage=s.coverage,
                    ),
                )
            )
        by_knn = scorecard_from(knn_results)
        print(f"\n{name}: cluster {c} ({len(mates) + 1} banks)")
        print("medoid cluster:\n" + cell_counts(by_cluster).to_string())
        print("kNN (20 nearest contributors per metric):\n" + cell_counts(by_knn).to_string())
        s = sets["total_assets"]
        inside = np.array([p in mates for p in s.peer_ids])
        print("kNN peers for a fully reported metric, nearest first:")
        print(
            pd.DataFrame(
                {
                    "rank": np.arange(1, len(s.peer_ids) + 1),
                    "bank": [names.get(p, p) for p in s.peer_ids],
                    "distance": s.distances.round(3),
                    "in_card_cluster": inside,
                }
            ).to_string(index=False)
        )
        for m in ("card_interest_yield", "interchange_yield"):
            t = sets[m]
            print(
                f"  {m}: scanned {t.scanned} nearest to find {t.coverage.contributing} "
                f"contributors; distances min {t.distances.min():.2f} median "
                f"{np.median(t.distances):.2f} max {t.distances.max():.2f}"
            )
        cols = ["metric", "gap_in_units", "units", "standardized_gap", "p_adjusted", "cell_bh_0.5"]
        print(by_knn[[c for c in cols if c in by_knn]].round(4).to_string(index=False))


if __name__ == "__main__":
    main()
