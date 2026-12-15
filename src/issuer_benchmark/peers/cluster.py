"""Deterministic k-medoids peer groups.

Why k-medoids: every cluster centre is a real institution (the medoid), so a peer group can
be explained as "banks like this one". k-means centres are averages that no bank is.

Algorithm (PAM on a precomputed Euclidean distance matrix of standardized features):

1. ``n_init`` starts, each seeded k-medoids++ (first medoid uniform, then each next one
   drawn with probability proportional to squared distance to the nearest medoid), from a
   ``numpy.random.Generator`` built from ``seed``;
2. alternate refinement (assign each bank to its nearest medoid; move each medoid to the
   member minimizing total within-cluster distance) until nothing changes;
3. PAM swap passes: make the single medoid/non-medoid swap that most reduces total cost,
   until no swap reduces it;
4. keep the start with the lowest total cost (ties: lexicographically smallest medoid set).

Labels are canonical: clusters are numbered by their medoid's RSSD ID in ascending order,
so the same solution always has the same labels whatever the seed.

Choosing k: ``cluster_peers`` selects the k with the highest mean silhouette over the range
given (ties: the smaller k). That was M5's rule. M5.1 replaced it: on these features the mean
silhouette is flat (0.19-0.27 at every k from 2 to 30), so it only picks the least-bad k. The
project's rule is now ``peers.validate.cluster_at_ubpr_granularity``: k equals the number of
UBPR peer groups among the clustered banks (see docs/methodology.md).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from issuer_benchmark.peers.features import FeatureSet, Scaler, standardize

__all__ = [
    "K_RANGE",
    "KMedoidsResult",
    "PeerGroups",
    "cluster_peers",
    "kmedoids",
    "pairwise_distances",
    "silhouette",
]

K_RANGE: tuple[int, ...] = tuple(range(2, 21))  # fixed before any result was seen
N_INIT = 4


@dataclass(frozen=True)
class KMedoidsResult:
    labels: np.ndarray  # cluster number per row, 0..k-1, canonical order
    medoids: np.ndarray  # row index of each cluster's medoid, by cluster number
    cost: float  # sum of distances to the assigned medoid


def pairwise_distances(z: np.ndarray) -> np.ndarray:
    """Euclidean distance matrix (float64), exactly symmetric with a zero diagonal."""
    sq = (z * z).sum(axis=1)
    d2 = sq[:, None] + sq[None, :] - 2.0 * (z @ z.T)
    np.maximum(d2, 0.0, out=d2)
    d = np.sqrt(d2)
    d = (d + d.T) / 2.0
    np.fill_diagonal(d, 0.0)
    return d


def _plusplus(d: np.ndarray, k: int, rng: np.random.Generator) -> np.ndarray:
    n = d.shape[0]
    medoids = [int(rng.integers(n))]
    nearest = d[:, medoids[0]].copy()
    for _ in range(1, k):
        w = nearest**2
        total = w.sum()
        nxt = int(rng.choice(n, p=w / total)) if total > 0 else int(rng.integers(n))
        medoids.append(nxt)
        nearest = np.minimum(nearest, d[:, nxt])
    return np.array(medoids)


def _alternate(d: np.ndarray, medoids: np.ndarray, max_iter: int = 100) -> np.ndarray:
    for _ in range(max_iter):
        labels = np.argmin(d[:, medoids], axis=1)
        new = medoids.copy()
        for j in range(len(medoids)):
            members = np.flatnonzero(labels == j)
            if members.size:
                new[j] = members[np.argmin(d[np.ix_(members, members)].sum(axis=1))]
        if np.array_equal(np.sort(new), np.sort(medoids)):
            return new
        medoids = new
    return medoids


def _nearest_two(d: np.ndarray, medoids: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    dm = d[:, medoids]
    if len(medoids) == 1:
        return np.zeros(d.shape[0], dtype=np.int64), dm[:, 0].copy(), np.full(d.shape[0], np.inf)
    part = np.argpartition(dm, 1, axis=1)[:, :2]
    rows = np.arange(d.shape[0])
    first = dm[rows, part[:, 0]] <= dm[rows, part[:, 1]]
    nearest = np.where(first, part[:, 0], part[:, 1])
    second = np.where(first, part[:, 1], part[:, 0])
    return nearest, dm[rows, nearest], dm[rows, second]


def _swap(d: np.ndarray, medoids: np.ndarray, max_pass: int = 200) -> np.ndarray:
    """FasterPAM eager swap passes (Schubert & Rousseeuw, 2021): for each non-medoid
    candidate, the change in total cost of swapping it with every medoid is computed at
    once in O(n); the best improving swap for that candidate is made immediately. Passes
    repeat until a full pass over all candidates makes no swap."""
    medoids = medoids.copy()
    n, k = d.shape[0], len(medoids)
    nearest, d1, d2 = _nearest_two(d, medoids)
    removal = np.bincount(nearest, weights=d2 - d1, minlength=k)
    for _ in range(max_pass):
        swapped = False
        is_medoid = np.zeros(n, dtype=bool)
        is_medoid[medoids] = True
        for c in range(n):
            if is_medoid[c]:
                continue
            dc = d[:, c]
            closer = dc < d1
            w = np.where(closer, d1 - d2, np.where(dc < d2, dc - d2, 0.0))
            delta = removal + np.bincount(nearest, weights=w, minlength=k)
            gain_shared = np.minimum(dc - d1, 0.0).sum()
            m = int(np.argmin(delta))
            if delta[m] + gain_shared < -1e-9:
                is_medoid[medoids[m]] = False
                medoids[m] = c
                is_medoid[c] = True
                nearest, d1, d2 = _nearest_two(d, medoids)
                removal = np.bincount(nearest, weights=d2 - d1, minlength=k)
                swapped = True
        if not swapped:
            return medoids
    return medoids


def _canonical(d: np.ndarray, medoids: np.ndarray, ids: np.ndarray) -> KMedoidsResult:
    medoids = medoids[np.argsort(ids[medoids], kind="stable")]
    labels = np.argmin(d[:, medoids], axis=1)
    cost = float(d[np.arange(d.shape[0]), medoids[labels]].sum())
    return KMedoidsResult(labels=labels, medoids=medoids, cost=cost)


def kmedoids(
    d: np.ndarray, k: int, seed: int, *, ids: np.ndarray | None = None, n_init: int = N_INIT
) -> KMedoidsResult:
    """PAM k-medoids on distance matrix ``d``; deterministic for a given ``seed``."""
    n = d.shape[0]
    if not 1 <= k <= n:
        raise ValueError(f"k must be in [1, {n}]")
    ids = np.arange(n) if ids is None else np.asarray(ids)
    rng = np.random.default_rng(seed)
    best: KMedoidsResult | None = None
    for _ in range(n_init):
        med = _swap(d, _alternate(d, _plusplus(d, k, rng)))
        res = _canonical(d, med, ids)
        if (
            best is None
            or res.cost < best.cost - 1e-9
            or (
                abs(res.cost - best.cost) <= 1e-9
                and tuple(ids[res.medoids]) < tuple(ids[best.medoids])
            )
        ):
            best = res
    assert best is not None
    if len(np.unique(best.labels)) != k:
        raise RuntimeError("k-medoids produced an empty cluster")
    return best


def silhouette(d: np.ndarray, labels: np.ndarray) -> float:
    """Mean silhouette width; a singleton cluster's members score 0 (Rousseeuw 1987)."""
    k = int(labels.max()) + 1
    onehot = np.zeros((len(labels), k))
    onehot[np.arange(len(labels)), labels] = 1.0
    sizes = onehot.sum(axis=0)
    sums = d @ onehot  # distance from each row to every member of each cluster
    own = sizes[labels]
    with np.errstate(divide="ignore", invalid="ignore"):
        a = sums[np.arange(len(labels)), labels] / (own - 1)
        mean_other = sums / sizes
    mean_other[np.arange(len(labels)), labels] = np.inf
    b = mean_other.min(axis=1)
    s = np.where(own > 1, (b - a) / np.maximum(a, b), 0.0)
    return float(np.nanmean(s))


