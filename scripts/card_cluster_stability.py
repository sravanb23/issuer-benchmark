"""Card-cluster membership at every k from 5 to 30, on the cached 2025-12-31 quarter.

For each k: k-medoids on the four structural features (same seed as the pipeline), the
cluster holding the most UBPR credit card specialty banks, its members, and how many
specialists it holds. Writes JSON with the vintages read, and prints one line per k.

    python scripts/card_cluster_stability.py [--raw-dir data/raw] [--out FILE] [--workers N]

Each k is a full PAM run over about 4,300 banks (about a minute each), so the sweep runs in
parallel processes. It is not part of ``issuer-benchmark run``; the run checks k = 7, 9 and
UBPR's granularity only (``analysis.findings.STABILITY_K``).
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from issuer_benchmark.analysis.findings import card_cluster_id
from issuer_benchmark.narrative.validate import PIPELINE_SEED
from issuer_benchmark.peers.cluster import cluster_peers
from issuer_benchmark.peers.features import FeatureSet, build_features
from issuer_benchmark.peers.validate import load_ubpr_peer_groups
from issuer_benchmark.sources import assemble_panel
from issuer_benchmark.sources.base import Cache, RefreshPolicy, RunManifest
from issuer_benchmark.sources.call_report import load_call_report
from issuer_benchmark.sources.ubpr import load_ubpr

DATE = "2025-12-31"


def _load(raw: str, manifest: RunManifest | None = None) -> tuple[FeatureSet, object]:
    c, p = Cache(raw), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(DATE, c, p, manifest)
    ub, uv = load_ubpr(DATE, c, p, manifest)
    return build_features(assemble_panel(cr, ub).frame), load_ubpr_peer_groups(uv.path, DATE)


def _one(args: tuple[str, int]) -> tuple[int, list[int], int]:
    raw, k = args
    fs, ubpr = _load(raw)
    labels = cluster_peers(fs, seed=PIPELINE_SEED, k_range=(k,)).assignments
    labels = labels.set_index("rssd_id")["cluster"].astype("int64")
    cid = card_cluster_id(labels, ubpr)  # type: ignore[arg-type]
    members = sorted(int(r) for r in labels.index[labels == cid])
    specialists = [r for r in labels.index if str(ubpr.get(r, "")).startswith("X")]  # type: ignore[attr-defined]
    return k, members, sum(1 for r in specialists if r in members)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw-dir", default="data/raw")
    ap.add_argument("--out", type=Path, default=Path("data/processed/card_cluster_stability.json"))
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    manifest = RunManifest()
    _load(a.raw_dir, manifest)
    with ProcessPoolExecutor(a.workers) as ex:
        rows = sorted(ex.map(_one, [(a.raw_dir, k) for k in range(5, 31)]))
    out = {
        "report_date": DATE,
        "seed": PIPELINE_SEED,
        "by_k": {str(k): {"members": m, "specialists_inside": s} for k, m, s in rows},
        "vintages": [
            {x: e[x] for x in ("source", "report_date", "retrieved_at", "sha256")}
            for e in manifest.entries
        ],
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=2), "utf-8")
    for k, m, s in rows:
        print(f"k={k:2d}  card cluster {len(m):4d} banks, {s} UBPR card specialists")


if __name__ == "__main__":
    main()
