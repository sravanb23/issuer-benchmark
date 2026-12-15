"""M5 acceptance: deterministic k-medoids peer groups (features, clustering, stability)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.peers.cluster import (
    K_RANGE,
    cluster_peers,
    kmedoids,
    pairwise_distances,
    silhouette,
)
from issuer_benchmark.peers.features import FEATURES, FeatureSet, build_features, standardize
from issuer_benchmark.peers.validate import adjusted_rand_index
from tests.synthetic import GeneratorConfig, generate

# Stated rates (fixed before running these tests).
RECOVERY_ARI = 0.95  # injected group structure must be recovered at ARI >= 0.95
SEED_TOLERANCE_ARI = 0.95  # any other seed must agree with the default at ARI >= 0.95


def _injected(n_per: int = 120, seed: int = 0) -> tuple[FeatureSet, np.ndarray]:
    """Four groups that differ in scale, funding and concentration, in raw feature units."""
    rng = np.random.default_rng(seed)
    centres = [  # log assets, deposits/assets, card share, loans/assets
        (11.0, 0.85, 0.002, 0.70),
        (14.0, 0.80, 0.003, 0.65),
        (12.5, 0.60, 0.750, 0.85),
        (11.5, 0.88, 0.001, 0.25),
    ]
    spread = (0.4, 0.03, 0.02, 0.04)
    rows, truth = [], []
    for g, c in enumerate(centres):
        rows.append(rng.normal(c, spread, size=(n_per, 4)))
        truth += [g] * n_per
    x = np.vstack(rows)
    ids = np.arange(1, len(x) + 1) * 7
    frame = pd.DataFrame(x, columns=list(FEATURES), index=pd.Index(ids, name="rssd_id"))
    names = pd.Series([f"Bank {i}" for i in ids], index=frame.index)
    empty = pd.DataFrame(columns=["rssd_id", "institution_name", "missing_features"])
    return FeatureSet(frame, names, empty, pd.Timestamp("2025-12-31")), np.array(truth)


@pytest.fixture(scope="module")
def injected() -> tuple[FeatureSet, np.ndarray]:
    return _injected()


@pytest.fixture(scope="module")
def peers(injected):  # noqa: ANN001, ANN201
    fs, _ = injected
    return cluster_peers(fs, seed=11)


# 1 --------------------------------------------------------------------------------------
def test_deterministic_under_a_fixed_seed(injected) -> None:  # noqa: ANN001
    fs, _ = injected
    a = cluster_peers(fs, seed=11, k_range=(2, 3, 4, 5, 6))
    b = cluster_peers(fs, seed=11, k_range=(2, 3, 4, 5, 6))
    pd.testing.assert_frame_equal(a.assignments, b.assignments)
    pd.testing.assert_series_equal(a.criterion, b.criterion)
    assert a.k == b.k and a.cost == b.cost


# 2 and 3 --------------------------------------------------------------------------------
def test_every_bank_lands_in_exactly_one_nonempty_cluster(peers, injected) -> None:  # noqa: ANN001
    fs, _ = injected
    a = peers.assignments
    assert len(a) == len(fs.features) and a["rssd_id"].is_unique
    assert set(a["cluster"]) == set(range(peers.k))
    sizes = a["cluster"].value_counts().sort_index()
    assert (sizes > 0).all() and sizes.sum() == len(a)
    assert peers.medoids["size"].tolist() == sizes.tolist()
    assert a["is_medoid"].sum() == peers.k
    medoid_ids = set(peers.medoids["rssd_id"])
    assert set(a.loc[a["is_medoid"], "rssd_id"]) == medoid_ids  # medoids are real banks
    assert peers.medoids["institution_name"].str.startswith("Bank ").all()


def test_excluded_banks_are_counted_and_their_missing_feature_named() -> None:
    panel, _ = generate(3, GeneratorConfig(n_institutions=300, n_quarters=4, burn_in_quarters=4))
    bank = panel.bank_quarters
    bank = bank[bank["report_date"] == bank["report_date"].max()].copy()
    victim = bank.index[0]
    bank.loc[victim, ["cr_total_loans_and_leases", "cr_card_loans"]] = 0  # a bank with no loans
    fs = build_features(bank)
    assert len(fs.features) + len(fs.excluded) == len(bank)
    row = fs.excluded.set_index("rssd_id").loc[bank.at[victim, "rssd_id"]]
    assert row["missing_features"] == "card_share_of_loans"
    assert not fs.features.isna().any().any()  # nothing imputed


# 5 --------------------------------------------------------------------------------------
def test_injected_group_structure_is_recovered(peers, injected) -> None:  # noqa: ANN001
    _, truth = injected
    assert peers.k == 4  # the silhouette picks the injected number of groups
    ari = adjusted_rand_index(peers.assignments["cluster"].to_numpy(), truth)
    assert ari >= RECOVERY_ARI, ari


# 6 --------------------------------------------------------------------------------------
def test_changing_the_seed_does_not_change_membership_beyond_tolerance(peers, injected) -> None:  # noqa: ANN001
    fs, _ = injected
    z, _ = standardize(fs.features)
    d = pairwise_distances(z)
    base = peers.assignments["cluster"].to_numpy()
    for seed in (1, 2, 3, 4, 5):
        other = kmedoids(d, peers.k, seed, ids=fs.features.index.to_numpy()).labels
        assert adjusted_rand_index(base, other) >= SEED_TOLERANCE_ARI, seed


# 7 --------------------------------------------------------------------------------------
def test_features_are_standardized_and_scaling_changes_the_result(peers, injected) -> None:  # noqa: ANN001
    fs, truth = injected
    np.testing.assert_allclose(peers.scaler.mean, fs.features.mean())
    np.testing.assert_allclose(peers.scaler.std, fs.features.std(ddof=0))
    z = peers.scaler.transform(fs.features)
    np.testing.assert_allclose(z.mean(axis=0), 0, atol=1e-12)
    np.testing.assert_allclose(z.std(axis=0), 1, atol=1e-12)
    raw = cluster_peers(fs, seed=11, k_range=(4,), standardize_features=False)
    scaled = cluster_peers(fs, seed=11, k_range=(4,))
    raw_ari = adjusted_rand_index(raw.assignments["cluster"].to_numpy(), truth)
    scaled_ari = adjusted_rand_index(scaled.assignments["cluster"].to_numpy(), truth)
    # Unscaled, log assets (spread ~1.2) swamps the ratios (spread ~0.02-0.3): the card
    # specialists and the low-loan group are no longer separated.
    assert not np.array_equal(raw.assignments["cluster"], scaled.assignments["cluster"])
    assert scaled_ari > raw_ari


def test_constant_feature_cannot_be_standardized() -> None:
    frame = pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": [5.0, 5.0, 5.0]})
    with pytest.raises(ValueError, match="constant"):
        standardize(frame)


# criterion ------------------------------------------------------------------------------
def test_criterion_is_reported_for_every_k_in_the_range(injected) -> None:  # noqa: ANN001
    fs, _ = injected
    pg = cluster_peers(fs, seed=11)
    assert list(pg.criterion.index) == list(K_RANGE)
    assert pg.criterion.notna().all()
    assert pg.k == pg.criterion.idxmax()
    assert K_RANGE[0] == 2 and K_RANGE[-1] == 20


def test_silhouette_matches_a_hand_computed_case() -> None:
    x = np.array([[0.0], [1.0], [10.0], [11.0]])
    d = pairwise_distances(x)
    # a = 1 for every point. Points 0 and 3: b = mean(10, 11) = 10.5, s = 9.5 / 10.5.
    # Points 1 and 2: b = mean(9, 10) = 9.5, s = 8.5 / 9.5.
    expected = (2 * 9.5 / 10.5 + 2 * 8.5 / 9.5) / 4
    assert silhouette(d, np.array([0, 0, 1, 1])) == pytest.approx(expected)


def test_kmedoids_medoids_are_members_and_cost_is_consistent() -> None:
    rng = np.random.default_rng(5)
    x = rng.normal(size=(60, 3))
    d = pairwise_distances(x)
    r = kmedoids(d, 4, 0)
    assert set(r.labels[r.medoids]) == set(range(4))  # each medoid is in its own cluster
    assert r.cost == pytest.approx(d[np.arange(60), r.medoids[r.labels]].sum())
