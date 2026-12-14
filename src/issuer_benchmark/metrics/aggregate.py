"""Aggregates over computed metrics, with coverage threaded through.

Every aggregate is an ``Aggregate``: the statistic and its ``Coverage`` travel together
and cannot be separated by this API. There is no ``.value`` attribute and no conversion
to ``float``; the only way to read the number is ``value, coverage = aggregate`` (or
``aggregate.unpack()``), which always hands over the coverage with it.

Coverage semantics, over the peer group's rows at the report date (three counts):
  contributing                metric is non-null
  eligible_not_contributing   metric is meaningful (eligible) but null: not disclosed,
                              threshold-gated, absent, zero denominator, not surveyed
  not_eligible                metric is NOT_APPLICABLE (the institution fails the metric's
                              eligibility condition, e.g. no card loans)
  eligible = contributing + eligible_not_contributing;  ratio = contributing / eligible
A null metric never contributes and is never filled. For a threshold-gated metric the
statistic is therefore taken over disclosers only, and the coverage says so honestly:
eligible counts every peer for whom the metric is meaningful, not just the disclosers,
and an ineligible peer is neither. A peer group with no eligible member has no ratio
(None), never 0%.
"""

from __future__ import annotations

from collections.abc import Collection, Hashable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import cast

import numpy as np
import pandas as pd

from issuer_benchmark.metrics.compute import MetricResults
from issuer_benchmark.metrics.dictionary import METRICS
from issuer_benchmark.metrics.disclosure import NullReason

__all__ = ["Aggregate", "Coverage", "Statistic", "aggregate_by_group", "peer_aggregate"]


class Statistic(Enum):
    MEDIAN = "median"
    MEAN = "mean"


@dataclass(frozen=True)
class Coverage:
    contributing: int
    eligible_not_contributing: int
    not_eligible: int

    def __post_init__(self) -> None:
        counts = (self.contributing, self.eligible_not_contributing, self.not_eligible)
        if any(not isinstance(c, int) or c < 0 for c in counts):
            raise ValueError("coverage counts must be non-negative integers")

    @property
    def eligible(self) -> int:
        return self.contributing + self.eligible_not_contributing

    @property
    def in_group(self) -> int:
        return self.eligible + self.not_eligible

    @property
    def ratio(self) -> float | None:
        return None if self.eligible == 0 else self.contributing / self.eligible


def _coverage(rows: pd.DataFrame) -> Coverage:
    contributing = int(rows["value"].notna().sum())
    not_eligible = int((rows["null_reason"] == NullReason.NOT_APPLICABLE.name).sum())
    return Coverage(
        contributing=contributing,
        eligible_not_contributing=len(rows) - contributing - not_eligible,
        not_eligible=not_eligible,
    )


_TOKEN = object()  # only this module can construct an Aggregate


class Aggregate:
    """A statistic over a metric, inseparable from its coverage."""

    __slots__ = ("_coverage", "_value", "metric", "report_date", "statistic")
    _value: float | None
    _coverage: Coverage
    metric: str
    statistic: Statistic
    report_date: pd.Timestamp

    def __init__(
        self,
        token: object,
        value: float | None,
        coverage: Coverage,
        *,
        metric: str,
        statistic: Statistic,
        report_date: pd.Timestamp,
    ) -> None:
        if token is not _TOKEN:
            raise TypeError("Aggregate is produced by issuer_benchmark.metrics.aggregate only")
        if not isinstance(coverage, Coverage):
            raise TypeError("an Aggregate requires a Coverage")
        if (value is None) != (coverage.contributing == 0):
            raise ValueError("value is null exactly when nothing contributed")
        if value is not None and not np.isfinite(value):
            raise ValueError("aggregate values must be finite")
        object.__setattr__(self, "_value", value)
        object.__setattr__(self, "_coverage", coverage)
        object.__setattr__(self, "metric", metric)
        object.__setattr__(self, "statistic", statistic)
        object.__setattr__(self, "report_date", report_date)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("Aggregate is immutable")

    def __iter__(self) -> Iterator[float | None | Coverage]:
        yield self._value
        yield self._coverage

    def unpack(self) -> tuple[float | None, Coverage]:
        return self._value, self._coverage

    @property
    def coverage(self) -> Coverage:
        return self._coverage

    def __float__(self) -> float:
        raise TypeError("an Aggregate is not a number; unpack it with its coverage")

    def __repr__(self) -> str:
        c = self._coverage
        return (
            f"Aggregate({self.metric} {self.statistic.value} @ {self.report_date.date()}: "
            f"{self._value!r}, coverage {c.contributing}/{c.eligible}, "
            f"not eligible {c.not_eligible})"
        )


def _statistic(values: np.ndarray, statistic: Statistic) -> float | None:
    if values.size == 0:
        return None
    return float(np.median(values) if statistic is Statistic.MEDIAN else np.mean(values))


def _rows(results: MetricResults, metric: str, report_date: pd.Timestamp) -> pd.DataFrame:
    if metric not in METRICS:
        raise KeyError(metric)
    f = results.for_metric(metric)
    return f[f["report_date"] == pd.Timestamp(report_date)]


def peer_aggregate(
    results: MetricResults,
    metric: str,
    peers: Collection[int],
    report_date: pd.Timestamp,
    statistic: Statistic = Statistic.MEDIAN,
) -> Aggregate:
    """The statistic of ``metric`` over ``peers`` at ``report_date``, with coverage.

    Every peer must have a row at ``report_date``; a peer absent from the results is an
    error, not silently dropped from the eligible count.
    """
    rows = _rows(results, metric, report_date)
    rows = rows[rows["rssd_id"].isin(peers)]
    missing = set(peers) - set(rows["rssd_id"])
    if missing:
        raise KeyError(f"peers without a row at {report_date}: {sorted(missing)[:5]}")
    contributing = rows["value"].dropna().to_numpy(dtype="float64")
    return Aggregate(
        _TOKEN,
        _statistic(contributing, statistic),
        _coverage(rows),
        metric=metric,
        statistic=statistic,
        report_date=pd.Timestamp(report_date),
    )


def aggregate_by_group(
    results: MetricResults,
    metric: str,
    groups: Mapping[int, Hashable],
    statistic: Statistic = Statistic.MEDIAN,
) -> dict[tuple[Hashable, pd.Timestamp], Aggregate]:
    """The statistic of ``metric`` for every (group, report date), with coverage.

    ``groups`` maps RSSD ID to a group label; institutions not in it are not aggregated.
    """
    f = results.for_metric(metric)
    f = f[f["rssd_id"].isin(groups.keys())]
    out: dict[tuple[Hashable, pd.Timestamp], Aggregate] = {}
    labels = f["rssd_id"].map(groups)
    for (label, raw_date), rows in f.groupby([labels, "report_date"], sort=True):
        date = pd.Timestamp(cast("datetime", raw_date))
        contributing = rows["value"].dropna().to_numpy(dtype="float64")
        out[(label, date)] = Aggregate(
            _TOKEN,
            _statistic(contributing, statistic),
            _coverage(rows),
            metric=metric,
            statistic=statistic,
            report_date=date,
        )
    return out
