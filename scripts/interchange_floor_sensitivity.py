"""Sensitivity of interchange_yield to its materiality floor, on one real quarter.

    python scripts/interchange_floor_sensitivity.py [--date 2025-12-31]

Reads the cached Call Report and UBPR for the date (data/raw, offline; nothing is
fetched) and, for each floor below, recomputes interchange_yield through the unchanged
M3 compute path with only the metric's eligibility replaced by
``interchange_eligibility(floor)``. Prints a markdown table. Nothing is filtered,
winsorized or replaced: negative yields stay in every statistic.

The floors are fixed here in advance; the table reports what each produces.
"""

from __future__ import annotations

import argparse
import dataclasses
from fractions import Fraction

import numpy as np

from issuer_benchmark.metrics import METRICS
from issuer_benchmark.metrics.compute import compute_metrics
from issuer_benchmark.metrics.dictionary import (
    INTERCHANGE_FLOOR,
    MaterialityFloor,
    interchange_eligibility,
)
from issuer_benchmark.sources import assemble_bank_quarters
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.ubpr import load_ubpr

# (label, floor). The first row is the M3.1 eligibility (any card balance): the smallest
# floor the Condition machinery allows stands in for "no floor" (1 thousand dollars of card
# loans and 1 part in a million of loans, both below every real card holder's values).
FLOORS: tuple[tuple[str, MaterialityFloor], ...] = (
    ("none (M3.1: avg card loans > 0)", MaterialityFloor(1, Fraction(1, 1_000_000))),
    ("$10M and 1%", MaterialityFloor(10_000, Fraction(1, 100))),
    ("$100M and 5% (default)", INTERCHANGE_FLOOR),
    ("$1B and 10%", MaterialityFloor(1_000_000, Fraction(10, 100))),
    ("$1B and 20%", MaterialityFloor(1_000_000, Fraction(20, 100))),
)


def _rank_corr(x: np.ndarray, y: np.ndarray) -> float:
    rx = np.argsort(np.argsort(x)).astype(float)
    ry = np.argsort(np.argsort(y)).astype(float)
    return float(np.corrcoef(rx, ry)[0, 1])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", default="2025-12-31")
    date = ap.parse_args().date
    cache, policy = Cache(), RefreshPolicy.offline(accept_stale=True)
    cr, cv = load_call_report(date, cache, policy)
    ub, uv = load_ubpr(date, cache, policy)
    bank = assemble_bank_quarters(cr, ub)
    share = (
        bank["cr_card_loans"].astype("float64")
        / bank["cr_total_loans_and_leases"].astype("float64")
    ).to_numpy()
    print(f"Real quarter {date}: Call Report vintage {cv.sha256[:12]}, UBPR {uv.sha256[:12]}\n")
    print(
        "| floor (card loans and card share of loans) | eligible | contributing | "
        "disclosure coverage | median yield | Q1 | Q3 | rank corr. with card share | "
        "negative yields |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    for label, floor in FLOORS:
        metric = dataclasses.replace(
            METRICS["interchange_yield"], eligibility=interchange_eligibility(floor)
        )
        r = compute_metrics(bank, metrics={"interchange_yield": metric}).frame
        r = r.set_index("rssd_id").reindex(bank["rssd_id"])
        eligible = (r["null_reason"].fillna("") != "NOT_APPLICABLE").to_numpy(dtype=bool)
        value = r["value"].to_numpy(dtype="float64", na_value=np.nan)
        contributing = ~np.isnan(value)
        v, s = value[contributing], share[contributing]
        corr = _rank_corr(v, s) if len(v) > 2 else float("nan")
        q1, med, q3 = np.percentile(v, [25, 50, 75]) if len(v) else (np.nan,) * 3
        print(
            f"| {label} | {int(eligible.sum())} | {int(contributing.sum())} | "
            f"{contributing.sum() / eligible.sum():.1%} | {med:.2%} | {q1:.2%} | {q3:.2%} | "
            f"{corr:+.2f} | {int((v < 0).sum())} |"
        )


if __name__ == "__main__":
    main()
