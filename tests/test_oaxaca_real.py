"""M7, local only: the declared issuer groups on 2025-12-31 are too small to decompose.

This pins the group boundary's consequence, not a decomposition result: under the declared
definition there are 5 mid-size and 10 large card issuers, both below the M6 minimum of 20,
so the machinery must refuse. The headline analysis is M10's.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from issuer_benchmark.analysis.oaxaca import (
    GROUP_A,
    GROUP_B,
    NoDecomposition,
    build_panel,
    issuer_groups,
    oaxaca,
)
from issuer_benchmark.sources.base import Cache

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
DATE = "2025-12-31"
_CACHED = all(Cache(RAW).latest(s, DATE) for s in ("call_report", "ubpr"))


@pytest.mark.skipif(not _CACHED, reason="2025-12-31 Call Report and UBPR not cached in data/raw")
def test_declared_issuer_groups_are_underpowered_on_the_real_quarter() -> None:
    from issuer_benchmark.metrics.compute import compute_metrics
    from issuer_benchmark.peers.features import build_features
    from issuer_benchmark.sources import assemble_bank_quarters
    from issuer_benchmark.sources.base import RefreshPolicy
    from issuer_benchmark.sources.call_report import load_call_report
    from issuer_benchmark.sources.ubpr import load_ubpr

    cache, policy = Cache(RAW), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(DATE, cache, policy)
    ub, _ = load_ubpr(DATE, cache, policy)
    bank = assemble_bank_quarters(cr, ub)
    results = compute_metrics(bank).frame
    g = issuer_groups(results, bank, DATE)
    assert g.issuers == 29  # the M4.1 interchange-floor population
    assert g.counts().to_dict() == {GROUP_A: 5, GROUP_B: 10}
    y = results[results["metric"] == "efficiency_ratio"].set_index("rssd_id")["value"]
    assets = bank.set_index("rssd_id")["cr_avg_total_assets"].astype("float64")
    panel = build_panel(y.astype("float64"), build_features(bank), g.labels, assets)
    assert (panel.size(GROUP_A), panel.size(GROUP_B)) == (5, 10)
    assert panel.dropped.empty
    r = oaxaca(panel, seed=20261215, resamples=10)
    assert isinstance(r, NoDecomposition) and (r.n_a, r.n_b) == (5, 10)
