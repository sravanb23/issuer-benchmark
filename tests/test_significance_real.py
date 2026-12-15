"""M6 on the real 2025-12-31 quarter, where it is cached locally (skipped in CI).

Pins the figures recorded in docs/methodology.md section 10: the underpowered census over
every (institution, metric) pair at the M5.1 peer groups, and scorecards for large card
issuers before and after Benjamini-Hochberg.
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
    assert (len(census), int(census["underpowered"].sum())) == (66748, 651)
    by_metric = census.groupby("metric")["underpowered"].agg(["size", "sum"])
    assert tuple(by_metric.loc["interchange_yield"]) == (25, 25)
    metrics = [m for m in METRICS if METRICS[m].source.name != "TCCP"]
    expected = {  # rssd -> (material raw, material after BH, underpowered)
        1216022: (0, 0, 20),  # Synchrony Bank: card cluster, 13 peers
        1394676: (0, 0, 20),  # American Express NB
        112837: (0, 0, 20),  # Capital One NA
        852218: (17, 17, 0),  # JPMorgan Chase Bank NA
        476810: (16, 16, 1),  # Citibank NA
    }
    for rssd, (raw, bh, under) in expected.items():
        card = scorecard(results, groups, rssd, DATE, metrics, seed=20261215)
        assert (card["decision_raw"] == "MATERIAL").sum() == raw, rssd
        assert (card["decision_bh"] == "MATERIAL").sum() == bh, rssd
        assert (card["decision_raw"] == "UNDERPOWERED").sum() == under, rssd
