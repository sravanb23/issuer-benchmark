"""One command from a clean checkout to a deck and a running dashboard.

    issuer-benchmark run --institution <RSSD>

Steps, each of which stops the run with a clear message rather than producing a partial run:

1. **Preflight.** Three files for the target quarter are manual downloads: the FR Y-9C and
   the NIC relationship file (FFIEC NIC refuses scripted clients), and the CFPB TCCP
   workbook (CFPB's file server refuses scripted clients too). If any is missing, the run
   stops before loading anything and says what it cannot do without it.
2. **Load twelve quarters.** Call Report and UBPR for 2023-03-31 to the target, fetched from
   FFIEC CDR into the cache unless ``--offline``. A quarter that fails to load stops the
   run. A bank-quarter excluded by a data-quality check (``sources.exclusions``) is
   recorded, and the quarter is kept. The target quarter is loaded in full
   (``sources.load_quarter``): TCCP, Y-9C, the holding-company join and the consolidation
   check.
3. **Compute** the peer groups once, the headline findings (``analysis.findings``, written
   to ``findings.json`` with the vintage of every source file read) and the exhibit bundle
   (``exhibits.bundle``).
4. **Write the deck** (``exhibits.deck``).
5. **Narrative** (only with ``narrative=True``): one draft from the configured model
   (``narrative.draft``), validated against the same pipeline. A draft that fails
   validation is written next to its report and the run fails.
6. **Start the dashboard** (Streamlit, headless, on localhost), and wait until it answers.

The Y-9C is needed for the target quarter only. The earlier quarters feed the rank
migration, which uses bank-level Call Report and UBPR metrics and no holding-company data.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from issuer_benchmark.analysis.bootstrap import DEFAULT_RESAMPLES
from issuer_benchmark.narrative.draft import DraftModel
from issuer_benchmark.narrative.validate import PIPELINE_SEED
from issuer_benchmark.peers.cluster import PeerGroups
from issuer_benchmark.peers.features import FeatureSet
from issuer_benchmark.peers.validate import load_ubpr_peer_groups
from issuer_benchmark.sources import TARGET_QUARTER, assemble_panel, load_quarter, tccp, y9c
from issuer_benchmark.sources.backfill import quarter_range
from issuer_benchmark.sources.base import Cache, RefreshPolicy, RunManifest
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.exclusions import Exclusion, write_exclusions
from issuer_benchmark.sources.ubpr import load_ubpr

__all__ = [
    "FIRST_QUARTER",
    "WITHOUT_Y9C",
    "ManualDataMissing",
    "RunFailed",
    "RunResult",
    "load_panels",
    "preflight",
    "run",
    "serve",
]

FIRST_QUARTER = "2023-03-31"
APP = Path(__file__).with_name("app.py")

WITHOUT_Y9C = (
    "attach each bank to its top-tier holding company (needs the NIC relationship file and "
    "the FR Y-9C filers)",
    "run the bank-to-holding-company consolidation check on the target quarter",
    "name the institution's holding company on the deck",
    "complete the target-quarter load that every exhibit is computed from, so no exhibit, "
    "deck or dashboard is produced",
)


class ManualDataMissing(RuntimeError):
    """The manual FR Y-9C / NIC drop for the target quarter is not in the cache."""


class RunFailed(RuntimeError):
    """A step failed; nothing after it ran."""


def preflight(cache: Cache, target: str) -> None:
    missing = []
    date = pd.Timestamp(target)
    if cache.latest(y9c.SOURCE_NAME, date) is None:
        missing.append(
            f"FR Y-9C for {target} (BHCF{date.strftime('%Y%m%d')}.ZIP, source '{y9c.SOURCE_NAME}')"
        )
    if cache.latest(y9c.SOURCE_RELATIONSHIPS, date) is None:
        missing.append(
            f"NIC relationship file as of {target} (CSV_RELATIONSHIPS.zip, source "
            f"'{y9c.SOURCE_RELATIONSHIPS}')"
        )
    if cache.latest(tccp.SOURCE_NAME, date) is None:
        missing.append(
            f"CFPB TCCP workbook for {target} ({Path(tccp.tccp_url(date)).name}, source "
            f"'{tccp.SOURCE_NAME}'; CFPB's file server refuses scripted clients, so it is "
            f"downloaded by hand from {tccp.tccp_url(date)})"
        )
    if not missing:
        return
    manual = Path(cache.root) / "manual"
    waiting = sorted(p.name for p in manual.glob("*")) if manual.exists() else []
    lines = [
        "Cannot run: a manual download for the target quarter is not in the cache.",
        *(f"  missing: {m}" for m in missing),
        "FFIEC NIC and CFPB refuse scripted downloads, so these files are downloaded by hand.",
        "Without them this run cannot:",
        *(f"  - {w}" for w in WITHOUT_Y9C),
        "Nothing was loaded and nothing was written.",
        "To fix: download the NIC files from https://www.ffiec.gov/npw/FinancialReport/"
        "DataDownload (and the TCCP workbook from the CFPB URL above), then for each run",
        "  issuer-benchmark import-manual --source <source> --file <file> --date "
        f"{target} --retrieved <ISO time with timezone> --origin <URL>",
    ]
    if waiting:
        lines.append(f"Files waiting in {manual} (not imported): {', '.join(waiting)}")
    raise ManualDataMissing("\n".join(lines))


@dataclass
class Loaded:
    panels: dict[str, pd.DataFrame]
    exclusions: list[Exclusion]
    ubpr_groups: pd.Series
    holding_company: dict[int, str] = field(default_factory=dict)
    manifest: RunManifest = field(default_factory=RunManifest)  # every source file read
    tccp_products: pd.DataFrame | None = None  # target quarter's TCCP release


def load_panels(
    cache: Cache, policy: RefreshPolicy, target: str, first: str = FIRST_QUARTER
) -> Loaded:
    panels: dict[str, pd.DataFrame] = {}
    exclusions: list[Exclusion] = []
    hc: dict[int, str] = {}
    tccp_products: pd.DataFrame | None = None
    manifest = RunManifest()
    for date in quarter_range(first, target):
        q = date.date().isoformat()
        try:
            if q == target:
                ql = load_quarter(q, cache, policy)
                panels[q] = ql.bank_quarters
                exclusions += ql.exclusions
                manifest.entries += ql.manifest.entries
                tccp_products = ql.tccp_products
                h = ql.holding_companies
                if "hc_name" in h:
                    named = h.dropna(subset=["hc_rssd_id"])
                    hc = {
                        int(r): f"{n} (RSSD {int(i)})"
                        for r, i, n in zip(named["rssd_id"], named["hc_rssd_id"],
                                           named["hc_name"], strict=True)
                    }  # fmt: skip
            else:
                cr, _ = load_call_report(q, cache, policy, manifest)
                ub, _ = load_ubpr(q, cache, policy, manifest)
                a = assemble_panel(cr, ub)
                panels[q] = a.frame
                exclusions += a.exclusions
        except Exception as exc:  # stop: no partial run
            raise RunFailed(f"{q}: {type(exc).__name__}: {exc}") from exc
    uv = cache.latest("ubpr", pd.Timestamp(target))
    assert uv is not None  # loaded above
    groups = load_ubpr_peer_groups(uv.path, target)
    return Loaded(panels, exclusions, groups, hc, manifest, tccp_products)


@dataclass
class RunResult:
    bundle_dir: Path
    deck: Path
    exclusions: int
    findings: Path | None = None
    narrative: Path | None = None
    url: str | None = None
    server: subprocess.Popen[bytes] | None = None


def serve(bundle_dir: Path, port: int, *, timeout: float = 90.0) -> subprocess.Popen[bytes]:
    """Start the Streamlit app on localhost and wait until it answers its health check."""
    cmd = [
        sys.executable, "-m", "streamlit", "run", str(APP),
        "--server.headless", "true", "--server.port", str(port),
        "--server.address", "127.0.0.1", "--browser.gatherUsageStats", "false",
        "--", "--bundle", str(bundle_dir),
    ]  # fmt: skip
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    url = f"http://127.0.0.1:{port}/_stcore/health"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            err = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
            raise RunFailed(f"the dashboard exited with code {proc.returncode}:\n{err[-2000:]}")
        try:
            with urllib.request.urlopen(url, timeout=2) as r:  # noqa: S310 (localhost only)
                if r.status == 200:
                    return proc
        except OSError:
            time.sleep(0.5)
    proc.terminate()
    raise RunFailed(f"the dashboard did not answer on {url} within {timeout:.0f}s")


def run(
    institution: int,
    *,
    raw_dir: Path,
    out_dir: Path,
    metric: str = "return_on_assets",
    policy: RefreshPolicy | None = None,
    target: str = TARGET_QUARTER,
    seed: int = PIPELINE_SEED,
    resamples: int = DEFAULT_RESAMPLES,
    port: int = 8501,
    start_dashboard: bool = True,
    loader: Callable[[Cache, RefreshPolicy, str], Loaded] | None = None,
    log: Callable[[str], None] = print,
    narrative: bool = False,
    narrative_peers: str = "knn",
    model: DraftModel | None = None,
) -> RunResult:
    from issuer_benchmark.analysis import findings as fnd
    from issuer_benchmark.exhibits.bundle import build_bundle
    from issuer_benchmark.exhibits.deck import build_deck
    from issuer_benchmark.peers.features import build_features
    from issuer_benchmark.peers.validate import cluster_at_ubpr_granularity
    from issuer_benchmark.sources.tccp import load_crosswalk

    cache = Cache(raw_dir)
    policy = policy or RefreshPolicy()
    preflight(cache, target)
    if narrative and model is None and not os.environ.get("ANTHROPIC_API_KEY"):
        raise RunFailed(
            "--narrative needs ANTHROPIC_API_KEY in the environment (the draft model is called "
            "once; there is no fallback). Nothing was loaded and nothing was written."
        )
    log(f"loading {FIRST_QUARTER} to {target} (Call Report, UBPR; full load at {target})")
    loaded = (loader or load_panels)(cache, policy, target)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = write_exclusions(out_dir / "exclusions.csv", loaded.exclusions, list(loaded.panels))
    unreviewed = [r for r in rows if r["reviewed"] != "yes"]
    log(f"exclusions: {len(rows)} bank-quarter(s), {len(unreviewed)} unreviewed")
    for r in unreviewed:
        log(f"  UNREVIEWED {r['report_date']} {r['rssd_id']} {r['institution_name']}: "
            f"{r['reason']}")  # fmt: skip
    panel = loaded.panels[target]
    log(f"peer groups at UBPR granularity on {target}")
    fs = build_features(panel)
    pg = cluster_at_ubpr_granularity(fs, loaded.ubpr_groups, seed=seed)
    tp = fnd.TargetPeers(fs, pg, loaded.ubpr_groups)
    log("headline findings: card cluster, stability over k, distance scale, decompositions")
    peer = fnd.peer_findings(tp, panel, seed=seed)
    results_t = _results(panel)
    findings = {
        "target": target,
        "quarters": list(loaded.panels),
        "seed": seed,
        "resamples": resamples,
        "peer_grouping": peer,
        "distance_scale": fnd.distance_scale(
            tp, sorted({institution, *(m["rssd_id"] for m in peer["card_cluster"]["members"])})
        ),
        "decompositions": fnd.decomposition_findings(
            results_t, panel, fs, target, seed=seed, resamples=resamples
        ),
        "pricing": None
        if loaded.tccp_products is None
        else fnd.pricing_findings(
            loaded.tccp_products,
            load_crosswalk(),
            panel,
            card_cluster=peer["card_cluster_membership_by_k"][str(pg.k)],
        ),
        "exclusions": {"count": len(rows), "unreviewed": len(unreviewed)},
        "vintages": fnd.vintages(loaded.manifest.entries),
    }
    findings_path = out_dir / "findings.json"
    findings_path.write_text(json.dumps(findings, indent=2, default=_json_default), "utf-8")
    log(f"findings: {findings_path}")
    log("computing the exhibit bundle")
    notes: Mapping[str, object] = {
        "holding_company": loaded.holding_company.get(institution, "none matched"),
        "y9c": f"FR Y-9C used for {target} only; earlier quarters use bank-level data only",
    }
    bundle = build_bundle(
        loaded.panels,
        loaded.ubpr_groups,
        target=target,
        exclusions=rows,
        also=[institution],
        seed=seed,
        resamples=resamples,
        notes=notes,
        peer_groups=pg,
    )
    bundle_dir = bundle.save(out_dir / "bundle")
    deck = build_deck(bundle, institution, metric, out_dir / f"deck_{institution}.pptx")
    log(f"deck: {deck}")
    result = RunResult(bundle_dir, deck, len(rows), findings=findings_path)
    if narrative:
        result.narrative = _narrative(
            institution, target, narrative_peers, results_t, pg, fs, out_dir,
            seed=seed, resamples=resamples, model=model, log=log,
        )  # fmt: skip
    if start_dashboard:
        result.server = serve(bundle_dir, port)
        result.url = f"http://127.0.0.1:{port}"
        log(f"dashboard: {result.url}")
    return result


def _results(panel: pd.DataFrame) -> pd.DataFrame:
    from issuer_benchmark.metrics.compute import compute_metrics

    return compute_metrics(panel).frame


def _json_default(o: object) -> object:
    if hasattr(o, "item"):  # numpy scalars
        return o.item()
    raise TypeError(f"not JSON serializable: {type(o).__name__}")


def _narrative(
    institution: int,
    target: str,
    peers: str,
    results: pd.DataFrame,
    pg: PeerGroups,
    fs: FeatureSet,
    out_dir: Path,
    *,
    seed: int,
    resamples: int,
    model: DraftModel | None,
    log: Callable[[str], None],
) -> Path:
    """One draft, validated once against this run's pipeline. Written whether or not it
    passes; a failing draft fails the run."""
    from issuer_benchmark.narrative.draft import AnthropicModel, fact_sheet, generate_and_validate
    from issuer_benchmark.narrative.validate import PipelineContext
    from issuer_benchmark.peers.knn import KnnSpace

    groups = pg.assignments.set_index("rssd_id")["cluster"]
    ctx = PipelineContext(
        results, groups, KnnSpace(fs), seed=seed, resamples=resamples, names=fs.names
    )
    m = model or AnthropicModel()
    log(f"narrative: {institution} against its {peers} peers, model {m.name}")
    sheet = fact_sheet(ctx, institution, target, peers)
    try:
        draft, report = generate_and_validate(m, sheet, ctx)
    except Exception as exc:  # refusal, truncation, missing key: no fallback, no retry
        raise RunFailed(f"narrative: {type(exc).__name__}: {exc}") from exc
    path = out_dir / f"narrative_{institution}_{peers}.md"
    path.write_text(draft.text, encoding="utf-8")
    (out_dir / f"narrative_{institution}_{peers}.validation.txt").write_text(
        f"model: {draft.model}\nprompt sha256: {draft.prompt_sha256}\n\n{report.render()}\n",
        encoding="utf-8",
    )
    log(f"narrative: {path}")
    log(report.render().splitlines()[-1])
    if not report.ok:
        raise RunFailed(f"narrative failed validation; see {path.with_suffix('')}.validation.txt")
    return path
