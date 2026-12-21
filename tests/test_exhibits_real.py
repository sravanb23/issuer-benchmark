"""M9 on the real twelve quarters (local only: skipped when the CDR files are not cached).

Builds the exhibit bundle from the cached Call Report and UBPR files with few resamples:
the assertions are about membership, gate states and gaps, not interval widths."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import pytest

from issuer_benchmark.exhibits.bundle import Bundle, build_bundle
from issuer_benchmark.exhibits.render import exhibit_set, peer_grouping, rank_migration
from issuer_benchmark.peers.validate import load_ubpr_peer_groups
from issuer_benchmark.sources import assemble_panel
from issuer_benchmark.sources.backfill import quarter_range
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.exclusions import read_exclusions
from issuer_benchmark.sources.ubpr import load_ubpr

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
EXCLUSIONS = Path(__file__).resolve().parents[1] / "docs" / "exclusions.csv"
TARGET = "2025-12-31"
FLAGSTAR = 694904
QUARTERS = [d.date().isoformat() for d in quarter_range("2023-03-31", TARGET)]
# The UBPR four-period file is one per year, cached under that year's December.
_CACHED = all(Cache(RAW).latest("call_report", q) for q in QUARTERS) and all(
    Cache(RAW).latest("ubpr", f"{y}-12-31") for y in ("2023", "2024", "2025")
)

pytestmark = pytest.mark.skipif(not _CACHED, reason="the twelve quarters are not cached")


@cache
def real() -> Bundle:
    c, policy = Cache(RAW), RefreshPolicy.offline(accept_stale=True)
    panels = {}
    for q in QUARTERS:
        cr, _ = load_call_report(q, c, policy)
        ub, _ = load_ubpr(q, c, policy)
        panels[q] = assemble_panel(cr, ub).frame
    uv = c.latest("ubpr", TARGET)
    assert uv is not None
    return build_bundle(
        panels,
        load_ubpr_peer_groups(uv.path, TARGET),
        target=TARGET,
        exclusions=read_exclusions(EXCLUSIONS),
        also=[FLAGSTAR],
        resamples=200,
    )


def test_the_card_cluster_and_the_four_banks_ubpr_classifies_elsewhere() -> None:
    b = real()
    members = b.banks[b.banks["cluster"] == b.meta["card_cluster"]]
    assert len(members) == 14
    card = members["ubpr_group"].str.startswith("X")
    assert int(card.sum()) == 10 == int(b.banks["ubpr_group"].str.startswith("X").sum())
    elsewhere = {b.name(int(r)): g for r, g in members.loc[~card, ["rssd_id", "ubpr_group"]]
                 .itertuples(index=False)}  # fmt: skip
    assert sorted(elsewhere.values()) == ["C2", "C4", "C6", "S101"]
    named = " | ".join(elsewhere).upper()
    for bank in ("TD BANK USA", "USAA", "VARO", "1ST FINANCIAL"):
        assert bank in named
    e = peer_grouping(b)
    assert e.table["ubpr_classifies_elsewhere"].sum() == 4


def test_every_gated_metric_is_underpowered_for_every_card_cluster_bank() -> None:
    b = real()
    members = b.banks[b.banks["cluster"] == b.meta["card_cluster"]]["rssd_id"]
    for rssd in members:
        card = b.card(int(rssd), "cluster")
        gated = card[card["gate"] != "DESCRIPTOR"]
        assert set(gated["gate"]) <= {"UNDERPOWERED", "NO_VALUE"}, rssd
    rssd = int(members.iloc[0])
    for e in exhibit_set(b, rssd, "cluster", "return_on_assets"):
        assert set(e.states) <= {"UNDERPOWERED", "DESCRIPTOR", "NO_VALUE", "NOT_A_METRIC"}


def test_flagstar_has_two_gaps_and_no_carried_rank() -> None:
    b = real()
    for peers in ("cluster", "knn"):
        t = rank_migration(b, FLAGSTAR, peers, "return_on_assets").table.set_index("report_date")
        assert len(t) == 12
        assert t.index[t["rank"].isna()].tolist() == ["2023-09-30", "2024-06-30"]
        assert (
            t.loc[["2023-09-30", "2024-06-30"], "why_missing"]
            .str.contains("foreign_office_blank")
            .all()
        )


def test_the_bundle_records_three_exclusions_and_three_interchange_points() -> None:
    b = real()
    assert len(b.exclusions) == 3
    assert sorted(b.interchange["report_date"].unique()) == [
        "2023-12-31",
        "2024-12-31",
        "2025-12-31",
    ]
