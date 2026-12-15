"""M6.1: nearest-neighbour peer sets, reported beside the medoid-cluster ones."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.analysis.significance import (
    MIN_CONTRIBUTORS,
    Significance,
    compare,
    gap_test,
)
from issuer_benchmark.peers.features import FEATURES, FeatureSet
from issuer_benchmark.peers.knn import KnnSpace
from tests.analysis_helpers import DATE


def _layout(seed: int = 0) -> tuple[FeatureSet, pd.Series, pd.DataFrame]:
    """300 ordinary banks and a tight 14-bank specialist cluster set apart from them, with
    a metric everyone reports and a gated one only some report."""
    rng = np.random.default_rng(seed)
    ordinary = rng.normal([12.0, 0.85, 0.002, 0.70], [1.0, 0.05, 0.002, 0.1], (300, 4))
    special = rng.normal([16.0, 0.75, 0.80, 0.85], [0.8, 0.04, 0.10, 0.05], (14, 4))
    x = np.vstack([ordinary, special])
    ids = np.arange(1, 315) * 11
    frame = pd.DataFrame(x, columns=list(FEATURES), index=pd.Index(ids, name="rssd_id"))
    names = pd.Series([f"Bank {i}" for i in ids], index=frame.index)
    empty = pd.DataFrame(columns=["rssd_id", "institution_name", "missing_features"])
    fs = FeatureSet(frame, names, empty, DATE)
    groups = pd.Series(np.r_[np.zeros(300, int), np.ones(14, int)], index=frame.index)
    values = rng.normal(0.02, 0.005, len(ids))
    values[300:] += 0.05  # the specialists genuinely run higher on this metric
    gated = np.where(rng.random(len(ids)) < 0.6, values, np.nan)
    rows = []
    for metric, vals in (("m", values), ("gated", gated)):
        for i, v in zip(ids, vals, strict=True):
            rows.append(
                {
                    "rssd_id": i,
                    "report_date": DATE,
                    "metric": metric,
                    "value": None if np.isnan(v) else float(v),
                    "null_reason": "THRESHOLD_GATED" if np.isnan(v) else None,
                }
            )
    results = pd.DataFrame(rows)
    results["value"] = results["value"].astype("Float64")
    results["null_reason"] = results["null_reason"].astype("string")
    return fs, groups, results


SPECIALIST = 301 * 11  # the first bank of the 14-bank cluster


# 3 --------------------------------------------------------------------------------------
def test_knn_peer_sets_are_deterministic_respect_the_minimum_and_carry_distances() -> None:
    fs, _, results = _layout()
    space = KnnSpace(fs)
    a = space.peers(results, SPECIALIST, "m", DATE)
    b = KnnSpace(fs).peers(results, SPECIALIST, "m", DATE)
    assert a.peer_ids.equals(b.peer_ids) and np.array_equal(a.distances, b.distances)
    assert len(a.peer_ids) == MIN_CONTRIBUTORS and a.testable
    assert SPECIALIST not in a.peer_ids
    assert (np.diff(a.distances) >= 0).all()  # nearest first
    with pytest.raises(ValueError, match="at least"):
        space.peers(results, SPECIALIST, "m", DATE, n=MIN_CONTRIBUTORS - 1)


def test_knn_skips_non_contributors_and_counts_them() -> None:
    fs, _, results = _layout()
    s = KnnSpace(fs).peers(results, SPECIALIST, "gated", DATE)
    assert s.coverage.contributing == MIN_CONTRIBUTORS
    assert s.scanned == MIN_CONTRIBUTORS + s.coverage.eligible_not_contributing
    gated = results[results["metric"] == "gated"].set_index("rssd_id")["value"]
    assert gated.reindex(s.peer_ids).notna().all()


# 4 --------------------------------------------------------------------------------------
def test_a_small_cluster_member_is_underpowered_by_cluster_and_testable_by_knn() -> None:
    fs, groups, results = _layout()
    by_cluster = gap_test(results, groups, SPECIALIST, "m", DATE, seed=4)
    assert not isinstance(by_cluster, str)
    assert by_cluster.significance is Significance.UNDERPOWERED
    assert by_cluster.coverage.contributing == 13

    knn = KnnSpace(fs).peers(results, SPECIALIST, "m", DATE)
    by_knn = compare(
        results, SPECIALIST, "m", DATE, knn.peer_ids, seed=4, peer_set="knn", coverage=knn.coverage
    )
    assert not isinstance(by_knn, str)
    assert by_knn.significance is not Significance.UNDERPOWERED and by_knn.peer_set == "knn"
    # The cost is visible: all 13 cluster mates come first, then 7 banks from outside it,
    # each farther away than every cluster mate.
    inside = knn.peer_ids.isin(groups.index[groups == 1])
    assert inside[:13].all() and not inside[13:].any()
    assert knn.distances[13:].min() > knn.distances[:13].max()
