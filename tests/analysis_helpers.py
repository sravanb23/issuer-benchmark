"""Shared builders for the M6 tests: metric-results frames with known peer distributions."""

from __future__ import annotations

import numpy as np
import pandas as pd

DATE = pd.Timestamp("2025-12-31")


def results_frame(
    values: dict[int, float | None],
    metric: str = "m",
    date: pd.Timestamp = DATE,
    reasons: dict[int, str] | None = None,
) -> pd.DataFrame:
    """Rows shaped like MetricResults.frame for one metric and date."""
    reasons = reasons or {}
    ids = list(values)
    vals = [values[i] for i in ids]
    return pd.DataFrame(
        {
            "rssd_id": np.array(ids, dtype="int64"),
            "report_date": date,
            "metric": metric,
            "value": pd.array(vals, dtype="Float64"),
            "null_reason": pd.array(
                [
                    reasons.get(i, "ABSENT" if v is None else None)
                    for i, v in zip(ids, vals, strict=False)
                ],
                dtype="string",
            ),
        }
    )


def one_group(ids: list[int], group: int = 0) -> pd.Series:
    return pd.Series(group, index=pd.Index(ids, name="rssd_id"))


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half
