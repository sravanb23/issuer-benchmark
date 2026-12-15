"""Nearest-neighbour peer sets: a second peer definition, for institutions whose cluster is
too small to test.

The medoid cluster stays the primary peer group: "your peers are these banks", explained by
a real medoid. Where a cluster holds fewer than ``MIN_CONTRIBUTORS`` contributing peers,
nothing can be tested against it. The kNN peer set is defined in the SAME standardized
feature space (``peers.features``, z-scored over all included banks): for one institution
and one metric, the ``MIN_CONTRIBUTORS`` nearest other institutions that have a value for
that metric, nearest first (ties broken by RSSD ID, so the set is deterministic).

Reaching past the cluster boundary has a cost: the 20th nearest bank may be much less
similar than the 5th. Every kNN peer set therefore carries the distance of each member, and
how many nearer banks were skipped for lacking a value. Results against the two peer
definitions are always reported side by side; one is never silently put in place of the
other.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from issuer_benchmark.analysis.significance import MIN_CONTRIBUTORS
from issuer_benchmark.metrics.aggregate import Coverage
from issuer_benchmark.peers.features import FeatureSet, standardize
from issuer_benchmark.schema.keys import parse_report_date

__all__ = ["KnnPeerSet", "KnnSpace"]


@dataclass(frozen=True)
class KnnPeerSet:
    rssd_id: int
    metric: str
    peer_ids: pd.Index  # nearest contributing banks, nearest first
    distances: np.ndarray  # standardized-feature distance of each, same order
    scanned: int  # how many nearest banks were examined to find them
    coverage: Coverage  # contributing = len(peer_ids); the rest were skipped

    @property
    def testable(self) -> bool:
        return len(self.peer_ids) >= MIN_CONTRIBUTORS


class KnnSpace:
    """Distances from one institution to every other included bank, in the standardized
    feature space used for the medoid clusters."""

    def __init__(self, fs: FeatureSet) -> None:
        z, self.scaler = standardize(fs.features)
        self.ids = fs.features.index.to_numpy()
        self._z = z
        self._pos = {int(r): i for i, r in enumerate(self.ids)}

    def ordered_neighbours(self, rssd_id: int) -> tuple[np.ndarray, np.ndarray]:
        """All other included banks, nearest first (ties: lower RSSD ID first)."""
        if rssd_id not in self._pos:
            raise KeyError(f"{rssd_id} is not in the feature space (excluded or unknown)")
        i = self._pos[rssd_id]
        d = np.sqrt(((self._z - self._z[i]) ** 2).sum(axis=1))
        order = np.lexsort((self.ids, d))
        order = order[order != i]
        return self.ids[order], d[order]

    def peers(
        self,
        results: pd.DataFrame,
        rssd_id: int,
        metric: str,
        report_date: object,
        n: int = MIN_CONTRIBUTORS,
    ) -> KnnPeerSet:
        """The ``n`` nearest banks with a value for the metric on the date."""
        if n < MIN_CONTRIBUTORS:
            raise ValueError(f"a kNN peer set needs at least {MIN_CONTRIBUTORS} banks")
        date = parse_report_date(report_date)
        rows = results[(results["metric"] == metric) & (results["report_date"] == date)]
        rows = rows.set_index("rssd_id")
        ids, dist = self.ordered_neighbours(rssd_id)
        rows = rows.reindex(ids)
        has = rows["value"].notna().to_numpy()
        not_eligible = (rows["null_reason"].astype("object") == "NOT_APPLICABLE").to_numpy()
        take = np.flatnonzero(has)[:n]
        scanned = int(take[-1]) + 1 if take.size else len(ids)
        skipped = np.zeros(len(ids), dtype=bool)
        skipped[:scanned] = ~has[:scanned]
        coverage = Coverage(
            contributing=int(take.size),
            eligible_not_contributing=int((skipped & ~not_eligible).sum()),
            not_eligible=int((skipped & not_eligible).sum()),
        )
        return KnnPeerSet(
            rssd_id=rssd_id,
            metric=metric,
            peer_ids=pd.Index(ids[take], name="rssd_id"),
            distances=dist[take],
            scanned=scanned,
            coverage=coverage,
        )
