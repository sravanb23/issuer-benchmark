"""Acceptance tests for coverage-carrying aggregates (M3)."""

from __future__ import annotations

import inspect
import typing

import numpy as np
import pandas as pd
import pytest

import issuer_benchmark.metrics.aggregate as aggregate
from issuer_benchmark.metrics.aggregate import (
    Aggregate,
    Coverage,
    Statistic,
    aggregate_by_group,
    peer_aggregate,
)
from issuer_benchmark.metrics.compute import MetricResults, compute_metrics
from tests.synthetic import GroundTruth, SyntheticPanel, generate

IC = "cr_interchange_fees"


@pytest.fixture(scope="module")
def generated() -> tuple[SyntheticPanel, GroundTruth]:
    return generate(1)


@pytest.fixture(scope="module")
def results(generated: tuple[SyntheticPanel, GroundTruth]) -> MetricResults:
    panel, _ = generated
    return compute_metrics(panel.bank_quarters, panel.tccp_products)


# 2 -------------------------------------------------------------------------------
def test_peer_aggregate_of_interchange_counts_exactly_the_disclosers(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    """Peer group: card-holding institutions at the last report date (interchange yield is
    defined per dollar of card loans). Contributors must equal the disclosers in that group
    according to the generator's ground truth, which the pipeline never sees."""
    panel, truth = generated
    bank = panel.bank_quarters.merge(truth.rows, on=["rssd_id", "report_date"])
    date = bank["report_date"].max()
    at = bank[bank["report_date"] == date]
    peers = set(at.loc[at["cr_avg_card_loans"].astype("float64") > 0, "rssd_id"])
    disclosers = set(at.loc[at[f"reported__{IC}"], "rssd_id"]) & peers
    value, coverage = peer_aggregate(results, "interchange_yield", peers, date)
    assert isinstance(coverage, Coverage)
    assert coverage.eligible == len(peers)  # the whole peer group, not just disclosers
    assert coverage.contributing == len(disclosers)
    assert 0 < coverage.contributing < coverage.eligible
    assert coverage.ratio == pytest.approx(len(disclosers) / len(peers))
    yields = results.for_metric("interchange_yield")
    yields = yields[(yields["report_date"] == date) & yields["rssd_id"].isin(disclosers)]
    assert value == pytest.approx(float(np.median(yields["value"].to_numpy("float64"))))


def test_aggregate_with_no_contributors_is_null_with_zero_coverage(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, truth = generated
    bank = panel.bank_quarters.merge(truth.rows, on=["rssd_id", "report_date"])
    date = bank["report_date"].max()
    at = bank[bank["report_date"] == date]
    withheld = set(at.loc[~at[f"reported__{IC}"], "rssd_id"])
    value, coverage = peer_aggregate(results, "interchange_yield", withheld, date)
    assert value is None
    assert coverage == Coverage(contributing=0, eligible=len(withheld))


def test_unknown_peer_is_an_error_not_a_silent_drop(results: MetricResults) -> None:
    date = results.frame["report_date"].max()
    with pytest.raises(KeyError):
        peer_aggregate(results, "return_on_assets", {-1}, date)


def test_aggregate_by_group_carries_coverage_per_group(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, _ = generated
    first = panel.bank_quarters.groupby("rssd_id")["filing_form"].first()
    groups = first.to_dict()
    out = aggregate_by_group(results, "cost_of_funds", groups, Statistic.MEAN)
    assert out and all(isinstance(a, Aggregate) for a in out.values())
    for (label, date), agg in out.items():
        _, coverage = agg.unpack()
        assert coverage.eligible == int((first == label).sum())
        assert agg.report_date == date


# 8 -------------------------------------------------------------------------------
def test_value_cannot_be_obtained_without_its_coverage(results: MetricResults) -> None:
    date = results.frame["report_date"].max()
    peers = set(results.frame["rssd_id"].unique()[:20])
    agg = peer_aggregate(results, "return_on_assets", peers, date)
    assert not hasattr(agg, "value")
    with pytest.raises(TypeError):
        float(agg)
    with pytest.raises(AttributeError):
        agg.metric = "other"  # type: ignore[misc]
    parts = list(agg)
    assert len(parts) == 2 and isinstance(parts[1], Coverage)
    assert agg.unpack() == tuple(parts)


def test_aggregate_cannot_be_built_outside_the_module() -> None:
    with pytest.raises(TypeError):
        Aggregate(
            object(),
            0.1,
            Coverage(1, 1),
            metric="return_on_assets",
            statistic=Statistic.MEDIAN,
            report_date=pd.Timestamp("2025-12-31"),
        )


def test_no_public_aggregation_returns_a_bare_number() -> None:
    for name in aggregate.__all__:
        obj = getattr(aggregate, name)
        if inspect.isfunction(obj):
            hint = typing.get_type_hints(obj)["return"]
            assert hint is Aggregate or Aggregate in typing.get_args(hint), (name, hint)
