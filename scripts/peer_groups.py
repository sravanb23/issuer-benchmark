"""Peer groups for one real quarter, validated against UBPR's published peer groups.

This reproduces M5 as reported (k chosen by highest mean silhouette, single ARI). M5.1
superseded that evaluation: use scripts/peer_diagnostics.py and
issuer_benchmark.peers.validate.cluster_at_ubpr_granularity (docs/methodology.md, s. 9).

    python scripts/peer_groups.py [--date 2025-12-31] [--seed 20261215]

Offline: reads the cached Call Report and UBPR (data/raw). Prints the silhouette at every
k in the fixed range, the selected k, cluster sizes and medoids by name, the adjusted Rand
index against UBPR peer groups with a split/merge view, and the agreement of five other
seeds with the chosen solution. Nothing here is tuned: k and the features are fixed by
issuer_benchmark.peers.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from issuer_benchmark.peers.cluster import cluster_peers
from issuer_benchmark.peers.features import build_features
from issuer_benchmark.peers.validate import (
    adjusted_rand_index,
    compare_with_ubpr,
    load_ubpr_peer_groups,
)
from issuer_benchmark.sources import assemble_bank_quarters
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.ubpr import load_ubpr

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", default="2025-12-31")
    ap.add_argument("--seed", type=int, default=20261215)
    args = ap.parse_args()
    cache, policy = Cache(), RefreshPolicy.offline(accept_stale=True)
    cr, cv = load_call_report(args.date, cache, policy)
    ub, uv = load_ubpr(args.date, cache, policy)
    bank = assemble_bank_quarters(cr, ub)
    print(f"{args.date}: {len(bank)} banks; Call Report {cv.sha256[:12]}, UBPR {uv.sha256[:12]}")

    fs = build_features(bank)
    print(f"\nincluded {len(fs.features)}, excluded {len(fs.excluded)}")
    print(fs.excluded["missing_features"].value_counts().to_string())

    pg = cluster_peers(fs, seed=args.seed)
    print("\nmean silhouette by k:")
    print(pg.criterion.round(4).to_string())
    print(f"\nselected k = {pg.k} (highest mean silhouette)")
    feats = list(fs.features.columns)
    med = pg.medoids.copy()
    med["total_assets_musd"] = (np.exp(med["log_total_assets"]) / 1e3).round(0)
    print("\nclusters (medoid = the real bank at the centre):")
    cols = ["cluster", "size", "rssd_id", "institution_name", "total_assets_musd", *feats[1:]]
    print(med[cols].round(4).to_string(index=False))
    a = pg.assignments.merge(fs.features.reset_index(), on="rssd_id")
    print("\nper-cluster feature medians:")
    print(a.groupby("cluster")[feats].median().round(4).to_string())

    ubpr = load_ubpr_peer_groups(uv.path, args.date)
    v = compare_with_ubpr(pg.assignments, ubpr)
    print(
        f"\nARI vs UBPR peer groups: {v.ari:.4f} over {v.compared} banks "
        f"({v.clusters_missing_ubpr} clustered banks without a UBPR group)"
    )
    print("\ncontingency (rows UBPR group, columns cluster):")
    print(v.contingency.to_string())
    print("\nUBPR groups split across clusters:")
    print(v.splits.sort_values("share_in_main_cluster").to_string())
    print("\nclusters merging UBPR groups:")
    print(v.merges.to_string())
    # card specialists: where do UBPR's credit card groups and the floor-eligible banks land?
    x = pg.assignments.set_index("rssd_id").join(ubpr)
    print("\nUBPR credit card groups (X) by cluster:")
    card = x[x["ubpr_peer_group"].str.startswith("X")]
    print(card[["institution_name", "ubpr_peer_group", "cluster"]].to_string())

    print("\nseed stability (ARI of each seed's labels vs the chosen solution, same k):")
    from issuer_benchmark.peers.cluster import kmedoids, pairwise_distances
    from issuer_benchmark.peers.features import standardize

    z, _ = standardize(fs.features)
    d = pairwise_distances(z)
    base = pg.assignments["cluster"].to_numpy()
    ids = fs.features.index.to_numpy()
    for s in (1, 2, 3, 4, 5):
        r = kmedoids(d, pg.k, s, ids=ids)
        same = bool((base == r.labels).all())
        print(
            f"  seed {s}: ARI {adjusted_rand_index(base, r.labels):.4f}, identical labels: "
            f"{same}, cost {r.cost:.2f} (chosen {pg.cost:.2f})"
        )


if __name__ == "__main__":
    main()
