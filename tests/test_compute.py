"""Acceptance tests for the compute layer (M3)."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.metrics import METRICS, Periodicity
from issuer_benchmark.metrics.compute import MetricResults, compute_metrics, formula_fields
from issuer_benchmark.metrics.dictionary import INTERCHANGE_FLOOR
from issuer_benchmark.metrics.disclosure import NullReason, eligibility_status
from issuer_benchmark.schema import FIELDS, FilingForm
from tests.synthetic import GeneratorConfig, GroundTruth, SyntheticPanel, generate, tccp_rssd

SEED = 1
IC = "cr_interchange_fees"
OBM = "cr_avg_other_borrowed_money"


@pytest.fixture(scope="module")
def generated() -> tuple[SyntheticPanel, GroundTruth]:
    return generate(SEED)


@pytest.fixture(scope="module")
def results(generated: tuple[SyntheticPanel, GroundTruth]) -> MetricResults:
    panel, _ = generated
    return compute_metrics(
        panel.bank_quarters, panel.tccp_products, tccp_rssd=tccp_rssd(panel.tccp_products)
    )


def _metric(results: MetricResults, key: str, bank: pd.DataFrame) -> pd.DataFrame:
    """Metric rows aligned to the bank panel's row order."""
    m = results.for_metric(key)
    return bank[["rssd_id", "report_date"]].merge(m, on=["rssd_id", "report_date"], how="left")


def _small_panel() -> SyntheticPanel:
    panel, _ = generate(11, GeneratorConfig(n_institutions=40, n_quarters=8))
    return panel


