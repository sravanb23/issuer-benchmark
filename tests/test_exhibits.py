"""M9 acceptance: the exhibit set, the deck and the workbench, on a synthetic twelve-quarter
pipeline (tests.exhibit_helpers). No test here touches the network: the test-wide socket
ban applies, and the one test that starts the dashboard may reach 127.0.0.1 only."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import socket
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from issuer_benchmark import cli
from issuer_benchmark.exhibits import pipeline
from issuer_benchmark.exhibits.bundle import INTERCHANGE_METRICS, PEER_DEFINITIONS, Bundle
from issuer_benchmark.exhibits.deck import DIGEST_PREFIX, build_deck, deck_exhibits
from issuer_benchmark.exhibits.render import (
    GATE_STATES,
    exhibit_set,
    oaxaca_split,
    quartile_position,
    rank_migration,
    scorecard,
)
from issuer_benchmark.metrics.dictionary import METRICS
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from tests.exhibit_helpers import (
    GAP_QUARTERS,
    RESAMPLES,
    SEED,
    TARGET,
    bundle,
    excluded,
    gapped_bank,
    panels,
    ubpr_groups,
)

EXHIBITS = Path(__file__).resolve().parents[1] / "src" / "issuer_benchmark" / "exhibits"
VERDICTS = {"SIGNIFICANT_AND_LARGE", "SIGNIFICANT_BUT_SMALL", "NOT_SIGNIFICANT"}
NO_FINDING = {"UNDERPOWERED", "DESCRIPTOR", "NO_VALUE", "NOT_A_METRIC"}


@pytest.fixture(scope="module")
def b() -> Bundle:
    return bundle()


def _card_cluster_bank(b: Bundle) -> int:
    members = b.banks[b.banks["cluster"] == b.meta["card_cluster"]]["rssd_id"]
    return int(members.iloc[0])


def _descriptors(b: Bundle) -> list[str]:
    return [m for m in b.card(b.institutions[0], "cluster").index
            if METRICS[m].higher_is_better is None]  # fmt: skip


# ---- 2. an underpowered institution renders without implying a finding ---------------------
def test_every_exhibit_renders_for_a_card_cluster_bank_without_implying_a_finding(
    b: Bundle,
) -> None:
    rssd = _card_cluster_bank(b)
    card = b.card(rssd, "cluster")
    size = int((b.banks["cluster"] == b.meta["card_cluster"]).sum())
    assert size - 1 < b.meta["min_contributors"]  # the card cluster is too small to test
    gated = card[card["gate"] != "DESCRIPTOR"]
    assert set(gated["gate"]) <= {"UNDERPOWERED", "NO_VALUE"}
    assert (gated["gate"] == "UNDERPOWERED").any()

    for e in exhibit_set(b, rssd, "cluster", "return_on_assets"):
        assert e.png.startswith(b"\x89PNG") and len(e.png) > 10_000, e.key
        assert set(e.states) <= NO_FINDING, (e.key, e.states)
        assert "Period" in e.caption and "overage" in e.caption, e.key  # period and coverage

    t = scorecard(b, rssd, "cluster").table.set_index("metric")
    under = t.loc[gated.index[gated["gate"] == "UNDERPOWERED"]]
    assert (under["gate"] == GATE_STATES["UNDERPOWERED"].label).all()
    assert (under["gap"] == "").all()  # no gap
    assert under["percentile_rank"].isna().all()  # no position
    assert (under["rank_interval"] == "").all()  # no interval
    # The quartile exhibit names the state and carries no quartile or interval.
    q = quartile_position(b, rssd, "cluster", "return_on_assets")
    assert q.states == ("UNDERPOWERED",)
    # The Oaxaca exhibit has no decomposition to show and says so.
    o = oaxaca_split(b)
    assert not b.meta["oaxaca"]["decomposed"] and o.states == ("UNDERPOWERED",)


# ---- 3. a descriptor never renders with a gate verdict --------------------------------------
def test_a_descriptor_never_renders_with_a_gate_verdict(b: Bundle) -> None:
    desc = _descriptors(b)
    assert desc
    assert not GATE_STATES["DESCRIPTOR"].verdict
    for rssd in b.institutions:
        for peers in PEER_DEFINITIONS:
            card = b.card(rssd, peers)
            assert (card.loc[desc, "gate"] == "DESCRIPTOR").all()
            assert card.loc[desc, ["gap", "ci_low", "ci_high", "p_value"]].isna().all().all()
    rssd = b.institutions[0]
    for peers in PEER_DEFINITIONS:
        t = scorecard(b, rssd, peers).table.set_index("metric").loc[desc]
        assert (t["gate"] == GATE_STATES["DESCRIPTOR"].label).all()
        assert (t["gap"] == "").all()
        for m in desc:
            assert quartile_position(b, rssd, peers, m).states == ("DESCRIPTOR",)
            assert rank_migration(b, rssd, peers, m).states == ("DESCRIPTOR",)


# ---- 4. deck figures and app figures are the same bytes -------------------------------------
def _deck_figures(path: Path) -> tuple[list[str], list[str]]:
    blobs, noted = [], []
    for slide in Presentation(str(path)).slides:
        for shape in slide.shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                blobs.append(hashlib.sha256(shape.image.blob).hexdigest())
        if slide.has_notes_slide:
            for line in slide.notes_slide.notes_text_frame.text.splitlines():
                if line.startswith(DIGEST_PREFIX):
                    noted.append(line.removeprefix(DIGEST_PREFIX))
    return blobs, noted


# AppTest runs an asyncio loop; on Windows its self-pipe is a loopback socket pair.
@pytest.mark.loopback_only
def test_deck_figures_and_app_figures_are_identical(
    b: Bundle, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from streamlit.testing.v1 import AppTest

    rssd = b.institutions[0]  # the app's default selection
    deck = build_deck(b, rssd, "return_on_assets", tmp_path / "deck.pptx")
    blobs, noted = _deck_figures(deck)
    assert blobs == noted  # each embedded image is the one its notes name
    assert len(blobs) == len(deck_exhibits(b, rssd, "return_on_assets"))

    root = b.save(tmp_path / "bundle")
    monkeypatch.setenv("ISSUER_BENCHMARK_BUNDLE", str(root))
    at = AppTest.from_file(str(EXHIBITS / "app.py"), default_timeout=600)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.sidebar.selectbox(key="institution").value == rssd
    assert at.sidebar.radio(key="peers").value == "Side by side"
    shown = [c.value.removeprefix(DIGEST_PREFIX) for c in at.caption
             if c.value.startswith(DIGEST_PREFIX)]  # fmt: skip
    assert sorted(shown) == sorted(blobs)  # same figures, byte for byte, nothing extra

    # Choosing one definition shows that definition only, never the other in its place.
    at.sidebar.radio(key="peers").set_value(at.sidebar.radio(key="peers").options[2]).run()
    knn_only = {c.value.removeprefix(DIGEST_PREFIX) for c in at.caption
                if c.value.startswith(DIGEST_PREFIX)}  # fmt: skip
    knn = {e.digest for e in exhibit_set(b, rssd, "knn", "return_on_assets")}
    cluster = {e.digest for e in exhibit_set(b, rssd, "cluster", "return_on_assets")}
    assert knn_only == knn
    assert not (knn_only & (cluster - knn))


def test_rendering_is_deterministic(b: Bundle) -> None:
    rssd = b.institutions[0]
    first = [e.digest for e in exhibit_set(b, rssd, "knn", "return_on_assets")]
    again = [e.digest for e in exhibit_set(b, rssd, "knn", "return_on_assets")]
    assert first == again


def test_a_saved_bundle_reads_back_identically(b: Bundle, tmp_path: Path) -> None:
    back = Bundle.load(b.save(tmp_path / "b"))
    rssd = b.institutions[0]
    assert [e.digest for e in exhibit_set(back, rssd, "cluster", "card_share_of_loans")] == [
        e.digest for e in exhibit_set(b, rssd, "cluster", "card_share_of_loans")
    ]


# ---- 5. rank migration: twelve quarters, gaps where data is absent ---------------------------
def test_rank_migration_shows_missing_quarters_as_gaps_not_carried_forward(b: Bundle) -> None:
    rssd = gapped_bank()
    assert rssd in b.institutions
    for peers in PEER_DEFINITIONS:
        t = rank_migration(b, rssd, peers, "return_on_assets").table.set_index("report_date")
        assert list(t.index) == b.quarters and len(t) == 12
        gaps = t.index[t["rank"].isna()].tolist()
        assert gaps == list(GAP_QUARTERS)
        assert t.loc[list(GAP_QUARTERS), "why_missing"].str.startswith("excluded").all()
        assert t.loc[list(GAP_QUARTERS), "value"].isna().all()
        # Not carried forward: the gap is not the prior quarter's rank, it is no rank at all,
        # and every other quarter has its own rank.
        assert t.drop(index=list(GAP_QUARTERS))["rank"].notna().all()


def test_interchange_rank_migration_has_one_point_a_year(b: Bundle) -> None:
    metric = next(iter(sorted(INTERCHANGE_METRICS)))
    e = rank_migration(b, b.institutions[0], "knn", metric)
    t = e.table.set_index("report_date")
    non_december = [q for q in b.quarters if not q.endswith("12-31")]
    assert t.loc[non_december, "rank"].isna().all()
    assert "December only" in e.caption and "three across the span" in e.caption


def test_the_exclusions_reach_the_bundle(b: Bundle) -> None:
    assert len(b.exclusions) == len(GAP_QUARTERS)
    assert b.panel_counts.set_index("report_date").loc[list(GAP_QUARTERS), "excluded"].eq(1).all()


# ---- 6. the CLI fails clearly without the manual Y-9C files ---------------------------------
def test_the_cli_fails_clearly_when_the_y9c_manual_files_are_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw, out = tmp_path / "raw", tmp_path / "out"
    code = cli.main(["run", "--institution", "852218", "--raw-dir", str(raw), "--out",
                     str(out), "--offline"])  # fmt: skip
    err = capsys.readouterr().err
    assert code == 2
    assert "Cannot run" in err and "FR Y-9C" in err and "NIC relationship" in err
    for what in pipeline.WITHOUT_Y9C:
        assert what in err
    assert "Nothing was loaded and nothing was written" in err
    assert not out.exists()  # no partial run


def test_a_missing_relationship_file_alone_also_stops_the_run(tmp_path: Path) -> None:
    cache = Cache(tmp_path)
    f = tmp_path / "BHCF.ZIP"
    f.write_bytes(b"placeholder")
    cache.import_manual("y9c", TARGET, f, retrieved_at=datetime.now(UTC), origin="test")
    with pytest.raises(pipeline.ManualDataMissing, match="NIC relationship") as info:
        pipeline.preflight(cache, TARGET)
    assert "FR Y-9C for" not in str(info.value)


def test_a_missing_tccp_workbook_alone_also_stops_the_run(tmp_path: Path) -> None:
    cache = Cache(tmp_path)
    for source in ("y9c", "nic_relationships"):
        f = tmp_path / f"{source}.zip"
        f.write_bytes(b"placeholder")
        cache.import_manual(source, TARGET, f, retrieved_at=datetime.now(UTC), origin="test")
    with pytest.raises(pipeline.ManualDataMissing, match="CFPB TCCP workbook"):
        pipeline.preflight(cache, TARGET)


# ---- 7. no exhibit calls an LLM or the network ----------------------------------------------
_FORBIDDEN = {"anthropic", "urllib", "http", "requests", "socket", "httpx",
              "issuer_benchmark.narrative.draft"}  # fmt: skip


@pytest.mark.parametrize("module", ["bundle.py", "render.py", "deck.py", "app.py"])
def test_no_exhibit_module_imports_a_model_or_network_client(module: str) -> None:
    tree = ast.parse((EXHIBITS / module).read_text("utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    hit = {n for n in names if n in _FORBIDDEN or n.split(".")[0] in _FORBIDDEN}
    assert not hit, f"{module} imports {hit}"


def test_rendering_the_set_loads_no_model_client(b: Bundle) -> None:
    before = "anthropic" in sys.modules
    exhibit_set(b, b.institutions[0], "cluster", "return_on_assets")
    assert ("anthropic" in sys.modules) == before
    # And every render above ran under the test-wide socket ban (conftest): a network call
    # would have raised.
    with pytest.raises(Exception, match="network"):
        socket.create_connection(("192.0.2.1", 443))


# ---- 1. one command: deck and a running dashboard -------------------------------------------
def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = int(s.getsockname()[1])
    s.close()
    return port


@pytest.mark.loopback_only
def test_one_command_produces_a_deck_and_a_running_dashboard(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    cache = Cache(raw)
    for source in ("y9c", "nic_relationships", "tccp"):  # the manual drop, as a person imports it
        f = tmp_path / f"{source}.zip"
        f.write_bytes(b"placeholder")
        cache.import_manual(source, TARGET, f, retrieved_at=datetime.now(UTC), origin="test")

    def synthetic(_cache: Cache, _policy: RefreshPolicy, target: str) -> pipeline.Loaded:
        ps = panels()
        return pipeline.Loaded(ps, excluded(), ubpr_groups(ps[target]))

    port = _free_port()
    result = pipeline.run(
        gapped_bank(), raw_dir=raw, out_dir=tmp_path / "out", policy=RefreshPolicy.offline(),
        target=TARGET, seed=SEED, resamples=RESAMPLES, port=port, loader=synthetic,
        log=lambda _m: None,
    )  # fmt: skip
    try:
        assert result.deck.exists()
        assert len(Presentation(str(result.deck)).slides) >= 12
        assert (result.bundle_dir / "meta.json").exists()
        assert result.exclusions == len(GAP_QUARTERS)
        assert result.url == f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{result.url}/_stcore/health", timeout=10) as r:
            assert r.status == 200
        with urllib.request.urlopen(result.url, timeout=10) as r:
            assert r.status == 200 and b"<html" in r.read().lower()
    finally:
        assert result.server is not None
        result.server.terminate()
        result.server.wait(timeout=30)


class _Echo:
    """A DraftModel that copies every figure marker the fact sheet offers; ``corrupt``
    changes the first one's display value, as a unit or arithmetic slip would."""

    name = "echo"

    def __init__(self, corrupt: bool) -> None:
        self.corrupt = corrupt

    def complete(self, system: str, prompt: str) -> str:
        markers = re.findall(r"\[[^\[\]]+\]\{fig [^}]+\}", prompt)
        if self.corrupt:
            head, tail = markers[0].split("]{", 1)
            markers[0] = re.sub(r"\d", "9", head, count=1) + "]{" + tail
        return "; ".join(markers)


