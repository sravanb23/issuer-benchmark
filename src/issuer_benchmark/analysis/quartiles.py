"""Quartile position of an institution within its peer group.

The peer group for an institution is the other members of its cluster with a value for the
metric on the date (the institution itself is never its own peer). Position is the
mid-rank percentile: the share of peers below the institution's value plus half the share
tied with it, in [0, 1]. Quartile 1 is the bottom quarter, 4 the top. Whether a high value
is good depends on the metric (``Metric.higher_is_better``); position is reported as is.

The interval around the position comes from the same institution-axis bootstrap as the
gate (``analysis.bootstrap``): each resample redraws the peer institutions.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from issuer_benchmark.analysis.bootstrap import (
    DEFAULT_RESAMPLES,
    percentile_interval,
)

__all__ = ["QuartilePosition", "percentile_rank", "quartile_of", "quartile_position"]


def percentile_rank(value: float, peers: np.ndarray) -> float:
    """Mid-rank percentile of ``value`` among ``peers`` (share below + half share tied)."""
    p = np.asarray(peers, dtype="float64")
    if p.size == 0:
        raise ValueError("no peers")
    return float(((p < value).sum() + 0.5 * (p == value).sum()) / p.size)


def quartile_of(rank: float) -> int:
    """1-4 from a percentile rank; a rank of exactly 0.25, 0.5 or 0.75 goes to the upper
    quartile, and 1.0 to quartile 4."""
    return min(4, int(np.floor(rank * 4)) + 1)


@dataclass(frozen=True)
class QuartilePosition:
    rank: float
    quartile: int
    rank_interval: tuple[float, float]  # 95% bootstrap interval of the rank
    peers: int


def quartile_position(
    value: float,
    peers: np.ndarray,
    rng: np.random.Generator,
    resamples: int = DEFAULT_RESAMPLES,
    level: float = 0.95,
) -> QuartilePosition:
    p = np.asarray(peers, dtype="float64")
    rank = percentile_rank(value, p)
    idx = rng.integers(0, p.size, size=(resamples, p.size))
    draws = p[idx]
    ranks = ((draws < value).sum(axis=1) + 0.5 * (draws == value).sum(axis=1)) / p.size
    return QuartilePosition(
        rank=rank,
        quartile=quartile_of(rank),
        rank_interval=percentile_interval(ranks, level),
        peers=int(p.size),
    )
