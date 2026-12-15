"""M6.1: effect size alongside significance, and the four-cell conjunction gate."""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.analysis.significance import (
    DEFAULT_FLOOR,
    FLOORS,
    Cell,
    Significance,
    cell_of,
    gap_in_units,
    gap_test,
    scorecard,
)
from issuer_benchmark.metrics.dictionary import Unit
from tests.analysis_helpers import DATE, one_group, results_frame


def _single(peer_values: list[float], value: float, metric: str = "m"):  # noqa: ANN202
    target = 10_000
    ids = [target, *range(1, len(peer_values) + 1)]
    values = {target: value, **{i + 1: v for i, v in enumerate(peer_values)}}
    r = gap_test(results_frame(values, metric), one_group(ids), target, metric, DATE, seed=1)
    assert not isinstance(r, str)
    return r


# 1 --------------------------------------------------------------------------------------
def test_effect_size_in_both_forms_on_a_hand_computed_case() -> None:
    """Peers 1..20: median 10.5; linear quartiles 5.75 and 15.25, so IQR 9.5. An institution
    at 20 has gap 9.5 = exactly 1.0 IQR."""
    r = _single([float(v) for v in range(1, 21)], 20.0)
    assert r.peer_median == 10.5 and r.gap == 9.5
    assert r.peer_iqr == pytest.approx(9.5)
    assert r.standardized_gap == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("gap", "unit", "expected"),
    [
        (0.0024, Unit.RATIO, (24.0, "bp")),  # ROA 0.24% above the median = 24 basis points
        (-0.42, Unit.PERCENT, (-0.42, "pp")),  # UBPR NIM is in percent already
        (1.5, Unit.USD_THOUSANDS, (1_500.0, "USD")),  # Call Report amounts are in thousands
    ],
)
def test_gap_in_reading_units(gap: float, unit: Unit, expected: tuple[float, str]) -> None:
    value, label = gap_in_units(gap, unit)
    assert value == pytest.approx(expected[0]) and label == expected[1]


def test_zero_peer_spread_makes_any_nonzero_gap_infinitely_large() -> None:
    peers = [0.0] * 18 + [1.0, 2.0]  # most peers hold none of it: IQR 0
    up = _single(peers, 5.0)
    assert up.peer_iqr == 0 and up.standardized_gap == np.inf
    assert up.cell(1.0) is Cell.SIGNIFICANT_AND_LARGE
    same = _single(peers, 0.0)
    assert same.standardized_gap == 0.0


# 2 --------------------------------------------------------------------------------------
def test_the_four_cells_are_exhaustive_and_exclusive() -> None:
    assert {c.name for c in Cell} == {
        "SIGNIFICANT_AND_LARGE",
        "SIGNIFICANT_BUT_SMALL",
        "NOT_SIGNIFICANT",
        "UNDERPOWERED",
    }
    gaps = [None, -np.inf, -2.0, -0.5, -0.49, 0.0, 0.3, 0.5, 3.0, np.inf]
    gated = [s for s in Significance if s is not Significance.DESCRIPTOR]
    for sig, g, floor in itertools.product(gated, gaps, FLOORS):
        if sig is Significance.SIGNIFICANT and g is None:
            continue  # a significant result always carries its gap
        cell = cell_of(sig, g, floor)
        assert isinstance(cell, Cell)
        if sig is Significance.UNDERPOWERED:
            assert cell is Cell.UNDERPOWERED
        elif sig is Significance.NOT_SIGNIFICANT:
            assert cell is Cell.NOT_SIGNIFICANT
        else:
            large = abs(g) >= floor
            assert cell is (Cell.SIGNIFICANT_AND_LARGE if large else Cell.SIGNIFICANT_BUT_SMALL)


def test_significant_but_small_is_a_real_state() -> None:
    """A big peer group pins the median down: a gap of a tenth of an IQR is significant
    but not material at any floor reported."""
    rng = np.random.default_rng(5)
    peers = list(rng.normal(0.0, 1.0, 4000))
    iqr = float(np.subtract(*np.quantile(peers, [0.75, 0.25])))
    r = _single(peers, float(np.median(peers)) + 0.1 * iqr)
    assert r.significance is Significance.SIGNIFICANT
    for f in FLOORS:
        assert r.cell(f) is Cell.SIGNIFICANT_BUT_SMALL
    big = _single(peers, float(np.median(peers)) + 1.2 * iqr)
    assert big.cell(DEFAULT_FLOOR) is Cell.SIGNIFICANT_AND_LARGE


def test_scorecard_reports_every_cell_at_every_floor_raw_and_after_bh() -> None:
    rng = np.random.default_rng(8)
    target, peers = 10_000, list(range(1, 201))
    frames = []
    offsets = {"tiny": 0.15, "large": 1.5, "none": 0.0}
    for name, off in offsets.items():
        vals = rng.normal(0, 1, 200)
        iqr = float(np.subtract(*np.quantile(vals, [0.75, 0.25])))
        own = float(np.median(vals)) + off * iqr
        frames.append(
            results_frame({target: own, **dict(zip(peers, map(float, vals), strict=True))}, name)
        )
    frames.append(results_frame({target: 1.0, **dict.fromkeys(peers[:5], 0.0)}, "few"))
    results = pd.concat(frames, ignore_index=True)
    family = (*offsets, "few")
    card = scorecard(
        results, one_group([target, *peers]), target, DATE, list(family), seed=2, family=family
    )
    card = card.set_index("metric")
    for f in FLOORS:
        for kind in ("raw", "bh"):
            assert card[f"cell_{kind}_{f:g}"].isin([c.name for c in Cell]).all()
    assert card.at["large", "cell_bh_0.5"] == "SIGNIFICANT_AND_LARGE"
    assert card.at["few", "cell_raw_0.5"] == card.at["few", "cell_bh_0.5"] == "UNDERPOWERED"
    assert card.at["none", "cell_raw_0.5"] == "NOT_SIGNIFICANT"
