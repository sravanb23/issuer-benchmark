"""M7: Oaxaca-Blinder decomposition of the efficiency-ratio gap, with bootstrap intervals.

The constructed cases use a stated tolerance: a component that should carry the whole gap
must carry it within ATTRIBUTION_TOL of the gap, and one that should carry none must stay
within ATTRIBUTION_TOL of zero. With 400 banks per group and noise sd 2 pp, sampling error
in the group means is about 1% of the gaps constructed here, so 5% is a real test.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.analysis.oaxaca import (
    CHARACTERISTICS,
    GROUP_A,
    GROUP_B,
    LARGE_MIN_USD_THOUSANDS,
    MID_SIZE_MIN_USD_THOUSANDS,
    PRIMARY_REFERENCE,
    PRIMARY_WEIGHTING,
    TOLERANCE,
    NoDecomposition,
    OaxacaResult,
    Panel,
    build_panel,
    decompose,
    issuer_groups,
    oaxaca,
    robustness,
)
from issuer_benchmark.analysis.significance import MIN_CONTRIBUTORS
from issuer_benchmark.peers.features import FeatureSet
from tests.analysis_helpers import DATE

ATTRIBUTION_TOL = 0.05
N = 400
SD = np.array([1.0, 0.05, 0.1, 0.1])  # log assets, deposits/assets, card share, loans/assets
BETA = np.array([-3.0, 20.0, 15.0, -10.0])


def _x(rng: np.random.Generator, mu: list[float], n: int = N) -> np.ndarray:
    return rng.normal(mu, SD, (n, 4))


def _panel(
    y_a: np.ndarray,
    x_a: np.ndarray,
    y_b: np.ndarray,
    x_b: np.ndarray,
    assets: np.ndarray | None = None,
) -> Panel:
    n_a, n_b = len(y_a), len(y_b)
    idx = pd.Index(np.arange(1, n_a + n_b + 1), name="rssd_id")
    return Panel(
        y=pd.Series(np.r_[y_a, y_b], idx),
        x=pd.DataFrame(np.vstack([x_a, x_b]), idx, list(CHARACTERISTICS)),
        group=pd.Series([GROUP_A] * n_a + [GROUP_B] * n_b, idx),
        assets=pd.Series(np.ones(n_a + n_b) if assets is None else assets, idx),
        dropped=pd.DataFrame(columns=["rssd_id", "group", "reason"]),
    )


def _mix_only(seed: int = 0) -> tuple[np.ndarray, ...]:
    """Same coefficients in both groups; different composition. Mix is the whole gap."""
    rng = np.random.default_rng(seed)
    x_a, x_b = _x(rng, [11, 0.8, 0.3, 0.6]), _x(rng, [13, 0.7, 0.1, 0.7])
    y_a = 70 + x_a @ BETA + rng.normal(0, 2, N)
    y_b = 70 + x_b @ BETA + rng.normal(0, 2, N)
    return y_a, x_a, y_b, x_b


def _coefficients_only(seed: int = 1) -> tuple[np.ndarray, ...]:
    """Identical composition (independent draws from one distribution); different
    coefficients. Mix explains none of the gap."""
    rng = np.random.default_rng(seed)
    x_a, x_b = _x(rng, [12, 0.8, 0.2, 0.65]), _x(rng, [12, 0.8, 0.2, 0.65])
    y_a = 78 + x_a @ BETA + rng.normal(0, 2, N)
    y_b = 70 + x_b @ (BETA * [1.2, 1, 1, 1]) + rng.normal(0, 2, N)
    return y_a, x_a, y_b, x_b


def test_primary_choices_are_fixed() -> None:
    assert (PRIMARY_REFERENCE, PRIMARY_WEIGHTING) == ("pooled", "equal")
    assert CHARACTERISTICS == (
        "log_total_assets",
        "deposits_to_assets",
        "card_share_of_loans",
        "loans_to_assets",
    )


# 3 --------------------------------------------------------------------------------------
@pytest.mark.parametrize("reference", ["pooled", "A", "B"])
@pytest.mark.parametrize("weighting", ["equal", "assets"])
def test_components_sum_to_the_raw_gap(reference: str, weighting: str) -> None:
    rng = np.random.default_rng(3)
    y_a, x_a, y_b, x_b = _mix_only()
    w_a, w_b = (
        (None, None) if weighting == "equal" else (rng.lognormal(0, 2, N), rng.lognormal(0, 2, N))
    )
    d = decompose(y_a, x_a, y_b, x_b, w_a=w_a, w_b=w_b, reference=reference, weighting=weighting)  # type: ignore[arg-type]
    wa = np.ones(N) if w_a is None else w_a
    wb = np.ones(N) if w_b is None else w_b
    raw = np.average(y_a, weights=wa) - np.average(y_b, weights=wb)
    assert abs(d.gap - raw) <= TOLERANCE
    assert abs(d.endowment + d.unexplained - raw) <= TOLERANCE
    assert abs(d.endowment_3 + d.coefficients_3 + d.interaction_3 - raw) <= TOLERANCE
    assert abs(d.detailed_endowment.sum() - d.endowment) <= TOLERANCE


def test_the_identity_holds_on_every_bootstrap_replicate() -> None:
    r = oaxaca(_panel(*_mix_only()), seed=7, resamples=200)
    assert isinstance(r, OaxacaResult) and r.max_identity_error <= TOLERANCE


# 4 --------------------------------------------------------------------------------------
def test_mix_explains_the_whole_gap_by_construction() -> None:
    y_a, x_a, y_b, x_b = _mix_only()
    for reference in ("pooled", "A", "B"):
        d = decompose(y_a, x_a, y_b, x_b, reference=reference)  # type: ignore[arg-type]
        assert abs(d.gap) > 10
        assert d.endowment / d.gap == pytest.approx(1.0, abs=ATTRIBUTION_TOL), reference
        assert abs(d.unexplained / d.gap) <= ATTRIBUTION_TOL, reference


# 5 --------------------------------------------------------------------------------------
def test_identical_composition_attributes_none_of_the_gap_to_mix() -> None:
    y_a, x_a, y_b, x_b = _coefficients_only()
    for reference in ("pooled", "A", "B"):
        d = decompose(y_a, x_a, y_b, x_b, reference=reference)  # type: ignore[arg-type]
        assert abs(d.gap) > 10
        assert abs(d.endowment / d.gap) <= ATTRIBUTION_TOL, reference
        assert d.unexplained / d.gap == pytest.approx(1.0, abs=ATTRIBUTION_TOL), reference


# 6 --------------------------------------------------------------------------------------
def test_bootstrap_intervals_are_deterministic_under_a_seed() -> None:
    p = _panel(*_mix_only())
    a = oaxaca(p, seed=11, resamples=300)
    b = oaxaca(p, seed=11, resamples=300)
    c = oaxaca(p, seed=12, resamples=300)
    assert isinstance(a, OaxacaResult) and isinstance(b, OaxacaResult)
    assert isinstance(c, OaxacaResult)
    pd.testing.assert_frame_equal(a.intervals, b.intervals)
    assert not a.intervals["low"].equals(c.intervals["low"])
    iv = a.intervals
    assert (iv["low"] <= iv["estimate"]).all() and (iv["estimate"] <= iv["high"]).all()
    assert {"gap", "endowment", "unexplained", "interaction_3"} <= set(iv.index)
    assert {f"endowment[{k}]" for k in CHARACTERISTICS} <= set(iv.index)


# 7 --------------------------------------------------------------------------------------
def test_swapping_the_reference_moves_the_split_as_theory_predicts() -> None:
    """Group A is larger (higher log assets) and its scale slope is twice group B's, with
    the same sign. The endowment is the composition gap priced at the reference slope, so
    E(A reference) = 2 x E(B reference), and the pooled reference lies between them. The
    unexplained part moves the other way, and the threefold interaction is exactly the
    difference between the two group references."""
    rng = np.random.default_rng(5)
    x_a, x_b = _x(rng, [13, 0.8, 0.2, 0.65]), _x(rng, [12, 0.8, 0.2, 0.65])
    y_a = 70 + x_a @ (BETA * [2, 1, 1, 1]) + rng.normal(0, 2, N)
    y_b = 70 + x_b @ BETA + rng.normal(0, 2, N)
    e = {r: decompose(y_a, x_a, y_b, x_b, reference=r) for r in ("A", "B", "pooled")}  # type: ignore[arg-type]
    assert e["A"].endowment < e["pooled"].endowment < e["B"].endowment < 0  # slope is -3
    assert e["A"].endowment / e["B"].endowment == pytest.approx(2.0, rel=0.1)
    assert e["A"].unexplained > e["pooled"].unexplained > e["B"].unexplained
    d = e["B"]
    assert d.interaction_3 == pytest.approx(e["A"].endowment - e["B"].endowment, abs=1e-9)
    assert d.endowment_3 == pytest.approx(e["B"].endowment, abs=1e-9)


# 8 --------------------------------------------------------------------------------------
def test_an_underpowered_group_yields_no_decomposition() -> None:
    y_a, x_a, y_b, x_b = _mix_only()
    k = MIN_CONTRIBUTORS - 1
    r = oaxaca(_panel(y_a[:k], x_a[:k], y_b, x_b), seed=1, resamples=50)
    assert isinstance(r, NoDecomposition)
    assert (r.n_a, r.n_b, r.minimum) == (k, N, MIN_CONTRIBUTORS)
    assert not hasattr(r, "point") and not hasattr(r, "intervals")  # no point estimate
    assert all(
        isinstance(v, NoDecomposition)
        for v in robustness(_panel(y_a, x_a, y_b[:k], x_b[:k]), seed=1, resamples=10).values()
    )
    ok = oaxaca(_panel(y_a[: k + 1], x_a[: k + 1], y_b, x_b), seed=1, resamples=50)
    assert isinstance(ok, OaxacaResult)


# Weighting, nulls and groups --------------------------------------------------------------
def test_equal_and_asset_weighting_can_disagree_in_sign() -> None:
    """Group A: many small banks with high ratios and a few very large ones with low
    ratios. Per institution A is worse than B; per dollar it is better."""
    rng = np.random.default_rng(9)
    n_small, n_big = 60, 5
    x_a = _x(rng, [12, 0.8, 0.2, 0.65], n_small + n_big)
    x_b = _x(rng, [12, 0.8, 0.2, 0.65], 65)
    y_a = np.r_[rng.normal(75, 2, n_small), rng.normal(45, 2, n_big)]
    y_b = rng.normal(62, 2, 65)
    assets = np.r_[np.ones(n_small), np.full(n_big, 1_000.0), np.ones(65)]
    p = _panel(y_a, x_a, y_b, x_b, assets)
    eq = oaxaca(p, seed=1, resamples=50, weighting="equal")
    aw = oaxaca(p, seed=1, resamples=50, weighting="assets")
    assert isinstance(eq, OaxacaResult) and isinstance(aw, OaxacaResult)
    assert eq.point.gap > 0 > aw.point.gap


def _features(ids: list[int], excluded: list[int]) -> FeatureSet:
    rng = np.random.default_rng(2)
    kept = [i for i in ids if i not in excluded]
    frame = pd.DataFrame(
        rng.normal(size=(len(kept), 4)), pd.Index(kept, name="rssd_id"), list(CHARACTERISTICS)
    )
    ex = pd.DataFrame(
        {"rssd_id": excluded, "institution_name": "x", "missing_features": "loans_to_assets"}
    )
    return FeatureSet(frame, pd.Series("bank", index=frame.index), ex, DATE)


def test_nulls_leave_the_regression_and_are_counted_by_group() -> None:
    ids = list(range(1, 51))
    groups = pd.Series([GROUP_A] * 25 + [GROUP_B] * 25, pd.Index(ids, name="rssd_id"))
    y = pd.Series(np.linspace(50, 70, 50), index=groups.index)
    y[3] = np.nan  # group A, missing the outcome
    assets = pd.Series(1.0, index=groups.index)
    p = build_panel(y, _features(ids, excluded=[4, 30, 31]), groups, assets)
    assert (p.size(GROUP_A), p.size(GROUP_B)) == (23, 23)
    assert p.dropped_counts().to_dict() == {GROUP_A: 2, GROUP_B: 2}
    assert set(p.dropped["reason"]) == {"missing efficiency_ratio", "missing characteristic"}
    assert p.x.notna().all().all() and p.y.notna().all()


def test_group_boundaries_are_exactly_as_declared() -> None:
    from tests.analysis_helpers import results_frame

    # rssd: (card loans $K, card share, RC-K average assets $K, expected group)
    cases = {
        1: (100_000, 0.05, MID_SIZE_MIN_USD_THOUSANDS, GROUP_A),  # both floors met exactly
        2: (99_999, 0.50, 50_000_000, None),  # card loans just under the floor
        3: (5_000_000, 0.0499, 50_000_000, None),  # share just under 5%
        4: (5_000_000, 0.30, MID_SIZE_MIN_USD_THOUSANDS - 1, None),  # just under $10B
        5: (5_000_000, 0.30, LARGE_MIN_USD_THOUSANDS - 1, GROUP_A),
        6: (5_000_000, 0.30, LARGE_MIN_USD_THOUSANDS, GROUP_B),
    }
    results = pd.concat(
        [
            results_frame({i: float(c[0]) for i, c in cases.items()}, "card_loans"),
            results_frame({i: c[1] for i, c in cases.items()}, "card_share_of_loans"),
        ],
        ignore_index=True,
    )
    bq = pd.DataFrame(
        {
            "rssd_id": list(cases),
            "report_date": DATE,
            "cr_avg_total_assets": [float(c[2]) for c in cases.values()],
        }
    )
    g = issuer_groups(results, bq, DATE)
    assert g.issuers == 4
    expected = {i: c[3] for i, c in cases.items() if c[3] is not None}
    assert g.labels.to_dict() == expected
    assert "$10,000,000K" in g.definition and "$100,000,000K" in g.definition


def test_shares_of_the_gap_only_when_the_gap_is_distinguishable_from_zero() -> None:
    real = oaxaca(_panel(*_mix_only()), seed=3, resamples=300)
    assert isinstance(real, OaxacaResult)
    iv = real.intervals
    assert iv["gap_excludes_zero"].all() and iv["share_low"].notna().all()
    assert iv.at["gap", "share_of_gap"] == 1.0
    # No gap at all: identical populations. Shares would divide by noise around 0.
    rng = np.random.default_rng(4)
    x_a, x_b = _x(rng, [12, 0.8, 0.2, 0.65]), _x(rng, [12, 0.8, 0.2, 0.65])
    none = oaxaca(
        _panel(
            70 + x_a @ BETA + rng.normal(0, 2, N), x_a, 70 + x_b @ BETA + rng.normal(0, 2, N), x_b
        ),
        seed=3,
        resamples=300,
    )
    assert isinstance(none, OaxacaResult)
    assert not none.intervals["gap_excludes_zero"].any()
    assert none.intervals[["share_of_gap", "share_low", "share_high"]].isna().all().all()
    assert none.intervals["width"].notna().all()  # intervals in pp are still reported
