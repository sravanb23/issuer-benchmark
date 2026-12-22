"""Acceptance tests for coverage-carrying aggregates (M3)."""

from __future__ import annotations

import inspect
import typing

import numpy as np
import pandas as pd
import pytest

import issuer_benchmark.metrics.aggregate as aggregate
from issuer_benchmark.metrics import METRICS
from issuer_benchmark.metrics.aggregate import (
    Aggregate,
    Coverage,
    Statistic,
    aggregate_by_group,
    peer_aggregate,
)
from issuer_benchmark.metrics.compute import MetricResults, compute_metrics
from issuer_benchmark.metrics.disclosure import eligibility_status
from tests.synthetic import GroundTruth, SyntheticPanel, generate, tccp_rssd

IC = "cr_interchange_fees"


@pytest.fixture(scope="module")
def generated() -> tuple[SyntheticPanel, GroundTruth]:
    return generate(1)


@pytest.fixture(scope="module")
def results(generated: tuple[SyntheticPanel, GroundTruth]) -> MetricResults:
    panel, _ = generated
    return compute_metrics(
        panel.bank_quarters, panel.tccp_products, tccp_rssd=tccp_rssd(panel.tccp_products)
    )


def _eligible(frame: pd.DataFrame) -> np.ndarray:
    """interchange_yield's eligibility, read from the metric through the public evaluator."""
    status = eligibility_status(METRICS["interchange_yield"].eligibility, frame)
    return status.to_numpy(dtype=bool, na_value=False)


# 2 -------------------------------------------------------------------------------
def test_peer_aggregate_of_interchange_counts_exactly_the_disclosers(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    """Peer group: institutions eligible for interchange yield at the last report date (the
    metric's own eligibility, i.e. the M4.1 materiality floor). Contributors must equal the
    disclosers in that group according to the generator's ground truth, which the pipeline
    never sees."""
    panel, truth = generated
    bank = panel.bank_quarters.merge(truth.rows, on=["rssd_id", "report_date"])
    date = bank["report_date"].max()
    at = bank[bank["report_date"] == date]
    peers = set(at.loc[_eligible(at), "rssd_id"])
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
    withheld = at[~at[f"reported__{IC}"]]
    has_cards = _eligible(withheld)
    value, coverage = peer_aggregate(results, "interchange_yield", set(withheld["rssd_id"]), date)
    assert value is None
    assert coverage == Coverage(
        contributing=0,
        eligible_not_contributing=int(has_cards.sum()),
        not_eligible=int((~has_cards).sum()),
    )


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


# M3.1: eligibility is distinct from availability ------------------------------------
def _debit_only_disclosers(at: pd.DataFrame) -> pd.DataFrame:
    """Institutions that disclose interchange (debit 'bank card' interchange) while
    holding no credit card loans."""
    return at[at[IC].notna() & (at["cr_avg_card_loans"].astype("float64") == 0)]


def test_disclosed_interchange_without_card_loans_is_not_applicable(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    from issuer_benchmark.metrics.disclosure import NullReason

    panel, _ = generated
    bank = panel.bank_quarters
    debit_only = _debit_only_disclosers(bank)
    assert len(debit_only) >= 10, "the panel must exercise the case"
    m = debit_only[["rssd_id", "report_date"]].merge(
        results.for_metric("interchange_yield"), on=["rssd_id", "report_date"]
    )
    assert m["value"].isna().all()
    assert (m["null_reason"] == NullReason.NOT_APPLICABLE.name).all()
    assert not (m["null_reason"] == NullReason.ABSENT.name).any()
    assert m["null_detail"].str.contains("cr_avg_card_loans").all()


def test_ineligible_peers_do_not_depress_disclosure_coverage(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, truth = generated
    bank = panel.bank_quarters.merge(truth.rows, on=["rssd_id", "report_date"])
    date = bank["report_date"].max()
    at = bank[bank["report_date"] == date]
    card_holders = set(at.loc[_eligible(at), "rssd_id"])
    debit_only = set(_debit_only_disclosers(at)["rssd_id"])
    assert debit_only, "need debit-only disclosers at the last date"
    base_value, base = peer_aggregate(results, "interchange_yield", card_holders, date)
    mixed_value, mixed = peer_aggregate(
        results, "interchange_yield", card_holders | debit_only, date
    )
    assert mixed.not_eligible == len(debit_only)
    assert mixed.eligible == base.eligible and mixed.contributing == base.contributing
    assert mixed.ratio == base.ratio  # unchanged: they are not counted as non-disclosers
    assert mixed_value == base_value
    assert mixed.in_group == len(card_holders | debit_only)


def test_a_peer_group_with_no_card_business_has_no_ratio_not_zero_percent(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, _ = generated
    at = panel.bank_quarters[
        panel.bank_quarters["report_date"] == panel.bank_quarters["report_date"].max()
    ]
    no_cards = set(at.loc[at["cr_avg_card_loans"].astype("float64") == 0, "rssd_id"])
    value, coverage = peer_aggregate(
        results, "interchange_yield", no_cards, at["report_date"].iloc[0]
    )
    assert value is None
    assert coverage.eligible == 0 and coverage.not_eligible == len(no_cards)
    assert coverage.ratio is None  # not 0.0


def test_coverage_counts_are_consistent() -> None:
    c = Coverage(contributing=3, eligible_not_contributing=2, not_eligible=5)
    assert (c.eligible, c.in_group, c.ratio) == (5, 10, 0.6)
    with pytest.raises(ValueError):
        Coverage(contributing=-1, eligible_not_contributing=0, not_eligible=0)
