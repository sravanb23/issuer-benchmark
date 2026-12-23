"""The README's headline figures against the findings file of the run that produced them.

Local only: skipped unless ``issuer-benchmark run`` has written
``data/processed/run/findings.json`` from the cached real data (agency files are not committed).
Each figure is formatted from the file at the precision the README writes, and the README
must contain it, so an edit to either that is not made to both fails here."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FINDINGS = ROOT / "data" / "processed" / "run" / "findings.json"
STABILITY = ROOT / "data" / "processed" / "card_cluster_stability.json"
README = ROOT / "README.md"

TD, USAA, VARO, FIRST_FIN, SYNCHRONY = 2121196, 619877, 5518023, 526452, 1216022


@pytest.mark.skipif(not FINDINGS.exists(), reason="no real run in data/processed/run")
def test_every_readme_headline_figure_is_the_runs() -> None:
    f = json.loads(FINDINGS.read_text("utf-8"))
    text = README.read_text("utf-8")
    peer = f["peer_grouping"]
    card = peer["card_cluster"]
    members = {m["rssd_id"]: m for m in card["members"]}
    dist = f["distance_scale"]
    syn = dist["institutions"][str(SYNCHRONY)]
    issuers, everyone = f["decompositions"]["issuers"], f["decompositions"]["all_banks"]

    assert f["target"] == "2025-12-31" and len(f["quarters"]) == 12
    by_k = peer["card_cluster_membership_by_k"]
    assert peer["k"] == 21 and by_k["9"] == by_k["21"]
    assert card["ubpr_specialists_inside"] == len(peer["ubpr_card_specialists"]) == 10
    assert members[TD]["ubpr_group"] == "C2" and members[USAA]["ubpr_group"] == "S101"
    assert members[VARO]["ubpr_group"] == "C6" and members[FIRST_FIN]["ubpr_group"] == "C4"
    assert not issuers["decomposed"] and not everyone["gap_excludes_zero"]

    expected = [
        f"{peer['clustered']:,} banks",
        f"One {card['size']}-bank cluster holds all {card['ubpr_specialists_inside']}",
        f"{members[TD]['card_share_of_loans']:.1%} of its loans in cards",
        f"loans are {members[TD]['loans_to_assets']:.0%} of assets",
        f"**USAA FSB** ({members[USAA]['card_share_of_loans']:.1%} cards",
        f"**Varo** ({members[VARO]['card_share_of_loans']:.1%}, C6)",
        f"USA** ({members[FIRST_FIN]['card_share_of_loans']:.1%}, C4)",
        f"ARI {peer['agreement_with_ubpr']['ari']:.3f}",
        f"Each member has {card['size'] - 1} peers",
        f"20th-nearest neighbour is {dist['median_rank_distance']:.2f} away",
        f"*nearest* is\n  {syn['nearest']:.2f} away, "
        f"{syn['nearest_over_median_rank_distance']:.1f} times",
        f"its 20th is {syn['rank_distance']:.2f} away, "
        f"{syn['rank_distance_over_median']:.0f} times",
        f"Of {issuers['card_issuers']} card issuers, {issuers['n_a']} are mid-size",
        f"and {issuers['n_b']} are large",
        f"{everyone['n_a']} mid-size\nbanks against {everyone['n_b']} large",
        f"{everyone['mean_a']:.2f}% against {everyone['mean_b']:.2f}%",
        f"+{everyone['gap']:.2f} pp",
        f"{everyone['gap_low']:.2f} to +{everyone['gap_high']:.2f} pp".replace("-", "−"),
        f"({len(f['vintages'])} for this finding)",
        "**Three bank-quarters are excluded**" if f["exclusions"]["count"] == 3 else "?",
    ]
    pr = f["pricing"]
    apr, fee = pr["metrics"]["median_purchase_apr"], pr["metrics"]["annual_fee_prevalence"]
    both = [
        r
        for r, v in apr["card_cluster"].items()
        if v["value"] is not None and fee["card_cluster"][r]["value"] is not None
    ]
    expected += [
        f"resolves {pr['resolved_to_panel_banks']} of {pr['tccp_institutions']} respondents",
        f"{pr['card_loan_share_resolved']:.1%} of Call Report card",
        f"the other {pr['unmatched']['credit_unions']} are credit unions",
        f"{apr['banks_with_value']} values (median {apr['distribution']['median']:.2f}%)",
        f"annual-fee prevalence has {fee['banks_with_value']}",
        f"{len(both)} of the {card['size']} card-cluster banks carry both",
        f"{len(both)} of the {card['size']} specialists are surveyed",
    ]
    # the descriptive exhibit: one row per card-cluster bank, values as in findings.json
    for r in both:
        a, b = apr["card_cluster"][r]["value"], fee["card_cluster"][r]["value"]
        expected.append(f"| {a:.2f}% | {b:.1%} |")
    unsurveyed = len(apr["card_cluster"]) - len(both)
    assert text.count("| not surveyed | not surveyed |") == unsurveyed
    if STABILITY.exists():  # scripts/card_cluster_stability.py, on the same cache
        sweep = json.loads(STABILITY.read_text("utf-8"))["by_k"]
        same = [int(k) for k, v in sweep.items() if v["members"] == by_k["21"]]
        lo, hi = min(same), max(same)
        assert same == list(range(lo, hi + 1))  # one contiguous range
        expected.append(f"same 14\n  banks at every k from {lo} to {hi}")
    missing = [e for e in expected if e not in text]
    assert not missing, missing
