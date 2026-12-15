"""M6: the three-state materiality gate, coverage, and Benjamini-Hochberg."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.analysis.significance import (
    ALPHA,
    MIN_CONTRIBUTORS,
    Significance,
    benjamini_hochberg,
    gap_test,
    scorecard,
    underpowered_census,
)
from tests.analysis_helpers import DATE, one_group, results_frame, wilson

# The false-positive rate's 95% Wilson interval must overlap this band around the nominal
# 5% (fixed before the test was run).
FPR_BAND = (0.03, 0.07)


def _panel(peer_values: np.ndarray, target_value: float | None, target: int = 10_000):
    ids = [target, *range(1, len(peer_values) + 1)]
    values = {target: target_value, **{i + 1: float(v) for i, v in enumerate(peer_values)}}
    return results_frame(values), one_group(ids), target


def test_a_gated_metric_has_exactly_three_states() -> None:
    """Three states for a gated metric; DESCRIPTOR (M6.2) is the marker for a metric that
    never enters the gate."""
    gated = {d.name for d in Significance} - {"DESCRIPTOR"}
    assert gated == {"SIGNIFICANT", "NOT_SIGNIFICANT", "UNDERPOWERED"}


# 1 --------------------------------------------------------------------------------------
def test_a_known_injected_gap_is_flagged() -> None:
    peers = np.random.default_rng(0).normal(10.0, 2.0, 200)
    results, groups, target = _panel(peers, 10.0 + 1.5)  # 0.75 sd above the median
    r = gap_test(results, groups, target, "m", DATE, seed=1)
    assert not isinstance(r, str)
    assert r.significance is Significance.SIGNIFICANT and r.interval[0] > 0
    assert r.gap == pytest.approx(11.5 - np.median(peers))
    assert r.quartile == 4 and r.p_value < ALPHA


# 2 --------------------------------------------------------------------------------------
def test_false_positive_rate_without_a_gap_is_near_nominal() -> None:
    """H0: the institution sits exactly at the peer population median. Peers are drawn
    fresh each run from a skewed distribution (log-normal; population median 1.0)."""
    runs, flagged = 600, 0
    rng = np.random.default_rng(2026)
    for run in range(runs):
        peers = rng.lognormal(0.0, 1.0, 60)
        results, groups, target = _panel(peers, 1.0)
        r = gap_test(results, groups, target, "m", DATE, seed=run, resamples=2000)
        assert not isinstance(r, str)
        flagged += r.significance is Significance.SIGNIFICANT
    lo, hi = wilson(flagged, runs)
    rate = flagged / runs
    print(f"\nfalse-positive rate {rate:.3f} (95% Wilson interval {lo:.3f}-{hi:.3f}), {runs} runs")
    assert lo <= FPR_BAND[1] and hi >= FPR_BAND[0], (rate, lo, hi)


# 5 --------------------------------------------------------------------------------------
def test_a_small_peer_group_is_underpowered_not_wide_and_not_not_material() -> None:
    peers = np.random.default_rng(4).normal(0, 1, MIN_CONTRIBUTORS - 1)
    results, groups, target = _panel(peers, 5.0)  # an obvious gap, if there were power
    r = gap_test(results, groups, target, "m", DATE, seed=1)
    assert not isinstance(r, str)
    assert r.significance is Significance.UNDERPOWERED
    assert r.interval is None and r.p_value is None and r.peer_median is None
    assert r.coverage.contributing == MIN_CONTRIBUTORS - 1
    enough = np.random.default_rng(4).normal(0, 1, MIN_CONTRIBUTORS)
    results, groups, target = _panel(enough, 5.0)
    assert (
        gap_test(results, groups, target, "m", DATE, seed=1).significance
        is Significance.SIGNIFICANT
    )


# 6 --------------------------------------------------------------------------------------
def test_a_threshold_gated_metric_resamples_only_disclosers_and_reports_coverage() -> None:
    rng = np.random.default_rng(6)
    disclosers = {
        i: float(v) for i, v in zip(range(1, 31), rng.normal(0.02, 0.005, 30), strict=False)
    }
    gated = dict.fromkeys(range(31, 41))  # eligible, not disclosed
    ineligible = dict.fromkeys(range(41, 61))  # NOT_APPLICABLE: outside the universe
    target = 10_000
    values = {target: 0.05, **disclosers, **gated, **ineligible}
    reasons = {
        **dict.fromkeys(gated, "THRESHOLD_GATED"),
        **dict.fromkeys(ineligible, "NOT_APPLICABLE"),
    }
    results = results_frame(values, reasons=reasons)
    r = gap_test(results, one_group(list(values)), target, "m", DATE, seed=1)
    assert not isinstance(r, str)
    assert (r.coverage.contributing, r.coverage.eligible_not_contributing) == (30, 10)
    assert r.coverage.not_eligible == 20 and r.coverage.ratio == pytest.approx(30 / 40)
    assert r.peer_median == pytest.approx(float(np.median(list(disclosers.values()))))
    # Below the minimum once the gated peers are not counted as contributors:
    few = {target: 0.05, **dict(list(disclosers.items())[:15]), **gated}
    r2 = gap_test(
        results_frame(few, reasons=dict.fromkeys(gated, "THRESHOLD_GATED")),
        one_group(list(few)),
        target,
        "m",
        DATE,
        seed=1,
    )
    assert not isinstance(r2, str) and r2.significance is Significance.UNDERPOWERED


def test_an_institution_without_a_value_is_not_tested() -> None:
    peers = np.random.default_rng(0).normal(0, 1, 40)
    results, groups, target = _panel(peers, None)
    assert gap_test(results, groups, target, "m", DATE, seed=1) == "ABSENT"


# 8 --------------------------------------------------------------------------------------
def test_benjamini_hochberg_on_a_hand_computed_case() -> None:
    """m = 10, q = 0.05. Thresholds i*q/m = 0.005, 0.010, 0.015, ... The sorted p-values
    0.001 <= 0.005 and 0.008 <= 0.010 pass; 0.039 > 0.015 and no later p_(i) <= i*q/m,
    so exactly the two smallest are rejected. Adjusted p_(i) = min_{j>=i} m*p_(j)/j:
    0.010, 0.040, 0.084, 0.084, 0.084, 0.100, 0.1057, 0.216, 0.216, 0.216."""
    p = np.array([0.041, 0.001, 0.205, 0.039, 0.008, 0.06, 0.212, 0.042, 0.074, 0.216])
    rejected, adjusted = benjamini_hochberg(p, 0.05)
    assert rejected.tolist() == [p_ in (0.001, 0.008) for p_ in p]
    order = np.argsort(p)
    expected = [0.010, 0.040, 0.084, 0.084, 0.084, 0.100, 0.074 * 10 / 7, 0.216, 0.216, 0.216]
    np.testing.assert_allclose(adjusted[order], expected, rtol=1e-12)
    assert benjamini_hochberg(np.array([0.2, 0.3]))[0].tolist() == [False, False]


def test_scorecard_reports_raw_and_adjusted_decisions() -> None:
    """22 metrics, no true gap anywhere: BH must flag no more than the raw significance
    does, and an underpowered metric stays underpowered under both."""
    rng = np.random.default_rng(9)
    target, peers = 10_000, list(range(1, 81))
    frames = []
    for k in range(22):
        vals = rng.normal(0, 1, 80)
        frames.append(
            results_frame(
                {target: 0.0, **dict(zip(peers, map(float, vals), strict=False))}, f"m{k}"
            )
        )
    frames.append(
        results_frame({target: 3.0, **dict(zip(peers[:10], [0.0] * 10, strict=False))}, "small")
    )
    results = pd.concat(frames, ignore_index=True)
    groups = one_group([target, *peers])
    card = scorecard(
        results, groups, target, DATE, [f"m{k}" for k in range(22)] + ["small"], seed=3
    )
    raw = (card["significance_raw"] == "SIGNIFICANT").sum()
    adj = (card["significance_bh"] == "SIGNIFICANT").sum()
    assert adj <= raw
    small = card.set_index("metric").loc["small"]
    assert small["significance_raw"] == small["significance_bh"] == "UNDERPOWERED"
    again = scorecard(
        results, groups, target, DATE, [f"m{k}" for k in range(22)] + ["small"], seed=3
    )
    pd.testing.assert_frame_equal(card, again)


def test_underpowered_census_counts_peers_not_the_institution_itself() -> None:
    values = {i: float(i) for i in range(1, MIN_CONTRIBUTORS + 2)}  # 21 banks -> 20 peers each
    results = results_frame(values)
    census = underpowered_census(results, one_group(list(values)), DATE)
    assert (census["contributing_peers"] == MIN_CONTRIBUTORS).all()
    assert not census["underpowered"].any()
    smaller = {i: float(i) for i in range(1, MIN_CONTRIBUTORS + 1)}  # 20 banks -> 19 peers
    census = underpowered_census(results_frame(smaller), one_group(list(smaller)), DATE)
    assert census["underpowered"].all()
