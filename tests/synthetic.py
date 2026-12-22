"""Seeded synthetic bank panel generator (test-only; no network, no real data).

Produces data with the *properties* later milestones depend on:

* log-normal (heavy right-tailed) institution sizes;
* internally coherent balance sheets and income statements, with income items
  accumulated calendar year-to-date and reset each Q1;
* a minority of card-holding institutions (16%, as in the real panel), few of them
  card specialists;
* quarter-over-quarter persistence (AR(1) processes, not independent redraws);
* the real missingness mechanisms, read from the metric dictionary's
  ``availability_rule`` objects rather than restated here:
    - interchange (RI-E item 1.f) is emitted only when it clears the itemization
      threshold; otherwise the panel carries null and the true amount is kept in
      the ground truth;
    - the RC-K other-borrowed-money average is emitted on the FFIEC 041 only while
      the institution is required to report it under the size-threshold rule
      (previous-June-30 test, four-quarter persistence);
    - foreign-office fields are null on the FFIEC 041 (structural, from
      ``SourceField.forms``).

The generator applies the rules to decide what to emit. It does not decide what a
metric evaluates to when a field is missing (M3), and it exposes no gating API.

Regenerate the committed fixture with:  python -m tests.synthetic --write-fixtures
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from issuer_benchmark.metrics.disclosure import rule_status  # the one public evaluator
from issuer_benchmark.schema import FIELDS, FilingForm
from issuer_benchmark.schema.panel import BANK_QUARTER_COLUMNS, TCCP_COLUMNS

FIXTURE_DIR = Path(__file__).parent / "fixtures"
FIXTURE_SEED = 20261214

# Thresholds come from the dictionary's AvailabilityRule objects and are evaluated by
# issuer_benchmark.metrics.disclosure.rule_status. The generator has no evaluator of its
# own; nothing numeric about the thresholds, and no field name, is restated here.
_CONDITIONAL = {i: f.availability_rule for i, f in FIELDS.items() if f.availability_rule}
_FOREIGN_ONLY = tuple(i for i, f in FIELDS.items() if f.forms == frozenset({FilingForm.FFIEC_031}))


@dataclass(frozen=True)
class GeneratorConfig:
    # 2,000 banks: the interchange materiality floor (M4.1) admits ~0.66% of real banks
    # (29 of 4,394), so a 400-bank panel often has no eligible discloser in a quarter.
    n_institutions: int = 2000
    n_quarters: int = 12
    first_year: int = 2023  # panel starts at Q1 of this year
    burn_in_quarters: int = 8  # simulated history before the panel (not emitted)
    # Size: log-normal total assets, USD thousands. Median $250M with sigma 2.0 puts
    # roughly 30% of draws under $100M and a handful above $50B. These are plausibility
    # choices for testing, not calibrated to the FDIC population.
    median_assets: float = 250_000.0
    log_assets_sigma: float = 2.0
    # Card holding and card-book size, retuned in M4.1 to the real 2025-12-31 Call Report
    # panel (tests/fixtures/real/calibration_2025-12-31.json): 16% of banks hold any card
    # loans, more often the larger they are (4% under $100M, 77% over $100B), and only
    # 5.5% of holders are card specialists (card share > 5%). A non-specialist holder's
    # card book is a token one: median 0.18% of loans, 90th percentile 1.0%.
    hold_logit_at_1bn: float = -1.30  # log-odds of holding cards for a $1B bank
    hold_logit_per_decade: float = 0.85  # change in log-odds per 10x total assets
    specialist_share_of_holders: float = 0.055
    token_card_share_median: float = 0.0018
    token_card_share_log_sd: float = 1.34
    # Net credit card interchange as a share of average card loans, per institution.
    net_card_interchange_mean: float = 0.02
    net_card_interchange_sd: float = 0.03
    specialist_interchange_outside_f555_share: float = 0.15


@dataclass(frozen=True)
class SyntheticPanel:
    """What the pipeline reads. Contains no ground truth."""

    bank_quarters: pd.DataFrame
    tccp_products: pd.DataFrame


@dataclass(frozen=True)
class GroundTruth:
    """What only tests see."""

    # Keyed (rssd_id, report_date) over the emitted quarters.
    rows: pd.DataFrame
    # Reported total assets and form for every simulated quarter, burn-in included,
    # so tests can re-derive the size-threshold reporting status independently.
    total_assets_history: pd.DataFrame


def _quarter_ends(first_year: int, start_offset: int, n: int) -> pd.DatetimeIndex:
    start = pd.Period(year=first_year, quarter=1, freq="Q") + start_offset
    return pd.period_range(start, periods=n, freq="Q").to_timestamp(how="end").normalize()


def _expit(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def _logit(p: np.ndarray) -> np.ndarray:
    return np.log(p / (1.0 - p))


def _ar1_logit(
    rng: np.random.Generator, mean: np.ndarray, n_t: int, rho: float, sd: float
) -> np.ndarray:
    """Persistent share in (0, 1): AR(1) in logit space around an institution mean."""
    mu = _logit(np.clip(mean, 1e-6, 1 - 1e-6))
    x = np.empty((mean.size, n_t))
    x[:, 0] = mu
    for t in range(1, n_t):
        x[:, t] = mu + rho * (x[:, t - 1] - mu) + sd * rng.standard_normal(mean.size)
    return _expit(x)


def _avg(x: np.ndarray) -> np.ndarray:
    """Quarterly average approximated by the mean of opening and closing balances."""
    prev = np.concatenate([x[:, :1], x[:, :-1]], axis=1)
    return (x + prev) / 2.0


def _ytd(flow: np.ndarray, quarters: np.ndarray) -> np.ndarray:
    out = np.empty_like(flow)
    for t in range(flow.shape[1]):
        out[:, t] = flow[:, t] if quarters[t] == 1 or t == 0 else out[:, t - 1] + flow[:, t]
    return out


def generate(
    seed: int, config: GeneratorConfig | None = None
) -> tuple[SyntheticPanel, GroundTruth]:
    cfg = config or GeneratorConfig()
    rng = np.random.default_rng(seed)
    n, n_t, burn = cfg.n_institutions, cfg.burn_in_quarters + cfg.n_quarters, cfg.burn_in_quarters
    dates = _quarter_ends(cfg.first_year, -burn, n_t)
    months = dates.month.to_numpy()
    quarters = (months - 1) // 3 + 1

    def u(lo: float, hi: float) -> np.ndarray:
        return rng.uniform(lo, hi, n)

    def noise(sd: float) -> np.ndarray:
        return np.exp(sd * rng.standard_normal((n, n_t)))

    # ---- static institution traits -------------------------------------------------
    rssd = np.sort(rng.choice(np.arange(100_000, 10_000_000), n, replace=False))
    log_a0 = np.log(cfg.median_assets) + cfg.log_assets_sigma * rng.standard_normal(n)
    size10 = log_a0 / np.log(10)  # log10 of USD thousands: 6 = $1B
    # Whether a bank holds any card loans rises with size; a few holders are card
    # specialists. M2 made 63% of banks card holders and tied interchange disclosure to the
    # card book; the real panel has 16% holders and almost no card-share gap between
    # disclosers and non-disclosers (M4).
    p_hold = _expit(cfg.hold_logit_at_1bn + cfg.hold_logit_per_decade * (size10 - 6.0))
    has_cards = rng.random(n) < p_hold
    card_active = has_cards & (rng.random(n) < cfg.specialist_share_of_holders)
    is_031 = (size10 >= 8.0) | (rng.random(n) < 0.6 * _expit(3.0 * (size10 - 7.5)))
    form = np.where(is_031, FilingForm.FFIEC_031.value, FilingForm.FFIEC_041.value)

    # ---- balance sheet (end-of-quarter, USD thousands) -------------------------------
    growth = rng.normal(0.012, 0.006, n)
    log_a = np.empty((n, n_t))
    log_a[:, 0] = log_a0
    for t in range(1, n_t):
        log_a[:, t] = log_a[:, t - 1] + growth + 0.03 * rng.standard_normal(n)
    assets = np.exp(log_a)

    loan_ratio = _ar1_logit(rng, rng.beta(6, 3, n), n_t, 0.9, 0.08)
    token = np.clip(
        cfg.token_card_share_median * np.exp(cfg.token_card_share_log_sd * rng.standard_normal(n)),
        1e-5,
        0.05,
    )
    card_mean = np.where(card_active, rng.beta(2, 3, n), token)
    card_share = np.where(has_cards[:, None], _ar1_logit(rng, card_mean, n_t, 0.9, 0.10), 0.0)
    dep_ratio = np.clip(
        _ar1_logit(
            rng, np.where(card_active, rng.beta(8, 3, n), rng.beta(16, 3, n)), n_t, 0.9, 0.05
        ),
        0.50,
        0.90,
    )
    obm_ratio = np.where(card_active, u(0.03, 0.12), u(0.0, 0.06))[:, None] * noise(0.05)
    ff_ratio = u(0.0, 0.03)[:, None] * noise(0.05)
    borrow_cap = np.clip(0.93 - dep_ratio, 0.0, None)
    scale = np.minimum(1.0, borrow_cap / np.maximum(obm_ratio + ff_ratio, 1e-12))
    obm_ratio, ff_ratio = obm_ratio * scale, ff_ratio * scale

    loans = assets * loan_ratio
    cards = loans * card_share
    deposits = assets * dep_ratio
    foreign_share = np.where(is_031, u(0.03, 0.25), 0.0)[:, None]
    dep_foreign = deposits * foreign_share
    dep_domestic = deposits - dep_foreign
    obm = assets * obm_ratio
    ff = assets * ff_ratio
    mix = rng.dirichlet([20, 15, 45, 12, 8], n)  # nonint, IB trans, savings, time<=250k, >250k
    dom_card = np.where(is_031, u(0.85, 1.0), 1.0)[:, None]

    avg_assets, avg_loans, avg_cards = _avg(assets), _avg(loans), _avg(cards)
    avg_dep_dom = _avg(dep_domestic)
    avg_ib_trans = avg_dep_dom * mix[:, 1:2]
    avg_savings = avg_dep_dom * mix[:, 2:3]
    avg_time_le = avg_dep_dom * mix[:, 3:4]
    avg_time_gt = avg_dep_dom * mix[:, 4:5]
    avg_ib_foreign = _avg(dep_foreign) * 0.9
    avg_ff, avg_obm = _avg(ff), _avg(obm)
    avg_card_dom = avg_cards * dom_card
    avg_ib_liab = (
        avg_ib_trans + avg_savings + avg_time_le + avg_time_gt + avg_ib_foreign + avg_ff + avg_obm
    )

    # ---- quarterly flows ---------------------------------------------------------------
    card_yield = np.clip(rng.normal(0.17, 0.02, n), 0.10, 0.26)[:, None]
    loan_yield = rng.normal(0.062, 0.007, n)[:, None]
    sec_yield = rng.normal(0.035, 0.005, n)[:, None]
    cof = np.clip(rng.normal(0.022, 0.004, n), 0.005, 0.04)[:, None]
    f_card_int = avg_card_dom * card_yield / 4 * noise(0.02)
    f_int_inc = (
        f_card_int
        + avg_cards * (1 - dom_card) * card_yield / 4
        + (avg_loans - avg_cards) * loan_yield / 4
        + (avg_assets - avg_loans) * 0.85 * sec_yield / 4
    )
    f_int_exp = avg_ib_liab * cof / 4 * noise(0.02)
    f_nii = f_int_inc - f_int_exp

    # RI 5.l = interchange (credit card + debit "bank card") + all other components.
    # Credit card interchange is reported NET of rewards and other contra items (F555 is a
    # net line): at 2025-12-31 the real ratio of F555 to average card loans is about 1-3% for
    # most card specialists, 0 at JPMorgan Chase, -1.0% at Citibank and -2.3% at Goldman
    # Sachs, and +21% at American Express. Hence a net rate that can be ~0 or negative, and
    # disclosure that does not track card-book size.
    credit_ic = rng.normal(cfg.net_card_interchange_mean, cfg.net_card_interchange_sd, n)[:, None]
    debit_ic = u(0.001, 0.004)[:, None]
    avg_transaction = avg_dep_dom * (mix[:, 0:1] + mix[:, 1:2])
    f_ic = (avg_cards * credit_ic + avg_transaction * debit_ic) / 4 * noise(0.05)
    # A quarter of card specialists put no interchange in F555 at all, debit included: 10
    # of the 39 real specialists at 2025-12-31 report it blank or 0 (JPMorgan Chase among
    # them). Their F555 is 0, so the itemization rule withholds it.
    outside_f555 = card_active & (rng.random(n) < cfg.specialist_interchange_outside_f555_share)
    f_ic = np.where(outside_f555[:, None], 0.0, f_ic)
    # Other 5.l components (servicing fees, BOLI, gains, ...) vary widely across banks:
    # heavy-tailed, so for some institutions interchange is a small share of 5.l.
    other_5l_rate = np.clip(0.002 * np.exp(0.9 * rng.standard_normal(n)), 0.0002, 0.03)
    f_other_5l = avg_assets * other_5l_rate[:, None] / 4 * noise(0.10)
    f_other_nonint = avg_assets * u(0.002, 0.006)[:, None] / 4 * noise(0.05)

    f_sal = avg_assets * (u(0.008, 0.016)[:, None] + 0.01 * card_share) / 4 * noise(0.02)
    f_nie = f_sal / u(0.38, 0.55)[:, None]

    rec_share = u(0.10, 0.20)[:, None]
    gross_co_rate = u(0.025, 0.06)[:, None] / (1 - rec_share)
    f_co = avg_cards * gross_co_rate / 4 * noise(0.08)
    f_rec = f_co * rec_share
    f_nco = f_co - f_rec + (avg_loans - avg_cards) * u(0.001, 0.005)[:, None] / 4
    allowance = (loans - cards) * u(0.009, 0.015)[:, None] + cards * u(0.08, 0.12)[:, None]
    prev_allow = np.concatenate([allowance[:, :1], allowance[:, :-1]], axis=1)
    f_prov = f_nco + (allowance - prev_allow)

    # ---- year-to-date, rounded to whole USD thousands (as reported) ---------------------
    def ytd(flow: np.ndarray) -> np.ndarray:
        return np.round(_ytd(flow, quarters))

    card_int_ytd, int_exp_ytd, nii_ytd = ytd(f_card_int), ytd(f_int_exp), ytd(f_nii)
    ic_ytd, other_5l_ytd = ytd(f_ic), ytd(f_other_5l)
    ri5l_ytd = ic_ytd + other_5l_ytd  # identity holds exactly on reported amounts
    nonint_inc_ytd = ri5l_ytd + ytd(f_other_nonint)
    sal_ytd, nie_ytd = ytd(f_sal), ytd(f_nie)
    co_ytd, rec_ytd, prov_ytd = ytd(f_co), ytd(f_rec), ytd(f_prov)
    pretax = f_nii + (f_ic + f_other_5l + f_other_nonint) - f_nie - f_prov
    ni_ytd = ytd(pretax - 0.21 * np.clip(pretax, 0, None))

    # ---- UBPR (computed by "FFIEC" from the same flows) ---------------------------------
    qn = quarters[None, :].astype(float)
    avg_assets_ytd = _ytd(avg_assets, quarters) / qn
    earning_share = u(0.88, 0.95)[:, None]
    nim = 100 * (nii_ytd * 4 / qn) / (avg_assets_ytd * earning_share)
    with np.errstate(invalid="ignore", divide="ignore"):  # 0/0 -> blank, as FFIEC leaves it
        efficiency = 100 * nie_ytd / (nii_ytd + nonint_inc_ytd)

    r_assets = np.round(assets)

    # ---- assemble the bank-quarter panel (emitted quarters only) -----------------------
    keep = slice(burn, n_t)
    cols: dict[str, np.ndarray] = {
        "cr_total_assets": r_assets,
        "cr_total_loans_and_leases": np.round(loans),
        "cr_card_loans": np.round(cards),
        "cr_deposits_domestic": np.round(dep_domestic),
        "cr_deposits_foreign": np.round(dep_foreign),
        "cr_allowance_loans_leases": np.round(allowance),
        "cr_card_pd_30_89": np.round(cards * u(0.010, 0.020)[:, None] * noise(0.10)),
        "cr_card_pd_90_plus": np.round(cards * u(0.007, 0.014)[:, None] * noise(0.10)),
        "cr_card_nonaccrual": np.round(cards * u(0.0, 0.002)[:, None] * noise(0.10)),
        "cr_avg_total_assets": np.round(avg_assets),
        "cr_avg_card_loans": np.round(avg_card_dom),
        "cr_avg_ib_transaction_accounts": np.round(avg_ib_trans),
        "cr_avg_savings_deposits": np.round(avg_savings),
        "cr_avg_time_deposits_le_250k": np.round(avg_time_le),
        "cr_avg_time_deposits_gt_250k": np.round(avg_time_gt),
        "cr_avg_ib_deposits_foreign": np.round(avg_ib_foreign),
        "cr_avg_fed_funds_purchased_repos": np.round(avg_ff),
        "cr_avg_other_borrowed_money": np.round(avg_obm),
        "cr_interest_income_card_loans": card_int_ytd,
        "cr_total_interest_expense": int_exp_ytd,
        "cr_net_interest_income": nii_ytd,
        "cr_provisions_for_credit_losses": prov_ytd,
        "cr_other_noninterest_income": ri5l_ytd,
        "cr_total_noninterest_income": nonint_inc_ytd,
        "cr_salaries_and_benefits": sal_ytd,
        "cr_total_noninterest_expense": nie_ytd,
        "cr_net_income": ni_ytd,
        "cr_fte_employees": np.maximum(1, np.round(assets / u(4_000, 9_000)[:, None])),
        "cr_card_chargeoffs": co_ytd,
        "cr_card_recoveries": rec_ytd,
        "cr_interchange_fees": ic_ytd,
        "ubpr_net_interest_margin": np.round(nim, 2),
        "ubpr_efficiency_ratio": np.round(efficiency, 2),
    }
    # ---- missingness: the dictionary's rules, evaluated by the public evaluator on the
    # true values over the full history (burn-in included). Where the history cannot
    # determine the rule (undetermined), the generator emits the value: an institution
    # that cannot show it is exempt reports.
    true_long = pd.DataFrame(
        {
            "rssd_id": np.repeat(rssd, n_t),
            "report_date": np.tile(dates.to_numpy(), n),
            "filing_form": np.repeat(form, n_t),
            **{ident: arr.reshape(-1) for ident, arr in cols.items()},
        }
    )
    reported = {
        ident: rule_status(rule, true_long).to_numpy(dtype=bool, na_value=True).reshape(n, n_t)
        for ident, rule in _CONDITIONAL.items()
    }
    for ident, mask in reported.items():
        cols[ident] = np.where(mask, cols[ident], np.nan)
    for ident in _FOREIGN_ONLY:  # structurally absent on the FFIEC 041
        cols[ident] = np.where(is_031[:, None], cols[ident], np.nan)

    emitted = dates[keep]
    n_q = len(emitted)
    frame: dict[str, object] = {
        "rssd_id": np.repeat(rssd, n_q).astype("int64"),
        "report_date": np.tile(emitted.to_numpy(), n),
        "institution_name": np.repeat([f"Synthetic Bank {r}" for r in rssd], n_q),
        "filing_form": np.repeat(form, n_q),
    }
    for ident, arr in cols.items():
        flat = arr[:, keep].reshape(-1)
        frame[ident] = (
            flat.astype("float64")
            if ident.startswith("ubpr_")
            else pd.array(np.where(np.isnan(flat), np.nan, flat), dtype="Float64").astype("Int64")
        )
    bank = pd.DataFrame(frame)[list(BANK_QUARTER_COLUMNS)]
    bank["institution_name"] = bank["institution_name"].astype("str")
    bank["filing_form"] = bank["filing_form"].astype("str")

    truth = pd.DataFrame(
        {
            "rssd_id": bank["rssd_id"],
            "report_date": bank["report_date"],
            "card_active": np.repeat(card_active, n_q),
            "true_interchange_ytd": ic_ytd[:, keep].reshape(-1).astype("int64"),
            "true_other_5l_components_ytd": other_5l_ytd[:, keep].reshape(-1).astype("int64"),
            "true_avg_other_borrowed_money": np.round(avg_obm[:, keep]).reshape(-1).astype("int64"),
            **{f"reported__{ident}": mask[:, keep].reshape(-1) for ident, mask in reported.items()},
        }
    )
    history = pd.DataFrame(
        {
            "rssd_id": np.repeat(rssd, n_t).astype("int64"),
            "report_date": np.tile(dates.to_numpy(), n),
            "filing_form": np.repeat(form, n_t),
            "cr_total_assets": r_assets.reshape(-1).astype("int64"),
        }
    )

    tccp = _generate_tccp(rng, rssd, card_active, cards[:, keep], emitted)
    return SyntheticPanel(bank, tccp), GroundTruth(truth, history)


def _generate_tccp(
    rng: np.random.Generator,
    rssd: np.ndarray,
    card_active: np.ndarray,
    cards: np.ndarray,
    dates: pd.DatetimeIndex,
) -> pd.DataFrame:
    """Semiannual product-level survey: the 25 largest card issuers plus a sample."""
    n = rssd.size
    sampled = rng.random(n) < 0.15
    n_products = np.where(card_active, 3 + rng.poisson(4, n), 1 + rng.poisson(1, n))
    fee_p = np.where(card_active, 0.35, 0.10)
    fees = np.array([39, 59, 95, 99, 150, 250, 395, 550, 695])
    products = []
    for i in range(n):
        for k in range(n_products[i]):
            annual = rng.random() < fee_p[i]
            products.append(
                (
                    i,
                    f"Card Product {k + 1:02d}",
                    float(np.clip(rng.normal(0.245, 0.04), 0.08, 0.36)),
                    ("Annual; Other" if rng.random() < 0.05 else "Annual") if annual else None,
                    int(rng.choice(fees)) if annual else None,
                )
            )
    rows = []
    for t, date in enumerate(dates):
        if date.month not in (6, 12):
            continue
        holders = np.flatnonzero(cards[:, t] > 0)
        top = holders[np.argsort(-cards[holders, t], kind="stable")[:25]]
        surveyed = set(top.tolist()) | set(np.flatnonzero(sampled & (cards[:, t] > 0)).tolist())
        for i, name, apr, fee_type, fee in products:
            if i not in surveyed:
                continue
            # 999 = "not offered to this credit tier"; appears in the release as 9.99.
            value = 9.99 if rng.random() < 0.04 else round(apr + rng.normal(0, 0.003), 4)
            rows.append((f"Synthetic Bank {rssd[i]}", name, date, value, fee_type, fee))
    df = pd.DataFrame(rows, columns=list(TCCP_COLUMNS))
    df["tccp_institution_name"] = df["tccp_institution_name"].astype("str")
    df["tccp_product_name"] = df["tccp_product_name"].astype("str")
    df["tccp_report_date"] = pd.to_datetime(df["tccp_report_date"])
    df["tccp_purchase_apr_median"] = df["tccp_purchase_apr_median"].astype("float64")
    df["tccp_periodic_fee_type"] = (
        df["tccp_periodic_fee_type"].astype("str").where(df["tccp_periodic_fee_type"].notna(), None)
    )
    df["tccp_annual_fee"] = pd.array(df["tccp_annual_fee"], dtype="Int64")
    return df.sort_values(
        ["tccp_report_date", "tccp_institution_name", "tccp_product_name"], kind="stable"
    ).reset_index(drop=True)


def tccp_rssd(tccp_products: pd.DataFrame) -> dict[str, int]:
    """The synthetic crosswalk: each surveyed "Synthetic Bank <rssd>" maps to its RSSD ID, as
    a reviewed crosswalk row would. The join never reads the name itself."""
    names = tccp_products["tccp_institution_name"].unique()
    return {n: int(n.rsplit(" ", 1)[1]) for n in names}


# ---- CSV round trip (the committed fixture) ------------------------------------------
BANK_FIXTURE = "synthetic_bank_quarters.csv"
TCCP_FIXTURE = "synthetic_tccp_products.csv"


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, lineterminator="\n", date_format="%Y-%m-%d").encode("utf-8")


def read_bank_quarters_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["report_date"], dtype={"institution_name": "str"})
    for ident in df.columns:
        if ident.startswith("cr_"):
            df[ident] = df[ident].astype("Int64")
    return df


def read_tccp_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["tccp_report_date"])
    df["tccp_annual_fee"] = df["tccp_annual_fee"].astype("Int64")
    return df


def fixture_config() -> GeneratorConfig:
    return GeneratorConfig(n_institutions=30, n_quarters=8)


def write_fixtures(directory: Path = FIXTURE_DIR) -> None:
    panel, _ = generate(FIXTURE_SEED, fixture_config())
    directory.mkdir(parents=True, exist_ok=True)
    (directory / BANK_FIXTURE).write_bytes(to_csv_bytes(panel.bank_quarters))
    (directory / TCCP_FIXTURE).write_bytes(to_csv_bytes(panel.tccp_products))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write-fixtures", action="store_true")
    if parser.parse_args().write_fixtures:
        write_fixtures()
        print(f"wrote fixtures to {FIXTURE_DIR}")
