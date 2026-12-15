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
