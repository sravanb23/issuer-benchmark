"""M6: the institution-axis bootstrap."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.analysis.bootstrap import (
    bootstrap_medians,
    percentile_interval,
    rng_for,
)
from issuer_benchmark.analysis.significance import gap_test
from tests.analysis_helpers import DATE, one_group, results_frame


# 3 --------------------------------------------------------------------------------------
def test_intervals_are_deterministic_under_a_fixed_seed() -> None:
    peers = np.random.default_rng(0).lognormal(0, 1, 50)
    a = percentile_interval(bootstrap_medians(peers, rng_for(7, 123, "m", DATE.date())))
    b = percentile_interval(bootstrap_medians(peers, rng_for(7, 123, "m", DATE.date())))
    c = percentile_interval(bootstrap_medians(peers, rng_for(8, 123, "m", DATE.date())))
    assert a == b and a != c
    # A test's draws do not depend on which other tests ran first.
    rng_for(7, 999, "other", DATE.date()).random(1000)
    assert percentile_interval(bootstrap_medians(peers, rng_for(7, 123, "m", DATE.date()))) == a


# 4 --------------------------------------------------------------------------------------
def test_interval_width_shrinks_as_the_peer_group_grows() -> None:
    sizes = (20, 40, 80, 160, 320, 640)
    rng = np.random.default_rng(42)
    widths = []
    for n in sizes:
        w = []
        for rep in range(20):  # average over datasets so the trend is not one draw's luck
            peers = rng.lognormal(0, 1, n)
            lo, hi = percentile_interval(bootstrap_medians(peers, rng_for(1, n, rep), 2000))
            w.append(hi - lo)
        widths.append(float(np.mean(w)))
    assert all(a > b for a, b in zip(widths, widths[1:], strict=False)), widths
    assert widths[-1] < widths[0] / 3  # ~1/sqrt(n): 32x the peers, about 1/5.7 the width


def test_nulls_are_refused_not_imputed() -> None:
    with pytest.raises(ValueError, match="not imputed"):
        bootstrap_medians(np.array([1.0, np.nan, 2.0]), np.random.default_rng(0))


# 7 --------------------------------------------------------------------------------------
def test_the_resampling_axis_is_the_institution_within_one_metric_and_date() -> None:
    """Two report dates and two metrics with very different levels. The right axis
    resamples only the target (metric, date)'s peer institutions; pooling dates or metrics
    would put the median far away. The test asserts the right answer and that the wrong
    axis is visibly different."""
    rng = np.random.default_rng(3)
    peers = list(range(1, 61))
    target = 1000
    ids = [target, *peers]
    later = pd.Timestamp("2026-12-31")
    frames = [
        results_frame(
            {i: float(v) for i, v in zip(ids, rng.normal(1.0, 0.2, 61), strict=False)}, "m", DATE
        ),
        results_frame(
            {i: float(v) for i, v in zip(ids, rng.normal(100.0, 5.0, 61), strict=False)}, "m", later
        ),
        results_frame(
            {i: float(v) for i, v in zip(ids, rng.normal(-50.0, 5.0, 61), strict=False)},
            "other",
            DATE,
        ),
    ]
    results = pd.concat(frames, ignore_index=True)
    groups = one_group(ids)
    r = gap_test(results, groups, target, "m", DATE, seed=11)
    assert not isinstance(r, str)
    right = frames[0].set_index("rssd_id").loc[peers, "value"].to_numpy(dtype="float64")
    assert r.peer_median == pytest.approx(float(np.median(right)))
    expected = percentile_interval(
        r.value - bootstrap_medians(right, rng_for(11, target, "m", DATE.date()))
    )
    assert r.interval == pytest.approx(expected)
    # Wrong axis 1: pool both report dates for the same institutions.
    pooled_dates = results[(results["metric"] == "m") & results["rssd_id"].isin(peers)]
    wrong = percentile_interval(
        r.value - bootstrap_medians(pooled_dates["value"].to_numpy("float64"), rng_for(11, 0))
    )
    assert abs(wrong[0] - r.interval[0]) > 10 * (r.interval[1] - r.interval[0])
    # Wrong axis 2: pool metrics on the same date.
    pooled_metrics = results[(results["report_date"] == DATE) & results["rssd_id"].isin(peers)]
    wrong2 = percentile_interval(
        r.value - bootstrap_medians(pooled_metrics["value"].to_numpy("float64"), rng_for(11, 0))
    )
    assert abs(wrong2[1] - r.interval[1]) > 10 * (r.interval[1] - r.interval[0])
    # Wrong axis 3: resampling "within" an institution has nothing to resample: one value.
    assert results.groupby(["rssd_id", "metric", "report_date"]).size().max() == 1
