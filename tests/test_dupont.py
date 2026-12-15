"""M7: the DuPont waterfall is exact arithmetic over dictionary metrics."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.analysis.dupont import (
    COMPONENTS,
    OUTCOME,
    TERMS,
    TOLERANCE,
    check_identity,
    dupont_gap,
    dupont_table,
)
from issuer_benchmark.metrics import METRICS
from tests.analysis_helpers import DATE, results_frame

KEYS = (OUTCOME, *(m for _, m, _ in COMPONENTS))


def _synthetic(n: int = 300, seed: int = 0) -> pd.DataFrame:
    """Realistic magnitudes (ratios of average assets) with some nulls in every metric."""
    rng = np.random.default_rng(seed)
    ids = list(range(1, n + 1))
    rev = rng.normal(0.045, 0.01, n)
    nie = rng.normal(0.030, 0.008, n)
    prov = np.abs(rng.normal(0.003, 0.004, n))
    roa = rev - nie - prov - rng.normal(0.0025, 0.001, n)  # minus taxes and the like
    frames = []
    for key, vals in zip(KEYS, (roa, rev, nie, prov), strict=True):
        v: dict[int, float | None] = {i: float(x) for i, x in zip(ids, vals, strict=True)}
        for i in rng.choice(ids, 6, replace=False):
            v[int(i)] = None
        frames.append(results_frame(v, key))
    return pd.concat(frames, ignore_index=True)


def test_components_are_dictionary_metrics_over_average_assets() -> None:
    for key in KEYS:
        assert key in METRICS and METRICS[key].formula.endswith("/ cr_avg_total_assets")
    assert [s for _, _, s in COMPONENTS] == [1, -1, -1]


# 1 --------------------------------------------------------------------------------------
def test_components_sum_to_roa_on_every_synthetic_row() -> None:
    t = dupont_table(_synthetic(), DATE)
    rows = t[t["complete"]]
    assert len(rows) >= 270  # at most 24 rows lose a term
    err = (rows[list(TERMS)].sum(axis=1) - rows["roa"]).abs()
    assert (err <= TOLERANCE).all()
    # The terms are the metrics themselves, signed: nothing recomputed.
    r = _synthetic().pivot(index="rssd_id", columns="metric", values="value").astype(float)
    np.testing.assert_array_equal(rows["revenue_yield"], r.loc[rows.index, "total_revenue_yield"])
    np.testing.assert_array_equal(
        rows["noninterest_expense"], -r.loc[rows.index, "noninterest_expense_to_avg_assets"]
    )
    np.testing.assert_array_equal(rows["provision"], -r.loc[rows.index, "provision_to_avg_assets"])


def test_an_incomplete_row_has_no_terms_and_says_why() -> None:
    t = dupont_table(_synthetic(), DATE)
    bad = t[~t["complete"]]
    assert len(bad) > 0 and bad[list(TERMS)].isna().all().all()
    assert bad["null_reason"].str.contains(":").all()


def test_check_identity_catches_a_wrong_sign() -> None:
    t = dupont_table(_synthetic(), DATE)
    broken = t.copy()
    broken["provision"] = -broken["provision"]  # read with the wrong sign
    with pytest.raises(AssertionError, match="miss ROA"):
        check_identity(broken)


# 2 --------------------------------------------------------------------------------------
def test_gap_contributions_sum_to_the_raw_roa_gap() -> None:
    t = dupont_table(_synthetic(), DATE)
    complete = t.index[t["complete"]]
    target, peers = int(complete[0]), t.index.drop(complete[0])  # incomplete peers included
    g = dupont_gap(t, target, peers)
    assert g.peers_excluded == int((~t.loc[peers, "complete"]).sum()) > 0
    assert g.gap == pytest.approx(t.at[target, "roa"] - t.loc[complete[1:], "roa"].mean())
    assert abs(g.contributions["contribution"].sum() - g.gap) <= TOLERANCE
    # Asset weighting moves the peer mean but keeps the identity exact.
    w = pd.Series(np.random.default_rng(1).lognormal(0, 2, len(t)), index=t.index)
    gw = dupont_gap(t, target, peers, weights=w)
    assert gw.peer_roa != pytest.approx(g.peer_roa)
    assert abs(gw.contributions["contribution"].sum() - gw.gap) <= TOLERANCE


def test_gap_refuses_self_peering_and_incomplete_institutions() -> None:
    t = dupont_table(_synthetic(), DATE)
    with pytest.raises(ValueError, match="own peer"):
        dupont_gap(t, int(t.index[0]), t.index)
    bad = int(t.index[~t["complete"]][0])
    with pytest.raises(ValueError, match="no complete"):
        dupont_gap(t, bad, t.index.drop(bad))


# 1 and 2 on the real quarter (local only: the raw files are not committed) ----------------
RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
REAL_DATE = "2025-12-31"


def _cached() -> bool:
    from issuer_benchmark.sources.base import Cache

    return all(Cache(RAW).latest(s, REAL_DATE) for s in ("call_report", "ubpr"))


@pytest.mark.skipif(not _cached(), reason="2025-12-31 Call Report and UBPR not cached")
def test_identity_on_every_real_row_and_real_gaps() -> None:
    from issuer_benchmark.metrics.compute import compute_metrics
    from issuer_benchmark.sources import assemble_bank_quarters
    from issuer_benchmark.sources.base import Cache, RefreshPolicy
    from issuer_benchmark.sources.call_report import load_call_report
    from issuer_benchmark.sources.ubpr import load_ubpr

    cache, policy = Cache(RAW), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(REAL_DATE, cache, policy)
    ub, _ = load_ubpr(REAL_DATE, cache, policy)
    results = compute_metrics(assemble_bank_quarters(cr, ub)).frame
    t = dupont_table(results, REAL_DATE)
    assert int(t["complete"].sum()) > 4_000
    assert check_identity(t) <= TOLERANCE
    complete = t.index[t["complete"]]
    for target in (852218, 476810, 480228, 1216022, 1394676, 112837):  # megabanks, cards
        g = dupont_gap(t, target, complete.drop(target))
        assert g.residual_error() <= TOLERANCE, target