@dataclass(frozen=True)
class PeerGroups:
    k: int
    seed: int
    criterion: pd.Series  # mean silhouette by k, every k evaluated
    assignments: pd.DataFrame  # rssd_id, institution_name, cluster, is_medoid
    medoids: pd.DataFrame  # cluster, rssd_id, institution_name, size, + raw features
    scaler: Scaler
    excluded: pd.DataFrame
    cost: float


def cluster_peers(
    fs: FeatureSet,
    *,
    seed: int = 20261215,
    k_range: Sequence[int] = K_RANGE,
    n_init: int = N_INIT,
    standardize_features: bool = True,
) -> PeerGroups:
    """Select k by mean silhouette over ``k_range`` and return the k-medoids peer groups.

    ``standardize_features=False`` exists only so tests can show that scaling changes the
    result; the pipeline always standardizes.
    """
    ids = fs.features.index.to_numpy()
    if standardize_features:
        z, scaler = standardize(fs.features)
    else:
        z = fs.features.to_numpy(dtype="float64")
        scaler = Scaler(mean=fs.features.mean() * 0, std=fs.features.std(ddof=0) * 0 + 1)
    d = pairwise_distances(z)
    results = {k: kmedoids(d, k, seed, ids=ids, n_init=n_init) for k in k_range}
    criterion = pd.Series(
        {k: silhouette(d, r.labels) for k, r in results.items()}, name="silhouette"
    )
    values = criterion.to_numpy(dtype="float64")
    k = list(criterion.index)[int(np.argmax(values))]  # first (smallest) k on ties
    r = results[k]
    assignments = pd.DataFrame(
        {
            "rssd_id": ids,
            "institution_name": fs.names.reindex(ids).to_numpy(),
            "cluster": r.labels,
            "is_medoid": np.isin(np.arange(len(ids)), r.medoids),
        }
    )
    sizes = np.bincount(r.labels, minlength=k)
    medoids = pd.DataFrame(
        {
            "cluster": np.arange(k),
            "rssd_id": ids[r.medoids],
            "institution_name": fs.names.reindex(ids[r.medoids]).to_numpy(),
            "size": sizes,
        }
    ).join(fs.features.reindex(ids[r.medoids]).reset_index(drop=True))
    return PeerGroups(
        k=k,
        seed=seed,
        criterion=criterion,
        assignments=assignments,
        medoids=medoids,
        scaler=scaler,
        excluded=fs.excluded,
        cost=r.cost,
    )
