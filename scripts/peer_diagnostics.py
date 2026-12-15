"""Peer-group diagnostics over k = 2..30 for one real quarter (M5.1).

    python scripts/peer_diagnostics.py --features four|five --out DIR [--date 2025-12-31]

Offline (cached Call Report and UBPR). For every k: mean silhouette, ARI, NMI,
homogeneity and completeness against UBPR's published peer groups, and cluster sizes.
Writes DIR/curve_<features>.csv and DIR/labels_<features>.npz (labels per k, with the
RSSD IDs), and prints the curve plus the two selection rules:

  (a) matched granularity: k = number of UBPR peer groups among the clustered banks;
  (b) bootstrap size: largest k whose median peer group holds >= MIN_PEERS_FOR_BOOTSTRAP.

Nothing is optimized: every k is reported; the rules are evaluated, not tuned.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from issuer_benchmark.peers.features import build_features
from issuer_benchmark.peers.validate import (
    MIN_PEERS_FOR_BOOTSTRAP,
    bootstrap_k,
    diagnostic_curve,
    load_ubpr_peer_groups,
    ubpr_granularity_k,
)
from issuer_benchmark.sources import assemble_bank_quarters
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import load_call_report, parse_loan_mix
from issuer_benchmark.sources.ubpr import load_ubpr

SEED = 20261215


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--features", choices=("four", "five"), required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--date", default="2025-12-31")
    args = ap.parse_args()
    cache, policy = Cache(), RefreshPolicy.offline(accept_stale=True)
    cr, _ = load_call_report(args.date, cache, policy)
    ub, uv = load_ubpr(args.date, cache, policy)
    cv = cache.latest("call_report", args.date)
    assert cv is not None
    mix = parse_loan_mix(cv.path) if args.features == "five" else None
    fs = build_features(assemble_bank_quarters(cr, ub), loan_mix=mix)
    ubpr = load_ubpr_peer_groups(uv.path, args.date)
    print(
        f"{args.features} features {list(fs.features.columns)}: included {len(fs.features)}, "
        f"excluded {len(fs.excluded)} {fs.excluded['missing_features'].value_counts().to_dict()}"
    )
    curve, labels = diagnostic_curve(fs, ubpr, seed=SEED)
    args.out.mkdir(parents=True, exist_ok=True)
    curve.to_csv(args.out / f"curve_{args.features}.csv")
    np.savez(
        args.out / f"labels_{args.features}.npz",
        rssd_id=fs.features.index.to_numpy(),
        **{f"k{k}": v for k, v in labels.items()},
    )
    pd.set_option("display.width", 200)
    print(curve.round(4).to_string())
    ka = ubpr_granularity_k(ubpr, fs.features.index)
    kb = bootstrap_k(curve)
    print(f"\n(a) matched granularity: k = {ka}")
    note = (
        " (the range maximum: the rule does not bind inside 2..30)"
        if kb == max(curve.index)
        else ""
    )
    print(f"(b) bootstrap size (median group >= {MIN_PEERS_FOR_BOOTSTRAP}): k = {kb}{note}")


if __name__ == "__main__":
    main()
