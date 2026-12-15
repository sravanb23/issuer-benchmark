"""M6 on the real quarter: the underpowered census, and scorecards for large card issuers.

    python scripts/scorecards.py [--date 2025-12-31]

Offline (cached data). Peer groups are M5.1's (k = number of UBPR groups present, four
structural features, seed 20261215). Prints:
  * how many (institution, metric) pairs with a value are underpowered (< MIN_CONTRIBUTORS
    contributing peers), overall and by metric;
  * for each named issuer: the scorecard with raw and Benjamini-Hochberg decisions.
"""

from __future__ import annotations

import argparse

import pandas as pd

from issuer_benchmark.analysis.significance import (
    MIN_CONTRIBUTORS,
    scorecard,
    underpowered_census,
)
from issuer_benchmark.metrics import METRICS
from issuer_benchmark.metrics.compute import compute_metrics
from issuer_benchmark.peers.features import build_features
from issuer_benchmark.peers.validate import cluster_at_ubpr_granularity, load_ubpr_peer_groups
from issuer_benchmark.sources import assemble_bank_quarters
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.ubpr import load_ubpr

ISSUERS = {
    1216022: "Synchrony Bank",
    1394676: "American Express NB",
    112837: "Capital One NA",
    852218: "JPMorgan Chase Bank NA",
    476810: "Citibank NA",
    480228: "Bank of America NA",
}
SEED = 20261215


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", default="2025-12-31")
    args = ap.parse_args()
    pd.set_option("display.width", 230)
    pd.set_option("display.max_rows", 200)
    cache, policy = Cache(), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(args.date, cache, policy)
    ub, uv = load_ubpr(args.date, cache, policy)
    bank = assemble_bank_quarters(cr, ub)
    results = compute_metrics(bank).frame  # bank-quarter metrics; TCCP metrics have no peers
    pg = cluster_at_ubpr_granularity(
        build_features(bank), load_ubpr_peer_groups(uv.path, args.date), seed=SEED
    )
    groups = pg.assignments.set_index("rssd_id")["cluster"]
    print(f"peer groups: k = {pg.k}; sizes {sorted(pg.medoids['size'].tolist())}")

    census = underpowered_census(results, groups, args.date)
    n, u = len(census), int(census["underpowered"].sum())
    print(
        f"\nUNDERPOWERED (< {MIN_CONTRIBUTORS} contributing peers): {u} of {n} "
        f"institution-metric pairs with a value ({u / n:.1%})"
    )
    by_metric = census.groupby("metric").agg(
        pairs=("underpowered", "size"), underpowered=("underpowered", "sum")
    )
    by_metric["share"] = (by_metric["underpowered"] / by_metric["pairs"]).round(3)
    print(by_metric.reindex([m for m in METRICS if m in by_metric.index]).to_string())
    banks = census.groupby("rssd_id")["underpowered"].mean()
    print(
        f"institutions with every tested metric underpowered: {int((banks == 1).sum())}; "
        f"with none: {int((banks == 0).sum())}"
    )
    no_value = results[
        (results["report_date"] == pd.Timestamp(args.date)) & results["value"].isna()
    ]
    print(f"pairs with no value of their own (not tested): {len(no_value)}")

    metrics = [m for m in METRICS if METRICS[m].source.name != "TCCP"]
    for rssd, name in ISSUERS.items():
        card = scorecard(results, groups, rssd, args.date, metrics, seed=SEED)
        c = groups.loc[rssd]
        print(f"\n=== {name} (RSSD {rssd}); peer group {c} of {int((groups == c).sum())} banks")
        counts = {
            "raw": card["decision_raw"].value_counts().to_dict(),
            "bh": card["decision_bh"].value_counts().to_dict(),
        }
        print(counts)
        show = card[
            [
                "metric",
                "value",
                "peer_median",
                "gap",
                "p_value",
                "p_adjusted",
                "quartile",
                "contributing",
                "decision_raw",
                "decision_bh",
            ]
        ]
        print(show.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
