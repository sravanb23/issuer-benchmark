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
    assert len(g) == 18 and g.notna().all()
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


# ---- M5.1: granularity-robust measures, selection rules, curves -------------------------
def test_homogeneity_and_completeness_answer_different_questions() -> None:
    from issuer_benchmark.peers.validate import agreement

    ubpr = np.array([1, 1, 2, 2])
    one = agreement(np.array([0, 0, 0, 0]), ubpr)  # one big cluster
    assert one.completeness == pytest.approx(1.0) and one.homogeneity == pytest.approx(0.0)
    singletons = agreement(np.array([0, 1, 2, 3]), ubpr)  # every bank alone
    assert singletons.homogeneity == pytest.approx(1.0) and singletons.completeness < 1
    same = agreement(np.array([7, 7, 9, 9]), ubpr)
    assert (same.ari, same.nmi, same.homogeneity, same.completeness) == pytest.approx((1, 1, 1, 1))
    # NMI (arithmetic) is the harmonic mean of homogeneity and completeness (V-measure).
    rng = np.random.default_rng(1)
    x, y = rng.integers(0, 6, 400), rng.integers(0, 4, 400)
    g = agreement(x, y)
    assert g.nmi == pytest.approx(
        2 * g.homogeneity * g.completeness / (g.homogeneity + g.completeness)
    )
    swapped = agreement(y, x)  # swapping roles swaps homogeneity and completeness
    assert swapped.homogeneity == pytest.approx(g.completeness)


def test_selection_rules() -> None:
    from issuer_benchmark.peers.validate import bootstrap_k, ubpr_granularity_k

    ubpr = pd.Series(["C5", "C5", "C6", "X201"], index=[1, 2, 3, 4])
    assert ubpr_granularity_k(ubpr, [1, 2, 3]) == 2
    with pytest.raises(KeyError):
        ubpr_granularity_k(ubpr, [1, 99])
    curve = pd.DataFrame({"median_size": [200.0, 60.0, 31.0, 12.0]}, index=[2, 5, 9, 30])
    assert bootstrap_k(curve, 30) == 9
    assert bootstrap_k(curve, 500) is None


def test_diagnostic_curve_reports_every_measure_at_every_k() -> None:
    from issuer_benchmark.peers.validate import diagnostic_curve
    from tests.test_peers_cluster import _injected

    fs, truth = _injected(n_per=60)
    reference = pd.Series(truth, index=fs.features.index)
    curve, labels = diagnostic_curve(fs, reference, k_range=(2, 3, 4, 5, 6), seed=3)
    assert list(curve.index) == [2, 3, 4, 5, 6] and set(labels) == {2, 3, 4, 5, 6}
    for col in ("silhouette", "ari", "nmi", "homogeneity", "completeness", "median_size"):
        assert curve[col].notna().all(), col
    assert curve.loc[4, "ari"] > 0.95 and curve.loc[4, "nmi"] > 0.9  # the injected groups
    assert (curve["min_size"] > 0).all()
