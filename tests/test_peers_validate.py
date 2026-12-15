"""M5: validation against UBPR's published peer groups (ARI, split/merge view)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.peers.validate import (
    adjusted_rand_index,
    compare_with_ubpr,
    load_ubpr_peer_groups,
)

UBPR_SAMPLE = Path(__file__).parent / "fixtures" / "real" / "ubpr_sample.zip"


def test_ari_on_known_cases() -> None:
    a = np.array([0, 0, 1, 1])
    assert adjusted_rand_index(a, np.array([5, 5, 7, 7])) == pytest.approx(1.0)  # relabeling
    # index 0, expected 2*2/6, max 2: (0 - 2/3) / (2 - 2/3) = -0.5
    assert adjusted_rand_index(a, np.array([0, 1, 0, 1])) == pytest.approx(-0.5)
    rng = np.random.default_rng(0)
    x, y = rng.integers(0, 5, 5000), rng.integers(0, 5, 5000)
    assert abs(adjusted_rand_index(x, y)) < 0.01  # independent labelings: ~0
    with pytest.raises(ValueError):
        adjusted_rand_index(a, np.array([0, 1, 2]))


def test_ubpr_peer_groups_load_from_the_real_sample() -> None:
    g = load_ubpr_peer_groups(UBPR_SAMPLE, "2025-12-31")
    assert len(g) == 17 and g.notna().all()
    # UBPR credit card specialty group 201 (card loans > 50% of loans, assets > $3 billion)
    assert g[1216022] == "X201" and g[1394676] == "X201" and g[112837] == "X201"
    assert g[852218] == "C1" and g[476810] == "C1"  # JPMorgan, Citibank: commercial > $100B
    assert g[3353154] == "C8"  # BMO Harris Central: under $50 million


def test_split_and_merge_view() -> None:
    assignments = pd.DataFrame({"rssd_id": [1, 2, 3, 4, 5, 6], "cluster": [0, 0, 0, 1, 1, 2]})
    ubpr = pd.Series(["C5", "C5", "C6", "C6", "C6", "X201"], index=[1, 2, 3, 4, 5, 6])
    v = compare_with_ubpr(assignments, ubpr)
    assert v.compared == 6 and v.clusters_missing_ubpr == 0
    assert v.splits.loc["C6", "clusters_spanned"] == 2  # C6 is split over clusters 0 and 1
    assert v.splits.loc["C6", "share_in_main_cluster"] == pytest.approx(2 / 3, abs=1e-3)
    assert v.merges.loc[0, "ubpr_groups_spanned"] == 2  # cluster 0 merges C5 and C6
    assert v.merges.loc[2, "main_ubpr_group"] == "X201"
    assert v.contingency.to_numpy().sum() == 6
