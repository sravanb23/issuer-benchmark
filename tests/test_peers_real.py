"""M5 on the real 2025-12-31 quarter, where it is cached locally (skipped in CI).

Pins the recorded result in docs/methodology.md: with the fixed features and seed, k = 2
(selected by mean silhouette over 2..20 in scripts/peer_groups.py) gives these clusters and
this ARI against UBPR's published peer groups. Only the selected k is re-run here, to keep
the test fast; the full criterion curve is produced by the script.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from issuer_benchmark.peers.cluster import cluster_peers
from issuer_benchmark.peers.features import build_features
from issuer_benchmark.peers.validate import compare_with_ubpr, load_ubpr_peer_groups
from issuer_benchmark.sources import assemble_bank_quarters
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.ubpr import load_ubpr

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
DATE = "2025-12-31"
_CACHED = all(Cache(RAW).latest(s, DATE) for s in ("call_report", "ubpr"))


@pytest.mark.skipif(not _CACHED, reason="2025-12-31 Call Report and UBPR not cached in data/raw")
def test_recorded_real_peer_groups() -> None:
    cache, policy = Cache(RAW), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(DATE, cache, policy)
    ub, uv = load_ubpr(DATE, cache, policy)
    fs = build_features(assemble_bank_quarters(cr, ub))
    assert len(fs.features) == 4303 and len(fs.excluded) == 91
    assert set(fs.excluded["missing_features"]) == {"card_share_of_loans"}
    pg = cluster_peers(fs, seed=20261215, k_range=(2,))
    assert pg.medoids["size"].tolist() == [1765, 2538]
    assert pg.medoids["institution_name"].tolist() == [
        "STATE BANK & TRUST CO.",
        "AMERICAN BANK, NATIONAL ASSOCIATION",
    ]
    v = compare_with_ubpr(pg.assignments, load_ubpr_peer_groups(uv.path, DATE))
    assert v.compared == 4303 and round(v.ari, 4) == 0.0493


CARD_CLUSTER = {
    "MERRICK BANK",
    "CAPITAL ONE, NATIONAL ASSOCIATION",
    "AMERICAN EXPRESS NATIONAL BANK",
    "SYNCHRONY BANK",
    "BARCLAYS BANK DELAWARE",
    "COMENITY BANK",
    "COMENITY CAPITAL BANK",
    "STRIDE BANK, NATIONAL ASSOCIATION",
    "CREDIT ONE BANK, NATIONAL ASSOCIATION",
    "TCM BANK, NATIONAL ASSOCIATION",
    "TD BANK USA, NATIONAL ASSOCIATION",
    "USAA FEDERAL SAVINGS BANK",
    "VARO BANK, NATIONAL ASSOCIATION",
    "1ST FINANCIAL BANK USA",
}


@pytest.mark.skipif(not _CACHED, reason="2025-12-31 Call Report and UBPR not cached in data/raw")
def test_recorded_m5_1_peer_groups_at_ubpr_granularity() -> None:
    """M5.1: k = number of UBPR groups present (21); the recorded agreement measures and the
    14-bank card cluster, medoid Merrick Bank, containing all 10 UBPR credit card banks."""
    from issuer_benchmark.peers.validate import agreement, cluster_at_ubpr_granularity

    cache, policy = Cache(RAW), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(DATE, cache, policy)
    ub, uv = load_ubpr(DATE, cache, policy)
    fs = build_features(assemble_bank_quarters(cr, ub))
    ubpr = load_ubpr_peer_groups(uv.path, DATE)
    pg = cluster_at_ubpr_granularity(fs, ubpr, seed=20261215)
    assert pg.k == 21
    a = pg.assignments.set_index("rssd_id")
    g = agreement(a["cluster"].to_numpy(), ubpr.reindex(a.index).to_numpy())
    assert (round(g.ari, 4), round(g.nmi, 4)) == (0.1286, 0.3547)
    assert (round(g.homogeneity, 4), round(g.completeness, 4)) == (0.4323, 0.3007)
    x_banks = ubpr.index[ubpr.str.startswith("X")]
    (card,) = set(a.loc[a.index.intersection(x_banks), "cluster"])  # one cluster holds all X
    members = a[a["cluster"] == card]
    assert set(members["institution_name"].str.strip()) == CARD_CLUSTER
    medoid = pg.medoids.set_index("cluster").at[card, "institution_name"]
    assert medoid.strip() == "MERRICK BANK"
