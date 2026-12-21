"""Streamlit workbench over a computed exhibit bundle.

    streamlit run app.py -- --bundle <dir>     (or set ISSUER_BENCHMARK_BUNDLE)

It reads the bundle and shows the figures ``exhibits.render`` returns, the same bytes the
deck embeds. It computes no metric, gate or interval. The two peer definitions are shown
side by side, or one at a time if chosen. An institution without a peer set under a
definition gets a message, never the other definition in its place.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import streamlit as st

from issuer_benchmark.exhibits.bundle import PEER_DEFINITIONS, Bundle
from issuer_benchmark.exhibits.deck import DIGEST_PREFIX
from issuer_benchmark.exhibits.render import (
    PEER_LABELS,
    Exhibit,
    dupont_waterfall,
    interchange_coverage,
    oaxaca_split,
    peer_grouping,
    quartile_position,
    rank_migration,
    scorecard,
)
from issuer_benchmark.metrics.dictionary import METRICS

ENV = "ISSUER_BENCHMARK_BUNDLE"


def _bundle_dir() -> Path:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", type=Path)
    args, _ = ap.parse_known_args(sys.argv[1:])
    found = args.bundle or os.environ.get(ENV)
    if not found:
        st.error(f"No bundle: pass `-- --bundle <dir>` or set {ENV}.")
        st.stop()
    return Path(found)


@st.cache_resource
def _load(path: str) -> Bundle:
    return Bundle.load(path)


def show(e: Exhibit) -> None:
    st.image(e.png, width="stretch")
    st.caption(f"{DIGEST_PREFIX}{e.digest}")
    with st.expander("Table view, period and coverage"):
        st.text(e.caption)
        st.dataframe(e.table, width="stretch", hide_index=True)


def main() -> None:
    st.set_page_config(page_title="Issuer benchmark", layout="wide")
    b = _load(str(_bundle_dir()))
    inst = b.institutions
    with st.sidebar:
        rssd = st.selectbox(
            "Institution", inst, format_func=lambda r: f"{b.name(r)} ({r})", key="institution"
        )
        view = st.radio(
            "Peer definition",
            ["Side by side", PEER_LABELS["cluster"], PEER_LABELS["knn"]],
            key="peers",
        )
        metrics = [m for m in b.card(rssd, "cluster").index if m in METRICS]
        metric = st.selectbox(
            "Metric",
            metrics,
            index=metrics.index("return_on_assets") if "return_on_assets" in metrics else 0,
            format_func=lambda m: METRICS[m].label,
            key="metric",
        )
        st.caption(
            f"Period {b.target}; rank migration {b.quarters[0]} to {b.quarters[-1]}. "
            f"{len(b.exclusions)} bank-quarter(s) excluded across the span."
        )
    peers = (
        list(PEER_DEFINITIONS)
        if view == "Side by side"
        else [p for p in PEER_DEFINITIONS if PEER_LABELS[p] == view]
    )
    st.title(b.name(rssd))
    st.subheader("Peer grouping: our clusters against UBPR")
    show(peer_grouping(b, rssd))

    for title, make in (
        ("Peer scorecard", lambda p: scorecard(b, rssd, p)),
        ("Quartile position", lambda p: quartile_position(b, rssd, p, metric)),
        ("DuPont waterfall", lambda p: dupont_waterfall(b, rssd, p)),
        ("Rank migration", lambda p: rank_migration(b, rssd, p, metric)),
    ):
        st.subheader(title)
        cols = st.columns(len(peers))
        for col, p in zip(cols, peers, strict=True):
            with col:
                st.markdown(f"**{PEER_LABELS[p]}**")
                if b.card(rssd, p).empty:
                    st.warning(f"No {PEER_LABELS[p]} peer set for this institution.")
                    continue
                show(make(p))

    st.subheader("Oaxaca split")
    show(oaxaca_split(b))
    st.subheader("Interchange coverage")
    show(interchange_coverage(b, rssd))


main()
