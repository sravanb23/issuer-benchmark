"""M6: quartile position within the peer group."""

from __future__ import annotations

import numpy as np
import pytest

from issuer_benchmark.analysis.bootstrap import rng_for
from issuer_benchmark.analysis.quartiles import percentile_rank, quartile_of, quartile_position


def test_mid_rank_with_ties() -> None:
    peers = np.array([1.0, 2.0, 2.0, 3.0])
    assert percentile_rank(0.5, peers) == 0.0
    assert percentile_rank(2.0, peers) == pytest.approx((1 + 0.5 * 2) / 4)
    assert percentile_rank(9.0, peers) == 1.0


@pytest.mark.parametrize(
    ("rank", "q"), [(0.0, 1), (0.24, 1), (0.25, 2), (0.5, 3), (0.74, 3), (0.75, 4), (1.0, 4)]
)
def test_quartile_boundaries(rank: float, q: int) -> None:
    assert quartile_of(rank) == q


def test_position_carries_a_deterministic_interval_around_the_rank() -> None:
    peers = np.random.default_rng(1).normal(0, 1, 120)
    a = quartile_position(0.8, peers, rng_for(5, 1, "m"))
    b = quartile_position(0.8, peers, rng_for(5, 1, "m"))
    assert a == b and a.peers == 120 and a.quartile == quartile_of(a.rank)
    assert a.rank_interval[0] <= a.rank <= a.rank_interval[1]
    assert 0.0 <= a.rank_interval[0] < a.rank_interval[1] <= 1.0
