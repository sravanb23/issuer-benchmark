"""M7 step 0: the Benjamini-Hochberg family is declared in code, not whatever happens to be
computable or requested. The denominator m is the number of declared family members tested
for this institution; underpowered and null members are absent, never non-rejections."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.analysis.significance import (
    GATED_FAMILY,
    benjamini_hochberg,
    gap_test,
    is_descriptor,
    scorecard,
    scorecard_from,
)
from issuer_benchmark.metrics import METRICS
from tests.analysis_helpers import DATE, one_group, results_frame

TARGET, PEERS = 10_000, list(range(1, 101))


def test_the_declared_family_is_every_bank_level_directional_metric() -> None:
    expected = [
        m for m, d in METRICS.items() if d.higher_is_better is not None and d.source.name != "TCCP"
    ]
    assert list(GATED_FAMILY) == expected
    assert len(GATED_FAMILY) == 15
    assert not any(is_descriptor(m) for m in GATED_FAMILY)


def _panel() -> tuple[pd.DataFrame, pd.Series, tuple[str, ...]]:
    """Six declared metrics: three with a real gap, one with none, one underpowered (only 8
    peers report it) and one the institution itself does not report (null)."""
    rng = np.random.default_rng(21)
    frames = []
    for name, own in (("a", 1.2), ("b", 0.9), ("c", 0.6), ("flat", 0.0)):
        vals = rng.normal(0.0, 1.0, len(PEERS))
        frames.append(results_frame({TARGET: own, **dict(zip(PEERS, vals, strict=True))}, name))
    frames.append(results_frame({TARGET: 2.0, **dict.fromkeys(PEERS[:8], 0.0)}, "sparse"))
    frames.append(
        results_frame(
            {TARGET: None, **dict.fromkeys(PEERS, 1.0)}, "own_null", reasons={TARGET: "NOT_FILED"}
        )
    )
    family = ("a", "b", "c", "flat", "sparse", "own_null")
    return pd.concat(frames, ignore_index=True), one_group([TARGET, *PEERS]), family


def test_the_denominator_is_the_tested_members_of_the_declared_family() -> None:
    results, groups, family = _panel()
    card = scorecard(results, groups, TARGET, DATE, list(family), seed=5, family=family)
    tested = card["significance_raw"].isin(["SIGNIFICANT", "NOT_SIGNIFICANT"])
    # Underpowered and null members are absent from the set: m = 4, not 6.
    assert int(tested.sum()) == 4
    assert (card["bh_family_tested"] == 4).all()
    # The adjusted p-values are exactly BH over those 4 raw p-values, so m = 4.
    raw = card.loc[tested, "p_value"].to_numpy()
    np.testing.assert_allclose(card.loc[tested, "p_adjusted"], benjamini_hochberg(raw)[1])
    by = card.set_index("metric")
    assert by.at["sparse", "significance_bh"] == "UNDERPOWERED"
    assert by.at["own_null", "significance_bh"] == "NO_VALUE"
    assert pd.isna(by.at["sparse", "p_adjusted"]) and pd.isna(by.at["own_null", "p_adjusted"])


def test_requesting_fewer_rows_does_not_change_the_correction() -> None:
    results, groups, family = _panel()
    full = scorecard(results, groups, TARGET, DATE, list(family), seed=5, family=family)
    one = scorecard(results, groups, TARGET, DATE, ["b"], seed=5, family=family)
    assert one["metric"].tolist() == ["b"]
    assert one.at[0, "bh_family_tested"] == 4
    assert one.at[0, "p_adjusted"] == full.set_index("metric").at["b", "p_adjusted"]


def test_an_incomplete_or_widened_result_set_is_refused() -> None:
    results, groups, family = _panel()

    def run(metrics: tuple[str, ...]) -> list[tuple[str, object]]:
        return [(m, gap_test(results, groups, TARGET, m, DATE, seed=5)) for m in metrics]

    with pytest.raises(ValueError, match="not evaluated"):
        scorecard_from(run(family[:-1]), family=family)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="outside the declared family"):
        scorecard_from(run(family), family=family[1:])  # type: ignore[arg-type]  # "a" extra


def test_the_default_family_is_gated_family() -> None:
    results, groups, _ = _panel()
    with pytest.raises(ValueError, match="not evaluated"):
        scorecard_from([("a", gap_test(results, groups, TARGET, "a", DATE, seed=5))])
