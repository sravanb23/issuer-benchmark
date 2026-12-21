"""A small synthetic twelve-quarter pipeline for the M9 exhibit tests (no network, no real
data). Banks come from ``tests.synthetic.generate`` with more card specialists than the real
population, so the panel has a card cluster. UBPR-style groups are assigned by a fixed
rule: card specialists (card loans over half of loans and loans over half of assets) are
X201, every other bank goes to a size band. Banks with a large card book that miss one
cut-off land in a size band: the "classified elsewhere" case the peer-grouping exhibit names.
"""

from __future__ import annotations

from dataclasses import replace
from functools import cache

import numpy as np
import pandas as pd

from issuer_benchmark.exhibits.bundle import Bundle, build_bundle
from issuer_benchmark.sources.exclusions import Exclusion
from tests.synthetic import GeneratorConfig, generate

SEED = 20261215
RESAMPLES = 200
TARGET = "2025-12-31"


def ubpr_groups(panel: pd.DataFrame) -> pd.Series:
    p = panel.set_index("rssd_id")
    a = p["cr_total_assets"].astype("float64")
    loans = p["cr_total_loans_and_leases"].astype("float64")
    card = p["cr_card_loans"].astype("float64")
    share = (card / loans).fillna(0.0)
    size = np.select(
        [a >= 10_000_000, a >= 1_000_000, a >= 300_000, a >= 100_000],
        ["C2", "C3", "C4", "C5"],
        default="C6",
    )
    group = np.where((share > 0.5) & (loans / a > 0.5), "X201", size)
    return pd.Series(group, index=p.index, name="ubpr_peer_group")


GAP_QUARTERS = ("2023-09-30", "2024-06-30")  # like Flagstar: two excluded quarters


@cache
def _raw_panels() -> dict[str, pd.DataFrame]:
    cfg = replace(GeneratorConfig(), n_institutions=400, specialist_share_of_holders=0.25)
    panel, _ = generate(SEED, cfg)
    bq = panel.bank_quarters
    return {
        d.date().isoformat(): g.reset_index(drop=True)
        for d, g in bq.groupby("report_date", sort=True)
    }


def gapped_bank() -> int:
    """The UBPR card specialist with the largest card share: in the card cluster."""
    t = _raw_panels()[TARGET].set_index("rssd_id")
    share = t["cr_card_loans"].astype("float64") / t["cr_total_loans_and_leases"].astype("float64")
    return int(share.idxmax())


def excluded() -> list[Exclusion]:
    name = str(_raw_panels()[TARGET].set_index("rssd_id").at[gapped_bank(), "institution_name"])
    return [
        Exclusion(gapped_bank(), q, name, "foreign_office_blank", "synthetic", {"x": 1})
        for q in GAP_QUARTERS
    ]


def exclusions() -> list[dict[str, str]]:
    return [e.row() for e in excluded()]


@cache
def panels() -> dict[str, pd.DataFrame]:
    """The synthetic panels with ``gapped_bank`` removed from ``GAP_QUARTERS``, as the
    loader removes an excluded bank-quarter."""
    out = dict(_raw_panels())
    for q in GAP_QUARTERS:
        out[q] = out[q][out[q]["rssd_id"] != gapped_bank()].reset_index(drop=True)
    return out


@cache
def bundle() -> Bundle:
    ps = panels()
    return build_bundle(
        ps,
        ubpr_groups(ps[TARGET]),
        target=TARGET,
        exclusions=exclusions(),
        seed=SEED,
        resamples=RESAMPLES,
    )
