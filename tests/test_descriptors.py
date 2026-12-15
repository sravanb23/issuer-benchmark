"""M6.2: metrics with higher_is_better = None are descriptors. They are reported (value,
peer median, percentile position) but never pass through the significance or materiality
gate, and the exclusion is visible in the gate's output rather than a silent omission."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.analysis.significance import (
    FLOORS,
    MIN_CONTRIBUTORS,
    Cell,
    Significance,
    cell_of,
    compare,
    gap_test,
    is_descriptor,
    scorecard,
    underpowered_census,
)
from issuer_benchmark.metrics import METRICS
from tests.analysis_helpers import DATE, one_group, results_frame

DESCRIPTORS = [m for m, d in METRICS.items() if d.higher_is_better is None]
DIRECTIONAL = [m for m, d in METRICS.items() if d.higher_is_better is not None]
VERDICTS = {c.name for c in Cell} | {Significance.SIGNIFICANT.name, "NOT_SIGNIFICANT"}


def test_the_dictionary_declares_descriptors_and_is_descriptor_reads_them() -> None:
    assert {"total_assets", "card_loans", "card_share_of_loans"} <= set(DESCRIPTORS)
    assert all(is_descriptor(m) for m in DESCRIPTORS)
    assert not any(is_descriptor(m) for m in DIRECTIONAL)
    assert not is_descriptor("not_a_dictionary_metric")  # undeclared: gated


def _far_out_panel(metrics: list[str]) -> tuple[pd.DataFrame, pd.Series, int]:
    """One institution 50 IQRs above 200 peers on every metric: a gated metric would be
    SIGNIFICANT_AND_LARGE at every floor."""
    rng = np.random.default_rng(11)
    target, peers = 10_000, list(range(1, 201))
    frames = []
    for m in metrics:
        vals = rng.normal(1.0, 0.1, len(peers))
        own = float(np.median(vals)) + 50 * float(np.subtract(*np.quantile(vals, [0.75, 0.25])))
        frames.append(results_frame({target: own, **dict(zip(peers, vals, strict=True))}, m))
    return pd.concat(frames, ignore_index=True), one_group([target, *peers]), target


def test_no_descriptor_produces_a_verdict_on_synthetic_data() -> None:
    results, groups, target = _far_out_panel(DESCRIPTORS + ["return_on_assets"])
    card = scorecard(
        results,
        groups,
        target,
        DATE,
        DESCRIPTORS + ["return_on_assets"],
        seed=3,
        family=("return_on_assets",),
    )
    card = card.set_index("metric")
    gate_cols = ["significance_raw", "significance_bh"] + [
        f"cell_{k}_{f:g}" for f in FLOORS for k in ("raw", "bh")
    ]
    for m in DESCRIPTORS:
        row = card.loc[m]
        # Visible, not omitted: the row is there and every gate column says DESCRIPTOR.
        assert (row[gate_cols] == "DESCRIPTOR").all(), m
        assert not set(row[gate_cols]) & VERDICTS, m
        # Reported descriptively.
        assert row["quartile"] == 4 and row["rank"] == 1.0 and pd.notna(row["peer_median"])
        for col in ("gap", "standardized_gap", "p_value", "p_adjusted", "ci_low"):
            assert pd.isna(row.get(col, np.nan)), (m, col)
    # The control: the same distance on a directional metric is material.
    assert card.at["return_on_assets", "cell_bh_0.5"] == "SIGNIFICANT_AND_LARGE"


def test_a_descriptor_result_has_no_cell_and_is_outside_bh_and_the_census() -> None:
    results, groups, target = _far_out_panel(["total_assets"])
    r = gap_test(results, groups, target, "total_assets", DATE, seed=1)
    assert not isinstance(r, str)
    assert r.significance is Significance.DESCRIPTOR and not r.gated
    assert r.gap is None and r.standardized_gap is None and r.interval is None
    with pytest.raises(ValueError, match="not gated"):
        r.cell()
    with pytest.raises(ValueError, match="not gated"):
        cell_of(Significance.DESCRIPTOR, 3.0, 0.5)
    # Few peers: a descriptor is still a descriptor, never UNDERPOWERED.
    few = results_frame({target: 9.0, **dict.fromkeys(range(1, 6), 1.0)}, "total_assets")
    r_few = gap_test(few, one_group([target, *range(1, 6)]), target, "total_assets", DATE, seed=1)
    assert not isinstance(r_few, str) and r_few.significance is Significance.DESCRIPTOR
    census = underpowered_census(few, one_group([target, *range(1, 6)]), DATE)
    assert not census["gated"].any() and not census["underpowered"].any()
    assert MIN_CONTRIBUTORS > 5


def test_descriptors_are_not_gated_against_knn_peers_either() -> None:
    results, groups, target = _far_out_panel(["card_loans"])
    peers = groups.index.drop(target)[:MIN_CONTRIBUTORS]
    r = compare(results, target, "card_loans", DATE, peers, seed=2, peer_set="knn")
    assert not isinstance(r, str) and r.significance is Significance.DESCRIPTOR
