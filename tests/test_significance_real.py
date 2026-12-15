"""M6 on the real 2025-12-31 quarter, where it is cached locally (skipped in CI).

Pins the figures recorded in docs/methodology.md sections 10-11: the underpowered census
over every (institution, metric) pair at the M5.1 peer groups; megabank scorecards under the
conjunction gate at each floor; and a card specialist against both peer definitions.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from issuer_benchmark.analysis.significance import scorecard, underpowered_census
from issuer_benchmark.metrics import METRICS
from issuer_benchmark.metrics.compute import compute_metrics
from issuer_benchmark.peers.features import build_features
from issuer_benchmark.peers.validate import cluster_at_ubpr_granularity, load_ubpr_peer_groups
from issuer_benchmark.sources import assemble_bank_quarters
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.ubpr import load_ubpr

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
DATE = "2025-12-31"
_CACHED = all(Cache(RAW).latest(s, DATE) for s in ("call_report", "ubpr"))


@pytest.mark.skipif(not _CACHED, reason="2025-12-31 Call Report and UBPR not cached in data/raw")
def test_recorded_real_census_and_card_issuer_scorecards() -> None:
    cache, policy = Cache(RAW), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(DATE, cache, policy)
    ub, uv = load_ubpr(DATE, cache, policy)
    bank = assemble_bank_quarters(cr, ub)
    results = compute_metrics(bank).frame
    pg = cluster_at_ubpr_granularity(
        build_features(bank), load_ubpr_peer_groups(uv.path, DATE), seed=20261215
    )
    groups = pg.assignments.set_index("rssd_id")["cluster"]
    census = underpowered_census(results, groups, DATE)
    assert (len(census), int(census["underpowered"].sum())) == (66748, 581)
    # M6.2: descriptors are listed but never gated, so never underpowered.
    assert int(census["gated"].sum()) == 45233
    assert not census.loc[~census["gated"], "underpowered"].any()
    by_metric = census.groupby("metric")["underpowered"].agg(["size", "sum"])
    assert tuple(by_metric.loc["interchange_yield"]) == (25, 25)
    metrics = [m for m in METRICS if METRICS[m].source.name != "TCCP"]
    # rssd -> (significant raw, material at floor 0.25 / 0.5 / 1.0 after BH, underpowered).
    # M6.2: the 5 descriptors are no longer gated; M6.1 had JPMorgan 17 / (16, 12, 7).
    expected = {
        1216022: (0, (0, 0, 0), 15),  # Synchrony Bank: card cluster, 13 peers
        1394676: (0, (0, 0, 0), 15),  # American Express NB
        112837: (0, (0, 0, 0), 15),  # Capital One NA
        852218: (12, (11, 7, 2), 0),  # JPMorgan Chase Bank NA
        476810: (11, (7, 4, 1), 1),  # Citibank NA
        480228: (10, (6, 4, 1), 1),  # Bank of America NA
    }
    descriptors = [m for m in metrics if METRICS[m].higher_is_better is None]
    gate_cols = ["significance_raw", "significance_bh"] + [
        f"cell_{k}_{f:g}" for f in (0.25, 0.5, 1.0) for k in ("raw", "bh")
    ]
    for rssd, (sig, material, under) in expected.items():
        card = scorecard(results, groups, rssd, DATE, metrics, seed=20261215)
        assert (card["significance_raw"] == "SIGNIFICANT").sum() == sig, rssd
        got = tuple(
            int((card[f"cell_bh_{f:g}"] == "SIGNIFICANT_AND_LARGE").sum()) for f in (0.25, 0.5, 1.0)
        )
        assert got == material, rssd
        assert (card["significance_raw"] == "UNDERPOWERED").sum() == under, rssd
        # No descriptor produces a verdict on real data either; each is visibly marked.
        d = card[card["metric"].isin(descriptors)]
        assert len(d) == len(descriptors) and (d[gate_cols] == "DESCRIPTOR").all().all(), rssd

    # M6.1: a card specialist is underpowered by cluster and testable by kNN.
    from issuer_benchmark.analysis.significance import compare, scorecard_from
    from issuer_benchmark.peers.knn import KnnSpace

    space = KnnSpace(build_features(bank))
    synchrony = 1216022
    s = space.peers(results, synchrony, "total_assets", DATE)
    mates = set(groups.index[groups == groups.loc[synchrony]]) - {synchrony}
    inside = [p in mates for p in s.peer_ids]
    assert inside == [True] * 13 + [False] * 7  # all 13 cluster mates, then 7 outsiders
    assert round(float(s.distances[0]), 2) == 1.71 and round(float(s.distances[-1]), 2) == 17.56
    knn = scorecard_from(
        [
            (
                m,
                compare(
                    results,
                    synchrony,
                    m,
                    DATE,
                    (k := space.peers(results, synchrony, m, DATE)).peer_ids,
                    seed=20261215,
                    peer_set="knn",
                    coverage=k.coverage,
                ),
            )
            for m in metrics
        ]
    )
    assert int((knn["cell_bh_0.5"] == "SIGNIFICANT_AND_LARGE").sum()) == 5  # M6.1: 10
    assert (knn.loc[knn["metric"].isin(descriptors), gate_cols] == "DESCRIPTOR").all().all()
    assert not (knn["significance_raw"] == "UNDERPOWERED").any()
