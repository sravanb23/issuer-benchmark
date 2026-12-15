"""Peer-grouping features: asset scale, funding mix, portfolio concentration.

Every feature is computable for (nearly) every bank, so the clustering covers the bank
population rather than a subset of it. A metric available for 16% of banks would produce
a clustering of those 16%.

=====================  ==========================================  ======================
family                 feature                                     source
=====================  ==========================================  ======================
asset scale            ``log_total_assets``  ln(total assets)      metric total_assets
funding mix            ``deposits_to_assets``                      metric deposits_to_assets
portfolio concentr.    ``card_share_of_loans``                     metric card_share_of_loans
portfolio concentr.    ``loans_to_assets``   RC-C I 12 / RC 12     verified fields
=====================  ==========================================  ======================

Design rule: cluster on structural characteristics, never on performance outcomes. A peer
group built partly on an outcome controls away the very gap a later decomposition is meant
to explain. Rejected as outcomes: ``cost_of_funds`` (it is also null for every bank under
the other-borrowed-money size test) and ``noninterest_income_to_avg_assets``. The funding
family is therefore deposits_to_assets alone. ``interchange_yield`` is not used either: it
is an outcome, and only 29 banks are eligible for it. See docs/methodology.md.

Asset scale enters as a log because total assets are heavy right-tailed: on the level, a
handful of megabanks would dominate every distance.

A bank missing any feature is excluded, counted, and the missing feature named. Nothing
is imputed.

Standardization is a z-score: each feature minus its mean over the included banks,
divided by its population standard deviation (ddof=0). Distances are computed on the
standardized matrix only.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from issuer_benchmark.metrics.compute import compute_metrics
from issuer_benchmark.metrics.dictionary import Metric

__all__ = [
    "FEATURES",
    "LOAN_MIX_FEATURE",
    "FeatureSet",
    "Scaler",
    "build_features",
    "standardize",
]

FEATURES: dict[str, str] = {
    "log_total_assets": "asset scale",
    "deposits_to_assets": "funding mix",
    "card_share_of_loans": "portfolio concentration",
    "loans_to_assets": "portfolio concentration",
}
# Fifth feature (M5.1), added only when a loan mix is supplied.
LOAN_MIX_FEATURE = ("loan_mix_hhi", "portfolio concentration")
_FROM_METRICS = ("total_assets", "deposits_to_assets", "card_share_of_loans")


@dataclass(frozen=True)
class FeatureSet:
    """Features for the included banks, and every excluded bank with its reason."""

    features: pd.DataFrame  # index rssd_id, columns FEATURES, no nulls
    names: pd.Series  # index rssd_id -> institution_name (included banks)
    excluded: pd.DataFrame  # rssd_id, institution_name, missing_features
    report_date: pd.Timestamp


@dataclass(frozen=True)
class Scaler:
    """z-score parameters, kept so the scaling applied is visible and reproducible."""

    mean: pd.Series
    std: pd.Series

    def transform(self, frame: pd.DataFrame) -> np.ndarray:
        return ((frame[self.mean.index] - self.mean) / self.std).to_numpy(dtype="float64")


def standardize(features: pd.DataFrame) -> tuple[np.ndarray, Scaler]:
    """z-score every column over the rows given; raises on a constant column."""
    mean = features.mean()
    std = features.std(ddof=0)
    if (std == 0).any() or std.isna().any():
        raise ValueError(f"cannot standardize constant features: {list(std.index[std == 0])}")
    scaler = Scaler(mean=mean, std=std)
    return scaler.transform(features), scaler


def build_features(
    bank_quarters: pd.DataFrame, *, loan_mix: pd.DataFrame | None = None
) -> FeatureSet:
    """Features for one report date. Metrics come from the unchanged compute path.

    With ``loan_mix`` (sources.call_report.parse_loan_mix: gross loans by verified RC-C Part I
    category, per RSSD ID) a fifth feature is added, ``loan_mix_hhi``: the Herfindahl index
    of the category shares of gross loans, sum(share_i^2), from 1/17 (evenly spread) to 1
    (a monoline). A bank with no loans has no loan mix and is excluded, never given a value.
    """
    dates = bank_quarters["report_date"].unique()
    if len(dates) != 1:
        raise ValueError("peer features are built for exactly one report date")
    results = compute_metrics(bank_quarters, metrics=_metric_subset()).frame
    wide = results.pivot(index="rssd_id", columns="metric", values="value")
    bank = bank_quarters.set_index("rssd_id")
    wide = wide.reindex(bank.index)

    def as_float(s: pd.Series) -> pd.Series:
        return s.astype("Float64").astype("float64")

    assets = as_float(wide["total_assets"])
    loans = as_float(bank["cr_total_loans_and_leases"])
    total = as_float(bank["cr_total_assets"])
    with np.errstate(divide="ignore", invalid="ignore"):
        frame = pd.DataFrame(
            {
                "log_total_assets": np.log(assets.where(assets > 0)),
                "deposits_to_assets": as_float(wide["deposits_to_assets"]),
                "card_share_of_loans": as_float(wide["card_share_of_loans"]),
                "loans_to_assets": (loans / total).where(total > 0),
            },
            index=bank.index,
        )
    columns = list(FEATURES)
    if loan_mix is not None:
        mix = loan_mix.reindex(bank.index).astype("float64")
        gross = mix.sum(axis=1)
        shares = mix.div(gross.where(gross > 0), axis=0)
        frame["loan_mix_hhi"] = (shares**2).sum(axis=1, min_count=1).where(gross > 0)
        columns.append("loan_mix_hhi")
    frame = frame.replace([np.inf, -np.inf], np.nan)
    missing = frame.isna()
    bad = missing.any(axis=1)
    excluded = pd.DataFrame(
        {
            "rssd_id": frame.index[bad],
            "institution_name": bank.loc[bad, "institution_name"].to_numpy(),
            "missing_features": [
                ", ".join(c for c in columns if missing.at[i, c]) for i in frame.index[bad]
            ],
        }
    )
    kept = frame[~bad]
    return FeatureSet(
        features=kept[columns],
        names=bank.loc[kept.index, "institution_name"],
        excluded=excluded.reset_index(drop=True),
        report_date=pd.Timestamp(dates[0]),
    )


def _metric_subset() -> dict[str, Metric]:
    from issuer_benchmark.metrics import METRICS

    return {k: METRICS[k] for k in _FROM_METRICS}
