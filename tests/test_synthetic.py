"""Acceptance tests for the synthetic panel generator (M2)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from issuer_benchmark.metrics.disclosure import condition_holds, rule_status
from issuer_benchmark.schema import (
    FIELDS,
    AnnualSizeTest,
    Condition,
    FilingForm,
    SameReport,
    ThresholdUnit,
)
from issuer_benchmark.schema.panel import (
    NEGATIVE_ALLOWED,
    YTD_FLOW_FIELDS,
    PanelValidationError,
    validate_bank_quarters,
    validate_tccp_products,
)
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from tests.synthetic import (
    BANK_FIXTURE,
    FIXTURE_DIR,
    TCCP_FIXTURE,
    GeneratorConfig,
    GroundTruth,
    SyntheticPanel,
    generate,
    read_bank_quarters_csv,
    read_tccp_csv,
    to_csv_bytes,
)

REAL_DIR = Path(__file__).parent / "fixtures" / "real"
RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
_HAVE_REAL_QUARTER = Cache(RAW_DIR).latest("call_report", "2025-12-31") is not None

SEED = 1
OBM = "cr_avg_other_borrowed_money"
IC = "cr_interchange_fees"
OBM_RULE = FIELDS[OBM].availability_rule
IC_RULE = FIELDS[IC].availability_rule
assert OBM_RULE is not None and IC_RULE is not None
(OBM_COND,) = OBM_RULE.conditions
assert isinstance(OBM_COND.timing, AnnualSizeTest)
IC_ABS = next(c for c in IC_RULE.conditions if c.unit is ThresholdUnit.USD_THOUSANDS)
IC_SHARE = next(c for c in IC_RULE.conditions if c.unit is ThresholdUnit.SHARE_OF_FIELD)


def _holds(c: Condition, frame: pd.DataFrame) -> np.ndarray:
    """Evaluate a condition with the public evaluator; inputs here are complete."""
    out = condition_holds(c, frame)
    assert out.notna().all()
    return out.to_numpy(dtype=bool)


@pytest.fixture(scope="module")
def generated() -> tuple[SyntheticPanel, GroundTruth]:
    return generate(SEED)


@pytest.fixture(scope="module")
def bank(generated: tuple[SyntheticPanel, GroundTruth]) -> pd.DataFrame:
    return generated[0].bank_quarters


@pytest.fixture(scope="module")
def joined(generated: tuple[SyntheticPanel, GroundTruth]) -> pd.DataFrame:
    panel, truth = generated
    return panel.bank_quarters.merge(truth.rows, on=["rssd_id", "report_date"], validate="1:1")


def _f(s: pd.Series) -> np.ndarray:
    return s.astype("float64").to_numpy()


# 1 -------------------------------------------------------------------------------
def test_generated_panel_passes_schema_validation(
    generated: tuple[SyntheticPanel, GroundTruth],
) -> None:
    panel, _ = generated
    validate_bank_quarters(panel.bank_quarters)
    validate_tccp_products(panel.tccp_products)


def test_every_declared_field_is_populated(generated: tuple[SyntheticPanel, GroundTruth]) -> None:
    panel, _ = generated
    columns = {**dict(panel.bank_quarters.items()), **dict(panel.tccp_products.items())}
    for ident in FIELDS:
        assert ident in columns, ident
        assert columns[ident].notna().any(), f"{ident} is never populated"


def test_ground_truth_cannot_enter_the_panel(
    generated: tuple[SyntheticPanel, GroundTruth],
) -> None:
    panel, truth = generated
    assert not set(truth.rows.columns) - {"rssd_id", "report_date"} & set(
        panel.bank_quarters.columns
    )
    leaked = panel.bank_quarters.assign(true_interchange_ytd=truth.rows["true_interchange_ytd"])
    with pytest.raises(PanelValidationError, match="unexpected columns"):
        validate_bank_quarters(leaked)


def test_validator_rejects_a_031_filer_with_null_other_borrowed_money(bank: pd.DataFrame) -> None:
    bad = bank.copy()
    row = bad.index[bad["filing_form"] == FilingForm.FFIEC_031.value][0]
    bad.loc[row, OBM] = pd.NA
    with pytest.raises(PanelValidationError, match=f"{OBM} has nulls where it is required"):
        validate_bank_quarters(bad)


# 2 -------------------------------------------------------------------------------
def test_same_seed_is_byte_identical_and_different_seeds_differ() -> None:
    cfg = GeneratorConfig(n_institutions=60, n_quarters=8)
    a, _ = generate(7, cfg)
    b, _ = generate(7, cfg)
    c, _ = generate(8, cfg)
    pd.testing.assert_frame_equal(a.bank_quarters, b.bank_quarters)
    pd.testing.assert_frame_equal(a.tccp_products, b.tccp_products)
    assert to_csv_bytes(a.bank_quarters) == to_csv_bytes(b.bank_quarters)
    assert to_csv_bytes(a.tccp_products) == to_csv_bytes(b.tccp_products)
    assert to_csv_bytes(a.bank_quarters) != to_csv_bytes(c.bank_quarters)


# 3 -------------------------------------------------------------------------------
def _itemization_expected(j: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Independent re-derivation of the RI-E conditions from ground truth + dictionary."""
    assert all(c.timing == SameReport() for c in IC_RULE.conditions)
    truth_frame = j.assign(**{IC: j["true_interchange_ytd"]})  # evaluate on true values
    passes_abs, passes_share = _holds(IC_ABS, truth_frame), _holds(IC_SHARE, truth_frame)
    every = np.logical_and.reduce([_holds(c, truth_frame) for c in IC_RULE.conditions])
    return passes_abs, passes_share, every