def test_the_run_drafts_and_validates_the_narrative_and_a_corrupted_draft_fails_it(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "raw"
    cache = Cache(raw)
    for source in ("y9c", "nic_relationships", "tccp"):
        f = tmp_path / f"{source}.zip"
        f.write_bytes(b"placeholder")
        cache.import_manual(source, TARGET, f, retrieved_at=datetime.now(UTC), origin="test")

    def synthetic(_cache: Cache, _policy: RefreshPolicy, target: str) -> pipeline.Loaded:
        ps = panels()
        return pipeline.Loaded(ps, excluded(), ubpr_groups(ps[target]))

    kw = dict(raw_dir=raw, policy=RefreshPolicy.offline(), target=TARGET, seed=SEED,
              resamples=RESAMPLES, loader=synthetic, log=lambda _m: None,
              start_dashboard=False, narrative=True)  # fmt: skip
    ok = pipeline.run(gapped_bank(), out_dir=tmp_path / "ok", model=_Echo(False), **kw)  # type: ignore[arg-type]
    assert ok.narrative is not None and "RESULT: PASS" in ok.narrative.with_suffix(
        ".validation.txt"
    ).read_text("utf-8")
    findings = json.loads((tmp_path / "ok" / "findings.json").read_text("utf-8"))
    assert {"peer_grouping", "distance_scale", "decompositions", "vintages"} <= set(findings)
    with pytest.raises(pipeline.RunFailed, match="failed validation"):
        pipeline.run(gapped_bank(), out_dir=tmp_path / "bad", model=_Echo(True), **kw)  # type: ignore[arg-type]
    bad = next((tmp_path / "bad").glob("narrative_*.validation.txt")).read_text("utf-8")
    assert "RESULT: FAIL" in bad  # the failing draft and its report are kept, not discarded


def test_the_loopback_exception_is_opt_in() -> None:
    with pytest.raises(Exception, match="network"):
        socket.create_connection(("127.0.0.1", 9))


def test_unused_imports_guard() -> None:  # keeps numpy/pandas imports honest for ruff
    assert np.isnan(np.nan) and isinstance(pd.DataFrame(), pd.DataFrame)
