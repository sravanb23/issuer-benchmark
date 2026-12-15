"""Bootstrap over peer institutions.

RESAMPLING AXIS: for one metric, one report date and one peer group, resample the peer
INSTITUTIONS (their values for that metric and date) with replacement. Never across report
dates, never across metrics, never within an institution.

Why: the question is how precisely the peer group's median is known given which banks
happen to be in it. The sampling unit is therefore the peer institution. Pooling report
dates or metrics would mix different distributions into one, and resampling within an
institution would invent variation that a single reported value does not have. Either gives
intervals that look reasonable and mean nothing.

Only institutions with a value enter: a peer whose value is null (not disclosed, a zero
denominator, ...) is not resampled and nothing is imputed. A NOT_APPLICABLE peer is not in
the universe at all. The counts behind every interval are carried with it (see
``analysis.significance``).

Intervals are equal-tailed percentile intervals ("inverted CDF" quantiles, so an interval
excludes a value exactly when the matching two-sided bootstrap p-value is below 1 - level)
from ``B`` resamples. ``B`` = 4,000 by default: enough
that the 2.5% and 97.5% quantiles each rest on 100 resamples, and that a bootstrap p-value
resolves steps of 1/4,000.
"""

from __future__ import annotations

import zlib

import numpy as np

__all__ = [
    "DEFAULT_RESAMPLES",
    "bootstrap_medians",
    "percentile_interval",
    "rng_for",
]

DEFAULT_RESAMPLES = 4000


def rng_for(seed: int, *keys: object) -> np.random.Generator:
    """A generator determined by ``seed`` and the keys (e.g. RSSD ID, metric, date), so each
    (institution, metric, date) test is reproducible and independent of the others and of
    the order in which tests are run."""
    words = [seed & 0xFFFFFFFF] + [zlib.crc32(str(k).encode()) for k in keys]
    return np.random.default_rng(np.random.SeedSequence(words))


def bootstrap_medians(
    peers: np.ndarray, rng: np.random.Generator, resamples: int = DEFAULT_RESAMPLES
) -> np.ndarray:
    """Median of each of ``resamples`` with-replacement resamples of the peer institutions.

    ``peers`` is one value per peer institution for a single metric and date, with no
    nulls: the axis is the institution, and nothing else is passed in.
    """
    values = np.asarray(peers, dtype="float64")
    if values.ndim != 1 or values.size == 0:
        raise ValueError("peers must be a non-empty 1-d array: one value per institution")
    if np.isnan(values).any():
        raise ValueError("peers contain nulls; non-contributors must be left out, not imputed")
    idx = rng.integers(0, values.size, size=(resamples, values.size))
    return np.median(values[idx], axis=1)


def percentile_interval(samples: np.ndarray, level: float = 0.95) -> tuple[float, float]:
    """Equal-tailed percentile interval of the bootstrap samples."""
    if not 0 < level < 1:
        raise ValueError("level must be in (0, 1)")
    tail = (1 - level) / 2
    lo, hi = np.quantile(samples, [tail, 1 - tail], method="inverted_cdf")
    return float(lo), float(hi)
