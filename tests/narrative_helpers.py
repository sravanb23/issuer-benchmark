"""A small, deterministic pipeline for the M8 narrative tests.

One institution, RSSD 1001, sits in a medoid cluster with 30 peers (RSSD 2001-2030). Its
gate outcomes on 2025-12-31 are fixed by construction, one of each kind:

* return_on_assets: material, above peers;
* net_interest_margin: significant but small, above peers;
* efficiency_ratio: not significant;
* card_net_chargeoff_rate: underpowered (only 10 peers report it);
* total_assets: a descriptor;
* interchange_yield: no value (not applicable), so it has no coverage.

Every other bank metric is null. A kNN space over the same 31 banks is included. The
committed draft fixtures in ``tests/fixtures/drafts`` cite figures from this pipeline.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from issuer_benchmark.metrics.dictionary import METRICS
from issuer_benchmark.narrative.validate import PipelineContext
from issuer_benchmark.peers.features import FEATURES, FeatureSet
from issuer_benchmark.peers.knn import KnnSpace

DATE = pd.Timestamp("2025-12-31")
PERIOD = "2025-12-31"
TARGET = 1001
PEERS = list(range(2001, 2031))
OTHER = 3001  # an entity outside the cluster, in the pipeline only through its rows
DRAFTS = Path(__file__).parent / "fixtures" / "drafts"
RESAMPLES = 1000
SEED = 20261215


def _values() -> dict[str, dict[int, float | None]]:
    n = len(PEERS)
    out: dict[str, dict[int, float | None]] = {}
    out["return_on_assets"] = {
        TARGET: 0.015,
        **dict(zip(PEERS, np.linspace(0.006, 0.014, n), strict=True)),
    }
    out["net_interest_margin"] = {
        TARGET: 3.70,
        **dict(zip(PEERS, np.linspace(3.0, 4.0, n), strict=True)),
    }
    out["efficiency_ratio"] = {
        TARGET: 60.4,
        **dict(zip(PEERS, np.linspace(50.0, 70.0, n), strict=True)),
    }
    ncos: dict[int, float | None] = {TARGET: 0.05}
    for i, p in enumerate(PEERS):
        ncos[p] = 0.02 + 0.002 * i if i < 10 else None
    out["card_net_chargeoff_rate"] = ncos
    out["total_assets"] = {
        TARGET: 5_000_000.0,
        **dict(zip(PEERS, np.linspace(1_000_000.0, 3_000_000.0, n), strict=True)),
    }
    return out


def results() -> pd.DataFrame:
    """Rows shaped like MetricResults.frame: every bank-level metric for every entity."""
    vals = _values()
    ids = [TARGET, *PEERS, OTHER]
    rows = []
    for metric, d in METRICS.items():
        if d.source.name == "TCCP":
            continue
        for rssd in ids:
            v = vals.get(metric, {}).get(rssd)
            reason = None
            if v is None:
                reason = "NOT_APPLICABLE" if metric == "interchange_yield" else "ABSENT"
            rows.append((rssd, metric, v, reason))
    frame = pd.DataFrame(rows, columns=["rssd_id", "metric", "value", "null_reason"])
    frame["rssd_id"] = frame["rssd_id"].astype("int64")
    frame["report_date"] = DATE
    frame["value"] = pd.array(frame["value"].tolist(), dtype="Float64")
    frame["null_reason"] = pd.array(frame["null_reason"].tolist(), dtype="string")
    frame["null_detail"] = pd.array([None] * len(frame), dtype="string")
    return frame[["rssd_id", "report_date", "metric", "value", "null_reason", "null_detail"]]


def groups() -> pd.Series:
    return pd.Series(0, index=pd.Index([TARGET, *PEERS], name="rssd_id"), name="cluster")


def knn_space() -> KnnSpace:
    ids = [TARGET, *PEERS]
    rng = np.random.default_rng(7)
    feats = pd.DataFrame(
        rng.normal(size=(len(ids), len(FEATURES))), index=pd.Index(ids, name="rssd_id"),
        columns=list(FEATURES),
    )  # fmt: skip
    fs = FeatureSet(
        features=feats,
        names=pd.Series({i: f"Bank {i}" for i in ids}),
        excluded=pd.DataFrame(columns=["rssd_id", "institution_name", "missing_features"]),
        report_date=DATE,
    )
    return KnnSpace(fs)


def context() -> PipelineContext:
    return PipelineContext(
        results(), groups(), knn_space(), seed=SEED, resamples=RESAMPLES,
        names=pd.Series({TARGET: "Example Card Bank"}),
    )  # fmt: skip


def draft(name: str) -> str:
    return (DRAFTS / name).read_text(encoding="utf-8")