def test_interchange_missingness_is_exactly_the_threshold_rule(joined: pd.DataFrame) -> None:
    passes_abs, passes_share, expected = _itemization_expected(joined)
    disclosed = joined[IC].notna().to_numpy()
    below_either = ~passes_abs | ~passes_share
    above_both = passes_abs & passes_share
    assert not (disclosed & below_either).any(), "disclosed despite failing a threshold"
    assert not (~disclosed & above_both).any(), "withheld despite clearing both thresholds"
    assert (disclosed == expected).all()
    shown = joined[disclosed]
    assert (_f(shown[IC]) == shown["true_interchange_ytd"].to_numpy()).all()


# 4 -------------------------------------------------------------------------------
# M2 asserted here that disclosers are at least 2x more card-concentrated than
# non-disclosers. That encoded the M2 modelling assumption (disclosure driven by the card
# book), not a property of Call Report data: on the real 2025-12-31 panel the ratio among
# card-active banks is 1.44, the medians are 0.18% vs 0.16%, and disclosure is flat across
# card-share bands (M4). Replaced in M4.1 by calibration against the recorded real figures.
CALIBRATION = json.loads((REAL_DIR / "calibration_2025-12-31.json").read_text(encoding="utf-8"))


def _card_stats(bank: pd.DataFrame) -> dict[str, float]:
    """The calibrated statistics on one December quarter, defined as in the JSON."""
    card_active = _f(bank["cr_avg_card_loans"]) > 0
    ic = _f(bank[IC])
    disclosed = ~np.isnan(ic) & (ic != 0)
    with np.errstate(invalid="ignore", divide="ignore"):  # banks with no loans at all
        share = _f(bank["cr_card_loans"]) / _f(bank["cr_total_loans_and_leases"])
    d, nd = share[card_active & disclosed], share[card_active & ~disclosed]
    return {
        "card_active_share": float(card_active.mean()),
        "disclosure_rate_among_card_active": float(disclosed[card_active].mean()),
        "card_share_ratio_disclosers_to_non": float(d.mean() / nd.mean()),
        "median_card_share_ratio": float(np.median(d) / np.median(nd)),
    }


@pytest.fixture(scope="module")
def large_december() -> pd.DataFrame:
    """24,000 banks so the generator's own sampling noise is small next to the tolerances;
    the last emitted quarter is a December, like the real figures (full-year YTD)."""
    panel, _ = generate(7, GeneratorConfig(n_institutions=24_000, n_quarters=4, burn_in_quarters=4))
    bank = panel.bank_quarters
    last = bank["report_date"].max()
    assert last.month == 12
    return bank[bank["report_date"] == last]


@pytest.mark.parametrize(
    ("stat", "tolerance"),
    [
        ("card_active_share", "card_active_share_abs"),
        ("disclosure_rate_among_card_active", "disclosure_rate_abs"),
        ("card_share_ratio_disclosers_to_non", "card_share_ratio_abs"),
        ("median_card_share_ratio", "median_card_share_ratio_abs"),
    ],
)
def test_generator_matches_the_real_card_distributions(
    large_december: pd.DataFrame, stat: str, tolerance: str
) -> None:
    got, real = _card_stats(large_december)[stat], CALIBRATION[stat]
    tol = CALIBRATION["tolerances"][tolerance]
    assert abs(got - real) <= tol, (stat, got, real, tol)


