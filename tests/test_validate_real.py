"""M8, local only: the validator recomputes real figures from the real pipeline.

Pins two things on 2025-12-31: every figure the fact sheet offers for a megabank validates
(the generator's formatting sits inside the tolerances), and the validator reproduces a
figure already reported in M6.2: JPMorgan's return on assets is +24 bp above its cluster
median, a material gap. No narrative is written here; that is M10's.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from issuer_benchmark.narrative.validate import FailureKind, validate
from issuer_benchmark.sources.base import Cache

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
DATE = "2025-12-31"
JPM = 852218
_CACHED = all(Cache(RAW).latest(s, DATE) for s in ("call_report", "ubpr"))


@pytest.mark.skipif(not _CACHED, reason="2025-12-31 Call Report and UBPR not cached in data/raw")
def test_real_figures_recompute_and_an_m6_2_figure_is_reproduced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from issuer_benchmark.narrative.draft import fact_sheet
    from issuer_benchmark.narrative.validate import real_context

    monkeypatch.chdir(RAW.parents[1])  # Cache() defaults to data/raw under the working dir
    ctx = real_context(DATE)
    sheet = fact_sheet(ctx, JPM, DATE)
    markers = re.findall(r"\[[^\[\]]+\]\{fig [^}]+\}", sheet.body)
    report = validate("; ".join(markers), ctx)
    assert report.ok, report.render()

    roa = (
        "[+24 bp]{fig metric=return_on_assets rssd=852218 period=2025-12-31 "
        "stat=gap_to_median peers=cluster unit=bp}"
    )
    claim = (
        f"[at {roa}, materially above its peers]{{claim kind=material metric=return_on_assets "
        "rssd=852218 period=2025-12-31 peers=cluster dir=above}"
    )
    assert validate(claim, ctx).ok
    wrong = validate(roa.replace("+24 bp", "+26 bp"), ctx)
    assert [f.kind for f in wrong.failures] == [FailureKind.FIGURE_MISMATCH]