# 1 -------------------------------------------------------------------------------
def test_non_discloser_interchange_yield_is_null_and_threshold_gated(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, truth = generated
    bank = panel.bank_quarters
    m = _metric(results, "interchange_yield", bank)
    withheld = ~truth.rows[f"reported__{IC}"].to_numpy()
    # Eligibility comes from the metric itself (M4.1 materiality floor), never restated.
    eligible = eligibility_status(METRICS["interchange_yield"].eligibility, bank).to_numpy(
        dtype=bool, na_value=False
    )
    assert (withheld & eligible).any()
    assert m.loc[withheld, "value"].isna().all()
    gated = withheld & eligible
    assert (m.loc[gated, "null_reason"] == NullReason.THRESHOLD_GATED.name).all()
    assert m.loc[gated, "null_detail"].str.contains(f"{IC}:THRESHOLD_GATED").all()
    # Below the floor the metric is not meaningful: NOT_APPLICABLE, not a non-discloser.
    assert (m.loc[withheld & ~eligible, "null_reason"] == NullReason.NOT_APPLICABLE.name).all()
    assert not (m["value"] == 0).any(), "a gated interchange must never read as zero"


# 3 -------------------------------------------------------------------------------
def test_cost_of_funds_is_null_below_the_size_test_and_never_partial(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, truth = generated
    bank = panel.bank_quarters
    m = _metric(results, "cost_of_funds", bank)
    is_041 = (bank["filing_form"] == FilingForm.FFIEC_041.value).to_numpy()
    gated = is_041 & ~truth.rows[f"reported__{OBM}"].to_numpy()
    assert gated.sum() >= 10
    assert m.loc[gated, "value"].isna().all()
    assert (m.loc[gated, "null_reason"] == NullReason.THRESHOLD_GATED.name).all()
    assert m.loc[gated, "null_detail"].str.contains(OBM).all()
    # Wherever the borrowings term is missing, cost_of_funds is null: never a partial sum.
    assert m.loc[bank[OBM].isna().to_numpy(), "value"].isna().all()


def test_cost_of_funds_matches_the_full_formula_where_computable(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, _ = generated
    bank = panel.bank_quarters
    m = _metric(results, "cost_of_funds", bank)
    row = int(np.flatnonzero(m["value"].notna().to_numpy())[0])
    r = bank.iloc[row]

    def term(f: str) -> float:
        if pd.isna(r[f]):  # only legitimate when the dictionary declares a true zero
            assert FIELDS[f].zero_where_not_on_form, f
            return 0.0
        return float(r[f])

    denominator = sum(term(f) for f in formula_fields(METRICS["cost_of_funds"].formula)[1:])
    q = r["report_date"].quarter
    expected = float(r["cr_total_interest_expense"]) * 4 / q / denominator
    assert float(m.loc[row, "value"]) == pytest.approx(expected, rel=1e-12)


def test_removing_the_borrowings_term_nulls_instead_of_shrinking_the_denominator() -> None:
    panel = _small_panel()
    bank = panel.bank_quarters.copy()
    row = int(
        np.flatnonzero(
            (bank["filing_form"] == FilingForm.FFIEC_041.value).to_numpy()
            & bank[OBM].notna().to_numpy()
        )[0]
    )
    bank.loc[row, OBM] = pd.NA
    m = _metric(compute_metrics(bank), "cost_of_funds", bank)
    assert pd.isna(m.loc[row, "value"])
    assert OBM in m.loc[row, "null_detail"]


# 4 -------------------------------------------------------------------------------
@pytest.mark.parametrize("quarter", [1, 2, 3, 4])
def test_annualization_is_exact_in_every_quarter(quarter: int) -> None:
    """Net income accrues 30 per quarter (YTD = 30q) on average assets of 1,200, so the
    annualized ROA is 120/1200 = 0.1 in every quarter. A 4/q off-by-one would give a
    ratio between 0.025 and 0.4 that still looks plausible."""
    panel = _small_panel()
    bank = panel.bank_quarters.copy()
    year = 2024
    inst = bank["rssd_id"].iloc[0]
    rows = (bank["rssd_id"] == inst) & (bank["report_date"].dt.year == year)
    assert sorted(bank.loc[rows, "report_date"].dt.quarter) == [1, 2, 3, 4]
    q = bank.loc[rows, "report_date"].dt.quarter
    bank.loc[rows, "cr_net_income"] = (30 * q).astype("Int64")
    bank.loc[rows, "cr_avg_total_assets"] = pd.array([1200] * 4, dtype="Int64")
    bank.loc[rows, "cr_total_noninterest_expense"] = (9 * q).astype("Int64")
    res = compute_metrics(bank)
    sel = rows & (bank["report_date"].dt.quarter == quarter)
    target = bank.loc[sel, ["rssd_id", "report_date"]]
    roa = target.merge(res.for_metric("return_on_assets"), on=["rssd_id", "report_date"])
    nie = target.merge(
        res.for_metric("noninterest_expense_to_avg_assets"), on=["rssd_id", "report_date"]
    )
    assert float(roa["value"].iloc[0]) == pytest.approx(0.1, rel=1e-12)
    assert float(nie["value"].iloc[0]) == pytest.approx(36 / 1200, rel=1e-12)


def test_ubpr_and_point_in_time_metrics_are_not_rescaled(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, _ = generated
    bank = panel.bank_quarters
    nim = _metric(results, "net_interest_margin", bank)["value"].to_numpy(dtype="float64")
    assert np.array_equal(nim, bank["ubpr_net_interest_margin"].to_numpy(dtype="float64"))
    eff = _metric(results, "efficiency_ratio", bank)["value"].to_numpy(dtype="float64")
    assert np.array_equal(eff, bank["ubpr_efficiency_ratio"].to_numpy(dtype="float64"))
    share = _metric(results, "card_share_of_loans", bank)["value"].to_numpy(dtype="float64")
    expected = bank["cr_card_loans"].to_numpy(dtype="float64") / bank[
        "cr_total_loans_and_leases"
    ].to_numpy(dtype="float64")
    assert np.allclose(share, expected, rtol=0, atol=0)


def test_annualization_is_driven_by_the_dictionary() -> None:
    flows = {k for k, m in METRICS.items() if m.periodicity is Periodicity.FLOW_ANNUALIZED}
    assert "return_on_assets" in flows and "card_share_of_loans" not in flows


# 5 -------------------------------------------------------------------------------
def test_every_metric_computes_or_is_null_with_a_reason(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, _ = generated
    f = results.frame
    assert set(f["metric"]) == set(METRICS)
    assert len(f) == len(METRICS) * len(panel.bank_quarters)
    null = f["value"].isna()
    assert f.loc[null, "null_reason"].isin([r.name for r in NullReason]).all()
    assert f.loc[null, "null_detail"].notna().all()
    assert f.loc[~null, "null_reason"].isna().all()
    computed = f[~null].groupby("metric").size()
    assert set(computed.index) == set(METRICS), "a metric never computes on the panel"


# 6 -------------------------------------------------------------------------------
def test_zero_denominator_is_null_not_inf_or_nan() -> None:
    panel = _small_panel()
    bank = panel.bank_quarters.copy()
    bank.loc[0, "cr_fte_employees"] = 0
    res = compute_metrics(bank)
    m = _metric(res, "assets_per_employee", bank)
    assert m.loc[0, "value"] is pd.NA
    assert m.loc[0, "null_reason"] == NullReason.ZERO_DENOMINATOR.name
    assert "cr_fte_employees" in m.loc[0, "null_detail"]
    values = res.frame["value"]
    assert str(values.dtype) == "Float64"
    assert np.isfinite(values.to_numpy(dtype="float64", na_value=0.0)).all()
    assert not np.isnan(values.dropna().to_numpy(dtype="float64")).any()


def test_institutions_without_card_loans_have_zero_denominator_card_metrics(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, _ = generated
    bank = panel.bank_quarters
    no_cards = (bank["cr_card_loans"] == 0).to_numpy()
    assert no_cards.any()
    m = _metric(results, "card_delinquency_30_89", bank)
    assert (m.loc[no_cards, "null_reason"] == NullReason.ZERO_DENOMINATOR.name).all()


# 7 -------------------------------------------------------------------------------
def test_injected_interchange_reproduces_the_exact_yield() -> None:
    panel = _small_panel()
    bank = panel.bank_quarters.copy()
    q2 = (bank["report_date"].dt.quarter == 2).to_numpy()
    row = int(np.flatnonzero(q2 & bank[IC].notna().to_numpy())[0])
    bank.loc[row, IC] = 500
    bank.loc[row, "cr_avg_card_loans"] = 10_000
    # Make the row clear the materiality floor, from the floor's own parameters, keeping
    # card loans <= total loans <= total assets.
    floor = INTERCHANGE_FLOOR
    loans = int(bank.loc[row, "cr_total_loans_and_leases"])
    cards = max(floor.card_loans_usd_thousands, math.ceil(loans * floor.card_share_of_loans))
    loans = max(loans, cards)
    bank.loc[row, "cr_card_loans"] = cards
    bank.loc[row, "cr_total_loans_and_leases"] = loans
    bank.loc[row, "cr_total_assets"] = max(int(bank.loc[row, "cr_total_assets"]), loans)
    m = _metric(compute_metrics(bank), "interchange_yield", bank)
    assert float(m.loc[row, "value"]) == 500 * (4 / 2) / 10_000  # exactly 0.2


# zero-versus-null is per field ------------------------------------------------------
def test_041_foreign_deposits_are_a_true_zero(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, _ = generated
    bank = panel.bank_quarters
    is_041 = (bank["filing_form"] == FilingForm.FFIEC_041.value).to_numpy()
    m = _metric(results, "deposits_to_assets", bank)
    assert m.loc[is_041, "value"].notna().all()
    expected = bank["cr_deposits_domestic"].to_numpy("float64") / bank["cr_total_assets"].to_numpy(
        "float64"
    )
    assert np.allclose(m.loc[is_041, "value"].to_numpy("float64"), expected[is_041])


# survey metrics ------------------------------------------------------------------------
def test_survey_metrics_scrub_sentinels_and_report_not_surveyed(
    generated: tuple[SyntheticPanel, GroundTruth], results: MetricResults
) -> None:
    panel, _ = generated
    bank, tccp = panel.bank_quarters, panel.tccp_products
    m = _metric(results, "median_purchase_apr", bank)
    march = (bank["report_date"].dt.month == 3).to_numpy()
    assert (m.loc[march, "null_reason"] == NullReason.NOT_SURVEYED.name).all()
    name, date = tccp.loc[tccp["tccp_purchase_apr_median"] == 9.99].iloc[0][
        ["tccp_institution_name", "tccp_report_date"]
    ]
    products = tccp[(tccp["tccp_institution_name"] == name) & (tccp["tccp_report_date"] == date)][
        "tccp_purchase_apr_median"
    ]
    clean = products[~products.isin([9.99, 999.0])]
    row = (bank["institution_name"] == name).to_numpy() & (bank["report_date"] == date).to_numpy()
    if clean.empty:
        assert m.loc[row, "null_reason"].iloc[0] == NullReason.ABSENT.name
    else:
        assert float(m.loc[row, "value"].iloc[0]) == pytest.approx(100 * clean.median())
    fee = _metric(results, "annual_fee_prevalence", bank)
    expected = (
        tccp[(tccp["tccp_institution_name"] == name) & (tccp["tccp_report_date"] == date)][
            "tccp_periodic_fee_type"
        ]
        .map(  # a blank fee type has no 'Annual' component (see the metric's notes)
            lambda v: isinstance(v, str) and "Annual" in [p.strip() for p in v.split(";")]
        )
        .mean()
    )
    assert float(fee.loc[row, "value"].iloc[0]) == pytest.approx(expected)


def test_compute_layer_has_no_interchange_special_case() -> None:
    """If interchange needed code other threshold-gated fields would not, the dictionary's
    abstraction failed. The compute, disclosure and aggregate modules must not name it."""
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "src" / "issuer_benchmark" / "metrics"
    for name in ("compute.py", "disclosure.py", "aggregate.py"):
        text = (src / name).read_text(encoding="utf-8").lower()
        for token in ("interchange", "f555", "cr_interchange_fees"):
            assert token not in text, f"{name} special-cases {token}"


def test_survey_rows_join_by_crosswalk_rssd_never_by_name(
    generated: tuple[SyntheticPanel, GroundTruth],
) -> None:
    panel, _ = generated
    bank, tccp = panel.bank_quarters, panel.tccp_products
    with pytest.raises(ValueError, match="crosswalk"):
        compute_metrics(bank, tccp)  # no name-matching fallback
    mapping = tccp_rssd(tccp)
    name, rssd = next(iter(mapping.items()))
    # Same name as the bank, but no crosswalk row: it reaches nothing.
    unmapped = {n: r for n, r in mapping.items() if n != name}
    m = _metric(compute_metrics(bank, tccp, tccp_rssd=unmapped), "median_purchase_apr", bank)
    assert (m[bank["rssd_id"].to_numpy() == rssd]["null_reason"] == "NOT_SURVEYED").all()
    # A name that equals no Call Report name joins through its reviewed RSSD ID.
    renamed = tccp.assign(
        tccp_institution_name=tccp["tccp_institution_name"].replace(name, "SYNTH BANK, N.A.")
    )
    joined = _metric(
        compute_metrics(bank, renamed, tccp_rssd={**unmapped, "SYNTH BANK, N.A.": rssd}),
        "median_purchase_apr",
        bank,
    )
    expected = _metric(compute_metrics(bank, tccp, tccp_rssd=mapping), "median_purchase_apr", bank)
    pd.testing.assert_series_equal(joined["value"], expected["value"])


def test_pricing_coverage_counts_the_unmatched_and_resolves_only_confirmed_rows(
    generated: tuple[SyntheticPanel, GroundTruth],
) -> None:
    from issuer_benchmark.analysis.findings import pricing_findings
    from issuer_benchmark.sources.tccp import CROSSWALK_COLUMNS

    panel, _ = generated
    bank = panel.bank_quarters
    date = bank["report_date"].max()
    quarter = bank[bank["report_date"] == date]
    tccp = panel.tccp_products[panel.tccp_products["tccp_report_date"] == date]
    union = tccp.iloc[:1].assign(tccp_institution_name="Example Federal Credit Union")
    tccp = pd.concat([tccp, union], ignore_index=True)
    mapping = tccp_rssd(tccp.iloc[:-1])
    names = sorted(mapping)
    rows = [
        (n, str(mapping[n]), "", "exact_legal_name", "test", "confirmed", "test", "2026-12-21")
        for n in names[1:]
    ]
    rows.append(
        (names[0], str(mapping[names[0]]), "", "exact_legal_name", "test", "proposed", "", "")
    )
    rows.append(("Example Federal Credit Union", "", "", "unmatched_credit_union", "test",
                 "confirmed", "test", "2026-12-21"))  # fmt: skip
    cw = pd.DataFrame(rows, columns=list(CROSSWALK_COLUMNS))
    out = pricing_findings(tccp, cw, quarter)
    assert out["tccp_institutions"] == len(names) + 1
    assert out["resolved_to_panel_banks"] == len(names) - 1  # the proposed row does not map
    assert out["unmatched"] == {
        "credit_unions": 1, "no_call_report_filer": 0, "proposed_not_confirmed": 1, "rejected": 0
    }  # fmt: skip
    apr = out["metrics"]["median_purchase_apr"]
    assert apr["null_reasons"]["NOT_SURVEYED"] >= len(quarter) - (len(names) - 1)