def test_the_m2_large_gap_assumption_is_gone(large_december: pd.DataFrame) -> None:
    assert _card_stats(large_december)["card_share_ratio_disclosers_to_non"] < 2.0


@pytest.mark.skipif(not _HAVE_REAL_QUARTER, reason="2025-12-31 Call Report not cached in data/raw")
def test_recorded_calibration_matches_the_real_quarter() -> None:
    """The recorded figures are re-derived from the cached real file, so they cannot drift."""
    from issuer_benchmark.sources.call_report import load_call_report

    load, _ = load_call_report(
        "2025-12-31", Cache(RAW_DIR), RefreshPolicy.offline(accept_stale=True)
    )
    stats = _card_stats(load.frame)
    for stat in ("card_active_share", "disclosure_rate_among_card_active"):
        assert round(stats[stat], 4) == CALIBRATION[stat], stat
    assert (
        round(stats["card_share_ratio_disclosers_to_non"], 2)
        == CALIBRATION["card_share_ratio_disclosers_to_non"]
    )
    assert round(stats["median_card_share_ratio"], 2) == CALIBRATION["median_card_share_ratio"]


# 5 -------------------------------------------------------------------------------
def test_accounting_identities_hold_on_every_row(joined: pd.DataFrame) -> None:
    ri5l = joined["cr_other_noninterest_income"].to_numpy(dtype="int64")
    parts = joined["true_interchange_ytd"] + joined["true_other_5l_components_ytd"]
    assert (ri5l == parts.to_numpy()).all()
    assets, loans, cards = (
        _f(joined[k]) for k in ("cr_total_assets", "cr_total_loans_and_leases", "cr_card_loans")
    )
    assert (loans <= assets).all() and (cards <= loans).all()
    funding = _f(joined["cr_deposits_domestic"]) + np.nan_to_num(_f(joined["cr_deposits_foreign"]))
    share = funding / assets
    assert ((share > 0.4) & (share < 0.95)).all()
    nii = _f(joined["cr_net_interest_income"])
    assert (nii > 0).mean() > 0.95  # yields above cost of funds on generated balances


# 6 -------------------------------------------------------------------------------
NONNEGATIVE_YTD = sorted(YTD_FLOW_FIELDS - NEGATIVE_ALLOWED)


def test_ytd_flows_reset_at_q1_and_never_decrease_within_a_year(joined: pd.DataFrame) -> None:
    assert NONNEGATIVE_YTD, "no nonnegative YTD items to test"
    df = joined.assign(
        year=joined["report_date"].dt.year,
        q=joined["report_date"].dt.quarter,
        cr_interchange_fees=joined["true_interchange_ytd"],  # full series, not the gated one
    ).sort_values(["rssd_id", "report_date"])
    for ident in NONNEGATIVE_YTD:
        v = _f(df[ident])
        same_year = (df["rssd_id"].shift() == df["rssd_id"]) & (df["year"].shift() == df["year"])
        step = v - np.roll(v, 1)
        assert (step[same_year.to_numpy()] >= 0).all(), f"{ident} decreases within a year"
        q1 = (df["q"] == 1).to_numpy() & (df["rssd_id"].shift() == df["rssd_id"]).to_numpy()
        prev_q4 = np.roll(v, 1)[q1]
        cur_q1 = v[q1]
        positive = prev_q4 > 0
        assert (cur_q1[positive] <= 0.5 * prev_q4[positive]).all(), f"{ident} does not reset"


# 7 -------------------------------------------------------------------------------
def test_assets_are_autocorrelated_quarter_to_quarter(bank: pd.DataFrame) -> None:
    df = bank.sort_values(["rssd_id", "report_date"])
    log_a = np.log(_f(df["cr_total_assets"]))
    same = (df["rssd_id"].shift() == df["rssd_id"]).to_numpy()
    lagged = np.roll(log_a, 1)
    assert np.corrcoef(log_a[same], lagged[same])[0, 1] > 0.99
    # Within-institution persistence, not just cross-sectional size dispersion:
    demeaned = (
        log_a
        - df.groupby("rssd_id")["cr_total_assets"]
        .transform(lambda s: np.log(s.astype("float64")).mean())
        .to_numpy()
    )
    assert np.corrcoef(demeaned[same], np.roll(demeaned, 1)[same])[0, 1] > 0.5


def test_card_share_is_persistent(bank: pd.DataFrame) -> None:
    df = bank.sort_values(["rssd_id", "report_date"])
    share = _f(df["cr_card_loans"]) / _f(df["cr_total_loans_and_leases"])
    same = (df["rssd_id"].shift() == df["rssd_id"]).to_numpy()
    assert np.corrcoef(share[same], np.roll(share, 1)[same])[0, 1] > 0.9


# 8 -------------------------------------------------------------------------------
def test_committed_fixture_loads_and_validates() -> None:
    bank = read_bank_quarters_csv(FIXTURE_DIR / BANK_FIXTURE)
    tccp = read_tccp_csv(FIXTURE_DIR / TCCP_FIXTURE)
    validate_bank_quarters(bank)
    validate_tccp_products(tccp)
    assert len(bank) == bank["rssd_id"].nunique() * bank["report_date"].nunique()
    assert bank[IC].isna().any() and bank[IC].notna().any()


# 9 -------------------------------------------------------------------------------
def _required_by_size_rule(history: pd.DataFrame) -> pd.Series:
    """Reporting status over the full history (burn-in included) from the public
    evaluator. Undetermined is treated as required, the generator's documented policy.
    The evaluator's own semantics are tested against the FFIEC examples in
    test_disclosure.py; this test checks the generator emits what it decides."""
    status = rule_status(OBM_RULE, history).to_numpy(dtype=bool, na_value=True)
    return pd.Series(status, index=pd.MultiIndex.from_frame(history[["rssd_id", "report_date"]]))


def test_other_borrowed_money_follows_the_size_threshold_rule(
    generated: tuple[SyntheticPanel, GroundTruth],
) -> None:
    panel, truth = generated
    bank = panel.bank_quarters
    required = _required_by_size_rule(truth.total_assets_history)
    key = list(zip(bank["rssd_id"], bank["report_date"], strict=True))
    expected = required.loc[key].to_numpy(dtype=bool)
    present = bank[OBM].notna().to_numpy()
    assert (present == expected).all()
    # 041 filers not required -> null; everyone required -> a value.
    is_041 = (bank["filing_form"] == FilingForm.FFIEC_041.value).to_numpy()
    assert not present[is_041 & ~expected].any()
    assert present[expected].all()


def test_current_quarter_assets_are_not_the_rule(bank: pd.DataFrame) -> None:
    """The naive rule (null iff a 041 filer's current assets < $100M) must disagree with
    the panel somewhere, so M3 cannot pass its tests by testing current-quarter assets."""
    is_041 = bank["filing_form"] == FilingForm.FFIEC_041.value
    naive = dataclasses.replace(OBM_COND, timing=SameReport())  # current-quarter test
    naive_null = is_041 & ~_holds(naive, bank)
    assert (naive_null != bank[OBM].isna()).any()


# 10 ------------------------------------------------------------------------------
def test_panel_exercises_every_form_and_every_threshold(joined: pd.DataFrame) -> None:
    forms = set(joined["filing_form"])
    # The generator models FFIEC 031 and 041 filers only. The FFIEC 051 (76% of real filers
    # at 2025-12-31) was added to the schema in M4 from real data; the generator is not
    # retuned in the milestone that discovered it.
    assert forms == {FilingForm.FFIEC_031.value, FilingForm.FFIEC_041.value}
    is_041 = joined["filing_form"] == FilingForm.FFIEC_041.value
    assert (is_041 & joined[OBM].isna()).sum() >= 10, "too few 041 filers below the size test"
    assert (is_041 & joined[OBM].notna()).sum() >= 10
    passes_abs, passes_share, expected = _itemization_expected(joined)
    assert (~passes_abs).sum() >= 10, "too few rows below the $100,000 test"
    assert (passes_abs & ~passes_share).sum() >= 10, "too few rows failing only the 7% test"
    assert expected.sum() >= 10, "too few disclosed rows"
    for ident in ("cr_deposits_foreign", "cr_avg_ib_deposits_foreign"):
        assert joined.loc[is_041, ident].isna().all()
        assert joined.loc[~is_041, ident].notna().all()


def test_tccp_covers_panel_institutions_and_carries_the_999_sentinel(
    generated: tuple[SyntheticPanel, GroundTruth],
) -> None:
    panel, _ = generated
    tccp = panel.tccp_products
    assert set(tccp["tccp_institution_name"]) <= set(panel.bank_quarters["institution_name"])
    assert set(tccp["tccp_report_date"].dt.month) == {6, 12}
    assert (tccp["tccp_purchase_apr_median"] == 9.99).any()
