"""The exhibit set: one function per exhibit, each returning PNG bytes plus the table behind
it. The Streamlit workbench and the PowerPoint deck both call these functions and show the
bytes they return. There is no second rendering path, so the two cannot diverge
(``Exhibit.digest`` is shown under every figure in both, and a test compares them).

Rules every exhibit follows:

* **The gate state is drawn, never inferred.** Every gated figure carries one of
  Material / Significant, below the floor / Not significant / Underpowered, as a fill, a
  texture and a text label. A descriptor carries "Descriptor: not gated" and no verdict.
  Colour never carries a state alone.
* **Underpowered means nothing is drawn that reads as a finding:** no interval, no
  quartile, no gap bar in a gate colour. The exhibit says what was not tested and why.
* **Every exhibit prints its period and coverage inside the image,** so they travel with it
  into the deck.
* Missing quarters are gaps. Nothing is interpolated, smoothed or carried forward.

Nothing here computes a metric, a gate or an interval; everything is read from the
``Bundle``.
"""

from __future__ import annotations

import hashlib
import io
import textwrap
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402
from matplotlib.transforms import blended_transform_factory  # noqa: E402

from issuer_benchmark.analysis.dupont import COMPONENTS  # noqa: E402
from issuer_benchmark.analysis.oaxaca import GROUP_A, GROUP_B  # noqa: E402
from issuer_benchmark.exhibits.bundle import INTERCHANGE_METRICS, Bundle  # noqa: E402
from issuer_benchmark.metrics.dictionary import METRICS, Unit  # noqa: E402

__all__ = [
    "GATE_STATES",
    "PEER_LABELS",
    "Exhibit",
    "dupont_waterfall",
    "exhibit_set",
    "interchange_coverage",
    "oaxaca_split",
    "peer_grouping",
    "quartile_position",
    "rank_migration",
    "scorecard",
]

# Reference palette (light surface).
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, BLUE_LIGHT, ORANGE, GREY = "#257de0", "#84b9f3", "#f47230", "#9c9c9c"
SURFACE = "#ffffff"
DPI = 110


@dataclass(frozen=True)
class GateState:
    label: str
    face: str
    edge: str
    hatch: str | None
    verdict: bool  # True for the four gate cells; False for descriptor / no value


GATE_STATES: dict[str, GateState] = {
    "SIGNIFICANT_AND_LARGE": GateState("Material", BLUE, BLUE, None, True),
    "SIGNIFICANT_BUT_SMALL": GateState("Significant but small", BLUE_LIGHT, BLUE, None, True),
    "NOT_SIGNIFICANT": GateState("Not significant", GREY, GREY, None, True),
    "UNDERPOWERED": GateState("Underpowered: not tested", SURFACE, GREY, "////", True),
    "DESCRIPTOR": GateState("Descriptor: not gated", SURFACE, TEXT2, None, False),
    "NO_VALUE": GateState("No value", SURFACE, GRID, None, False),
    "NOT_A_METRIC": GateState("Not a metric: not gated", SURFACE, TEXT2, "..", False),
}
PEER_LABELS = {"cluster": "medoid cluster", "knn": "20 nearest neighbours (kNN)"}


@dataclass(frozen=True)
class Exhibit:
    key: str
    title: str
    png: bytes
    caption: str  # period and coverage, also printed inside the image
    table: pd.DataFrame = field(default_factory=pd.DataFrame)
    states: tuple[str, ...] = ()  # gate states the exhibit shows, by key

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.png).hexdigest()


# ---- formatting -----------------------------------------------------------------------------
def _int(v: Any) -> int:
    """A pandas scalar as int (pandas-stubs types cell reads too loosely for int())."""
    return int(v)


def _float(v: Any) -> float:
    return float(v)


def _fmt(metric: str, v: float | None) -> str:
    if v is None or pd.isna(v):
        return "n/a"
    unit = METRICS[metric].unit if metric in METRICS else None
    if unit is Unit.RATIO:
        return f"{v * 100:.2f}%"
    if unit is Unit.PERCENT:
        return f"{v:.2f}%"
    if unit is Unit.USD_THOUSANDS:
        d = v * 1000
        for div, s in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
            if abs(d) >= div:
                return f"${d / div:,.1f}{s}"
        return f"${d:,.0f}"
    return f"{v:,.2f}"


def _gap(row: pd.Series) -> str:
    if pd.isna(row.get("gap_in_units")):
        return ""
    u = row["units"]
    if u == "USD":
        g, lo, hi = (row["gap_in_units"], row["ci_low"] * 1000, row["ci_high"] * 1000)
        return f"{g / 1e3:+,.0f}K [{lo / 1e3:+,.0f}K, {hi / 1e3:+,.0f}K]"
    scale = 10_000 if u == "bp" else 1
    return (
        f"{row['gap_in_units']:+.1f} {u} "
        f"[{row['ci_low'] * scale:+.1f}, {row['ci_high'] * scale:+.1f}]"
    )


def _label(metric: str) -> str:
    return METRICS[metric].label if metric in METRICS else metric


def _figure(w: float, h: float) -> Figure:
    fig = Figure(figsize=(w, h), dpi=DPI, facecolor=SURFACE)
    fig.patch.set_facecolor(SURFACE)
    return fig


def _style(ax) -> None:  # noqa: ANN001
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=TEXT2, labelsize=8)
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def _header(fig: Figure, title: str, subtitle: str) -> None:
    h = fig.get_figheight()
    fig.text(0.01, 1 - 0.1 / h, title, ha="left", va="top", fontsize=12, color=TEXT,
             weight="bold")  # fmt: skip
    fig.text(0.01, 1 - 0.36 / h, subtitle, ha="left", va="top", fontsize=8.5, color=TEXT2)


def _footer(fig: Figure, lines: list[str]) -> str:
    wrapped = []
    for ln in lines:
        wrapped += textwrap.wrap(ln, 170) or [""]
    fig.text(0.01, 0.01, "\n".join(wrapped), ha="left", va="bottom", fontsize=7, color=TEXT2)
    return "\n".join(lines)


def _png(fig: Figure) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=DPI, facecolor=SURFACE, metadata={"Software": None})
    return buf.getvalue()


def _gate_legend(ax, states: list[str], loc: str = "lower right") -> None:  # noqa: ANN001
    handles = [
        Patch(facecolor=GATE_STATES[s].face, edgecolor=GATE_STATES[s].edge,
              hatch=GATE_STATES[s].hatch, label=GATE_STATES[s].label)
        for s in dict.fromkeys(states) if s in GATE_STATES
    ]  # fmt: skip
    if handles:
        ax.legend(handles=handles, loc=loc, fontsize=7, frameon=False, labelcolor=TEXT)


def _coverage(row: pd.Series) -> str:
    def n(c: str) -> int:
        v = row.get(c)
        return 0 if v is None or pd.isna(v) else int(v)

    return (
        f"{n('contributing')} contributing / {n('eligible_not_contributing')} eligible, "
        f"not reporting / {n('not_eligible')} not applicable"
    )


def _peer_line(b: Bundle, rssd: int, peers: str) -> str:
    if peers == "cluster":
        cl = b.banks.set_index("rssd_id").at[rssd, "cluster"]
        size = int((b.banks["cluster"] == cl).sum())
        return f"Peers: medoid cluster {_int(cl)} ({size - 1} peers besides the institution)"
    return "Peers: the 20 nearest banks with a value for the metric (kNN, standardized features)"


def _gate_line(b: Bundle) -> str:
    return f"Gate: {b.meta['gate']}."


# ---- 1. peer scorecard ------------------------------------------------------------------------
def scorecard(b: Bundle, rssd: int, peers: str) -> Exhibit:
    card = b.card(rssd, peers)
    gated = [m for m in card.index if card.at[m, "gate"] != "DESCRIPTOR"]
    desc = [m for m in card.index if card.at[m, "gate"] == "DESCRIPTOR"]
    order = gated + desc
    n = len(order)
    fig = _figure(11, 1.6 + 0.34 * n)
    top, bottom = 0.86, 0.16
    ax = fig.add_axes((0.56, bottom, 0.25, top - bottom))
    _style(ax)
    for q in (0.25, 0.5, 0.75):
        ax.axvline(q * 100, color=GRID, linewidth=1, zorder=0)
    ax.set_ylim(-0.6, n - 0.4)
    row = blended_transform_factory(fig.transFigure, ax.transData)  # x: figure, y: row
    rows = []
    for i, m in enumerate(order):
        r = card.loc[m]
        y = n - 1 - i
        state = str(r["gate"])
        st = GATE_STATES.get(state, GATE_STATES["NO_VALUE"])
        has_rank = pd.notna(r.get("rank")) and state not in ("UNDERPOWERED", "NO_VALUE")
        if has_rank:
            if pd.notna(r.get("rank_low")):
                ax.plot([r["rank_low"] * 100, r["rank_high"] * 100], [y, y], color=st.edge,
                        linewidth=2, solid_capstyle="round")  # fmt: skip
            ax.scatter([r["rank"] * 100], [y], s=60, marker="D" if state == "DESCRIPTOR" else "o",
                       facecolor=st.face, edgecolor=st.edge, hatch=st.hatch, linewidth=1.5,
                       zorder=3)  # fmt: skip
        else:
            why = (
                f"not tested: {int(r['contributing'])} contributing peers"
                if state == "UNDERPOWERED"
                else str(r.get("null_reason") or "no value")
            )
            ax.text(50, y, why, ha="center", va="center", fontsize=7.5, color=TEXT2,
                    style="italic")  # fmt: skip
        gap = "" if state in ("DESCRIPTOR", "UNDERPOWERED", "NO_VALUE") else _gap(r)
        ax.text(0.01, y, _label(m)[:46], fontsize=8, color=TEXT,
                 va="center", transform=row)  # fmt: skip
        ax.text(0.33, y, _fmt(m, r["value"]), fontsize=8, color=TEXT,
                 va="center", ha="right", transform=row)  # fmt: skip
        ax.text(0.42, y, _fmt(m, r.get("peer_median")), fontsize=8,
                 color=TEXT2, va="center", ha="right", transform=row)  # fmt: skip
        ax.text(0.43, y, gap, fontsize=7.5, color=TEXT, va="center", transform=row)
        ax.text(0.82, y, st.label, fontsize=8, color=TEXT, va="center", transform=row)
        rows.append(
            {
                "metric": m,
                "value": r["value"],
                "peer_median": r.get("peer_median"),
                "gap": gap,
                "percentile_rank": r.get("rank") if has_rank else np.nan,
                "rank_interval": (
                    f"{r['rank_low'] * 100:.0f}-{r['rank_high'] * 100:.0f}"
                    if has_rank and pd.notna(r.get("rank_low"))
                    else ""
                ),
                "gate": st.label,
                "coverage": _coverage(r),
            }
        )
    ax.set_xlim(0, 100)
    ax.set_ylim(-0.6, n - 0.4)
    ax.set_yticks([])
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("percentile rank among peers (95% interval)", fontsize=8, color=TEXT2)
    if desc:
        ax.axhline(len(desc) - 0.5, color=TEXT2, linewidth=0.8, linestyle=(0, (2, 2)))
    hy = top + 0.012
    for x, t, ha in ((0.01, "Metric", "left"), (0.33, "Value", "right"),
                     (0.42, "Peer median", "right"), (0.43, "Gap to median [95% CI]", "left"),
                     (0.82, "Gate state", "left")):  # fmt: skip
        fig.text(x, hy, t, fontsize=8, color=TEXT2, ha=ha, va="bottom", weight="bold")
    _header(
        fig,
        f"Peer scorecard: {b.name(rssd)}",
        f"Against its {PEER_LABELS[peers]} · {b.target} · gated metrics above the dashed line, "
        "descriptors below it (position only, never gated)",
    )
    tested = card[card["gate"].isin(["SIGNIFICANT_AND_LARGE", "SIGNIFICANT_BUT_SMALL",
                                     "NOT_SIGNIFICANT"])]  # fmt: skip
    caption = _footer(
        fig,
        [
            f"Period: {b.target}. {_peer_line(b, rssd, peers)}.",
            f"Coverage: {len(tested)} of {len(gated)} gated metrics tested; "
            f"{int((card['gate'] == 'UNDERPOWERED').sum())} underpowered (fewer than "
            f"{b.meta['min_contributors']} contributing peers); "
            f"{int((card['gate'] == 'NO_VALUE').sum())} with no value for the institution. "
            "Per-metric coverage is in the table view.",
            _gate_line(b),
        ],
    )
    return Exhibit(
        "scorecard",
        "Peer scorecard",
        _png(fig),
        caption,
        pd.DataFrame(rows),
        tuple(dict.fromkeys(card["gate"].astype(str))),
    )


# ---- 2. quartile position --------------------------------------------------------------------
def quartile_position(b: Bundle, rssd: int, peers: str, metric: str) -> Exhibit:
    card = b.card(rssd, peers)
    r = card.loc[[metric]].iloc[0]
    state = str(r["gate"])
    st = GATE_STATES.get(state, GATE_STATES["NO_VALUE"])
    ids = b.peers_of(rssd, peers, metric)
    res = b.results[b.results["metric"] == metric].set_index("rssd_id")
    vals = res["value"].reindex(ids).dropna()
    fig = _figure(10, 3.6)
    ax = fig.add_axes((0.05, 0.36, 0.9, 0.42))
    _style(ax)
    ax.set_yticks([])
    rng = np.random.default_rng(0)  # jitter only, fixed for identical bytes
    yj = rng.uniform(-0.25, 0.25, len(vals))
    ax.scatter(vals.to_numpy("float64"), yj, s=18, color=GREY, alpha=0.8, linewidth=0,
               label=f"peers with a value ({len(vals)})")  # fmt: skip
    show_position = state not in ("UNDERPOWERED", "NO_VALUE") and len(vals) > 0
    if show_position:
        q1, q2, q3 = np.quantile(vals.to_numpy("float64"), [0.25, 0.5, 0.75])
        ax.axvspan(q1, q3, color=GRID, alpha=0.6, zorder=0, label="peer interquartile range")
        ax.axvline(q2, color=TEXT2, linewidth=1, label="peer median")
    if pd.notna(r["value"]):
        ax.scatter([r["value"]], [0], s=110, marker="D" if state == "DESCRIPTOR" else "o",
                   facecolor=st.face, edgecolor=TEXT, hatch=st.hatch, linewidth=2.2, zorder=4,
                   label=f"{b.name(rssd)[:40]} ({st.label.lower()})")  # fmt: skip
    ax.set_ylim(-0.6, 0.6)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _pos: _fmt(metric, v)))
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.18), ncol=4, fontsize=7.5, frameon=False,
              labelcolor=TEXT)  # fmt: skip
    if state == "UNDERPOWERED":
        verdict = (
            f"UNDERPOWERED: {_int(r['contributing'])} contributing peers, fewer than "
            f"{b.meta['min_contributors']}. No interval, no quartile and no gap are reported."
        )
    elif state == "DESCRIPTOR":
        verdict = (
            f"DESCRIPTOR: position only, never gated. Percentile rank {r['rank'] * 100:.0f} "
            f"(95% interval {r['rank_low'] * 100:.0f}-{r['rank_high'] * 100:.0f}); "
            "higher means larger, not better."
        )
    elif state == "NO_VALUE":
        verdict = f"No value for the institution: {r.get('null_reason')}."
    else:
        verdict = (
            f"{st.label.upper()}. Percentile rank {r['rank'] * 100:.0f} (95% interval "
            f"{r['rank_low'] * 100:.0f}-{r['rank_high'] * 100:.0f}), quartile "
            f"{_int(r['quartile'])}. Gap to median {_gap(r)}."
        )
    fig.text(0.05, 0.81, textwrap.fill(verdict, 150), fontsize=9, color=TEXT, va="bottom")
    _header(fig, f"{_label(metric)}: {b.name(rssd)} among its peers",
            f"Against its {PEER_LABELS[peers]} · {b.target}")  # fmt: skip
    extra = ""
    if metric in INTERCHANGE_METRICS:
        extra = " Interchange is collected from FFIEC 051 filers in December only."
    caption = _footer(
        fig,
        [
            f"Period: {b.target}. {_peer_line(b, rssd, peers)}. Coverage: {_coverage(r)}.{extra}",
            _gate_line(b),
        ],
    )
    table = pd.DataFrame({"rssd_id": vals.index, "value": vals.to_numpy()})
    return Exhibit("quartile", f"Quartile position: {_label(metric)}", _png(fig), caption, table,
                   (state,))  # fmt: skip


# ---- 3. DuPont waterfall ----------------------------------------------------------------------
_TERM_METRIC = {t: m for t, m, _ in COMPONENTS}
_TERM_LABEL = {
    "revenue_yield": "Revenue yield",
    "noninterest_expense": "Noninterest expense (-)",
    "provision": "Provision (-)",
    "residual": "Residual: taxes, securities gains, other (not a metric)",
}


def dupont_waterfall(b: Bundle, rssd: int, peers: str) -> Exhibit:
    d = b.dupont[(b.dupont["rssd_id"] == rssd) & (b.dupont["peers"] == peers)]
    card = b.card(rssd, peers)
    roa_state = (
        str(card.at["return_on_assets", "gate"])
        if "return_on_assets" in card.index
        else ("NO_VALUE")
    )
    fig = _figure(10, 4.6)
    _header(fig, f"DuPont: {b.name(rssd)}'s return on assets against the peer mean",
            f"Against its {PEER_LABELS[peers]} · {b.target} · contributions in basis points of "
            "average assets")  # fmt: skip
    states = [roa_state]
    if d.empty or d["term"].isna().all():
        note = d["note"].iloc[0] if not d.empty else "no DuPont row"
        fig.text(0.5, 0.5, f"No DuPont split: {note}", ha="center", fontsize=10, color=TEXT)
        caption = _footer(fig, [f"Period: {b.target}. {_peer_line(b, rssd, peers)}."])
        return Exhibit("dupont", "DuPont waterfall", _png(fig), caption, d, tuple(states))
    d = d.set_index("term")
    ax = fig.add_axes((0.08, 0.27, 0.62, 0.55))
    _style(ax)
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    ax.grid(axis="x", visible=False)
    peer_roa, own_roa = (
        float(d["peer_roa"].iloc[0]) * 1e4,
        float(d["institution_roa"].iloc[0]) * 1e4,
    )
    labels = ["Peer mean ROA"] + [_TERM_LABEL[t] for t in d.index] + [b.name(rssd)[:22] + " ROA"]
    x = np.arange(len(labels))
    ax.bar(0, peer_roa, color=TEXT2, width=0.6, edgecolor=SURFACE, linewidth=2)
    running = peer_roa
    levels = [0.0, peer_roa, own_roa]
    rows = []
    for i, (term, r) in enumerate(d.iterrows(), start=1):
        c = float(r["contribution"]) * 1e4
        metric = _TERM_METRIC.get(str(term))
        state = str(card.at[metric, "gate"]) if metric in card.index else "DESCRIPTOR"
        if not metric:
            state = "NOT_A_METRIC"
        st = GATE_STATES[state]
        states.append(state)
        ax.bar(i, c, bottom=running, color=st.face, edgecolor=st.edge, hatch=st.hatch, width=0.6,
               linewidth=1.2)  # fmt: skip
        ax.text(i, running + c + (3 if c >= 0 else -3), f"{c:+.0f}", ha="center",
                va="bottom" if c >= 0 else "top", fontsize=8, color=TEXT)  # fmt: skip
        rows.append({"term": term, "institution": r["institution"], "peer_mean": r["peer_mean"],
                     "contribution_bp": c,
                     "gate_of_term": st.label})  # fmt: skip
        running += c
        levels.append(running)
    ax.bar(len(labels) - 1, own_roa, color=TEXT2, width=0.6, edgecolor=SURFACE, linewidth=2)
    for xi, v in ((0, peer_roa), (len(labels) - 1, own_roa)):
        ax.text(xi, v + (3 if v >= 0 else -3), f"{v:.0f}", ha="center",
                va="bottom" if v >= 0 else "top", fontsize=8, color=TEXT)  # fmt: skip
    ax.axhline(0, color=TEXT2, linewidth=0.8)
    lo, hi = min(levels), max(levels)
    pad = 0.15 * (hi - lo or 1)
    ax.set_ylim(lo - pad, hi + pad)
    ax.set_xticks(x, ["\n".join(textwrap.wrap(t, 16)) for t in labels], fontsize=7.5, color=TEXT)
    ax.set_ylabel("basis points of average assets", fontsize=8, color=TEXT2)
    roa = GATE_STATES[roa_state].label
    fig.text(0.73, 0.80, f"Return on assets against\nthe peer median: {roa}",
             fontsize=9, color=TEXT, va="top", weight="bold")  # fmt: skip
    fig.text(0.73, 0.66, textwrap.fill(
        "Each bar wears the gate state of its own metric. The DuPont gap is to the peer MEAN "
        "(means add up; medians do not), so it differs from the gate's gap to the median. "
        "The split is arithmetic: it tests nothing by itself.", 42), fontsize=7.5, color=TEXT2,
        va="top")  # fmt: skip
    leg = fig.add_axes((0.73, 0.27, 0.25, 0.2))
    leg.axis("off")
    _gate_legend(leg, states, loc="lower left")
    caption = _footer(
        fig,
        [
            f"Period: {b.target}. {_peer_line(b, rssd, peers)}.",
            f"Coverage: {int(d['peers_used'].iloc[0])} peers with every DuPont term in the mean; "
            f"{int(d['peers_excluded'].iloc[0])} excluded for a missing term.",
            _gate_line(b),
        ],
    )
    return Exhibit("dupont", "DuPont waterfall", _png(fig), caption, pd.DataFrame(rows),
                   tuple(dict.fromkeys(states)))  # fmt: skip


# ---- 4. Oaxaca split ------------------------------------------------------------------------
def _group(g: str) -> str:
    return {"mid_size_issuer": "mid-size issuers", "large_issuer": "large issuers"}.get(g, g)


def oaxaca_split(b: Bundle) -> Exhibit:
    m: dict = b.meta["oaxaca"]  # type: ignore[assignment]
    outcome = _label(str(m["outcome"]))
    fig = _figure(10, 4.2)
    _header(fig, f"Oaxaca-Blinder: what explains the {outcome.lower()} gap between issuer groups",
            f"{_group(GROUP_A)} against {_group(GROUP_B)} · {b.target} · "
            "endowment (characteristics) against coefficients (returns to them)")  # fmt: skip
    cov = (
        f"Coverage: {m['issuers']} card issuers; {m['n_a']} {_group(GROUP_A)} and "
        f"{m['n_b']} {_group(GROUP_B)} with complete data; {m['dropped']} dropped "
        "for a missing outcome or characteristic."
    )
    lines = [f"Period: {b.target}. Groups: {m['definition']}.", cov]
    states: tuple[str, ...]
    if not m["decomposed"]:
        ax = fig.add_axes((0.15, 0.28, 0.35, 0.5))
        _style(ax)
        ax.barh([0, 1], [m["n_a"], m["n_b"]], color=SURFACE, edgecolor=GREY, hatch="////",
                height=0.5)  # fmt: skip
        for yi, v in ((0, m["n_a"]), (1, m["n_b"])):
            ax.text(v + 0.3, yi, f"n = {v}", va="center", fontsize=8, color=TEXT)
        ax.axvline(m["minimum"], color=TEXT, linewidth=1.2, linestyle=(0, (3, 2)))
        ax.text(m["minimum"], 1.45, f"minimum {m['minimum']} per group", fontsize=8, color=TEXT,
                ha="center")  # fmt: skip
        ax.set_yticks([0, 1], [_group(GROUP_A), _group(GROUP_B)], fontsize=8)
        ax.set_xlabel("institutions with complete data", fontsize=8, color=TEXT2)
        ax.set_xlim(0, max(m["minimum"], m["n_a"], m["n_b"]) * 1.25)
        fig.text(0.54, 0.72, "No decomposition.", fontsize=12, color=TEXT, weight="bold")
        fig.text(0.54, 0.64, textwrap.fill(
            f"UNDERPOWERED: {m['n_a']} and {m['n_b']} institutions, against a minimum of "
            f"{m['minimum']} in each group. No point estimate and no interval are produced, "
            "so there is nothing to split.", 50), fontsize=9, color=TEXT, va="top")  # fmt: skip
        states = ("UNDERPOWERED",)
        table = pd.DataFrame({"group": [GROUP_A, GROUP_B], "n": [m["n_a"], m["n_b"]]})
    else:
        t = b.oaxaca.set_index("component")
        g = t.loc["gap"]
        excludes = bool(g["gap_excludes_zero"])
        ax = fig.add_axes((0.08, 0.28, 0.55, 0.5))
        _style(ax)
        comps = ["gap"] + (["endowment", "unexplained"] if excludes else [])
        y = np.arange(len(comps))[::-1]
        for yi, c in zip(y, comps, strict=True):
            r = t.loc[c]
            ax.plot([r["low"], r["high"]], [yi, yi], color=TEXT2, linewidth=2)
            ax.scatter([r["estimate"]], [yi], s=60, color=BLUE if c != "gap" else TEXT, zorder=3)
        ax.axvline(0, color=TEXT2, linewidth=0.8)
        ax.set_yticks(y, [c.capitalize() for c in comps], fontsize=8)
        ax.set_xlabel(f"{outcome} difference ({_group(GROUP_A)} minus "
                      f"{_group(GROUP_B)}), 95% interval", fontsize=8,
                      color=TEXT2)  # fmt: skip
        if excludes:
            msg = (
                "The gap's interval excludes 0. Endowment is the part explained by the "
                "structural characteristics; unexplained is the part due to different "
                "coefficients. Intervals are bootstrap percentiles."
            )
            states = ("SIGNIFICANT",)
        else:
            msg = (
                f"The gap's interval includes 0 ({g['low']:+.2f} to {g['high']:+.2f}): there is no "
                "distinguishable gap, so no decomposition is plotted. Splitting it would "
                "apportion noise."
            )
            states = ("NOT_SIGNIFICANT",)
        fig.text(0.66, 0.74, textwrap.fill(msg, 40), fontsize=9, color=TEXT, va="top")
        table = t.reset_index()
        lines.append(f"Bootstrap resamples: {m['resamples']}; identity error at most "
                     f"{m.get('max_identity_error', 0):.1e}.")  # fmt: skip
    caption = _footer(fig, lines)
    return Exhibit("oaxaca", "Oaxaca split", _png(fig), caption, table, states)


def _short_why(why: object) -> str:
    w = str(why or "")
    for key, short in (("excluded", "excluded"), ("December", "Dec. only"),
                       ("not in the panel", "not filed"), ("no peer", "no peers"),
                       ("no value", "no value")):  # fmt: skip
        if key in w:
            return short
    return "missing"


# ---- 5. rank migration ----------------------------------------------------------------------
def rank_migration(b: Bundle, rssd: int, peers: str, metric: str) -> Exhibit:
    r = b.ranks
    r = r[(r["rssd_id"] == rssd) & (r["peers"] == peers) & (r["metric"] == metric)]
    r = r.set_index("report_date").reindex(b.quarters)
    card = b.card(rssd, peers)
    state = str(card.at[metric, "gate"]) if metric in card.index else "NO_VALUE"
    fig = _figure(10, 4.2)
    ax = fig.add_axes((0.07, 0.36, 0.88, 0.44))
    _style(ax)
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    x = np.arange(len(b.quarters))
    rank = (r["rank"].astype("float64") * 100).to_numpy()
    # NaN breaks the line: a missing quarter is a gap, never bridged or carried forward.
    ax.plot(x, rank, color=BLUE, linewidth=2, marker="o", markersize=6,
            markerfacecolor=BLUE, markeredgecolor=SURFACE)  # fmt: skip
    for xi, (_q, row) in zip(x, r.iterrows(), strict=True):
        if pd.isna(row["rank"]):
            ax.scatter([xi], [-6], marker="x", s=40, color=TEXT, zorder=3, clip_on=False)
            ax.text(float(xi), 3, _short_why(row.get("why_missing")), ha="center", va="bottom",
                    fontsize=6.5, color=TEXT, rotation=90)  # fmt: skip
    ax.set_ylim(-10, 105)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_xlim(-0.5, len(x) - 0.5)
    counts = r["contributing"].fillna(0).astype(int)
    ax.set_xticks(
        x,
        [f"{q[:4]}\nQ{(int(q[5:7]) - 1) // 3 + 1}\nn={n}" for q, n in zip(b.quarters, counts,
                                                                       strict=True)],
        fontsize=7.5,
    )  # fmt: skip
    ax.set_ylabel("percentile rank among peers", fontsize=8, color=TEXT2)
    hib = METRICS[metric].higher_is_better if metric in METRICS else None
    direction = (
        "higher rank = larger value (descriptor: not better or worse)" if hib is None
        else "higher rank = larger value; higher is better" if hib
        else "higher rank = larger value; LOWER is better"
    )  # fmt: skip
    st = GATE_STATES.get(state, GATE_STATES["NO_VALUE"])
    _header(fig, f"Rank migration: {_label(metric)}, {b.name(rssd)}",
            f"Against its {PEER_LABELS[peers]} (membership fixed at {b.target}) · "
            f"{len(b.quarters)} quarters · {direction}")  # fmt: skip
    fig.text(0.07, 0.83, f"Position only: no quarter-to-quarter test. Gate at {b.target}: "
             f"{st.label}.", fontsize=8.5, color=TEXT)  # fmt: skip
    missing = int(r["rank"].isna().sum())
    reasons = sorted({str(w) for w in r["why_missing"].dropna()})
    lines = [
        f"Period: {b.quarters[0]} to {b.quarters[-1]}. {_peer_line(b, rssd, peers)}.",
        f"Coverage: {len(b.quarters) - missing} of {len(b.quarters)} quarters ranked; missing "
        "quarters are gaps (x), with the reason, and are never interpolated or carried forward. "
        "n = peers with a value that quarter.",
        *(f"Missing: {w}." for w in reasons),
    ]
    if metric in INTERCHANGE_METRICS:
        lines.append(
            "Interchange is collected from FFIEC 051 filers in December only, so this series "
            "has one point a year (three across the span), not twelve."
        )
    caption = _footer(fig, lines)
    table = r.reset_index()[["report_date", "value", "rank", "contributing", "why_missing"]]
    return Exhibit("rank_migration", f"Rank migration: {_label(metric)}", _png(fig), caption,
                   table, (state,))  # fmt: skip


def _short(name: str) -> str:
    return name.replace(", NATIONAL ASSOCIATION", " N.A.").replace(
        ", National Association", " N.A."
    )


# ---- 6. peer grouping: our clusters against UBPR's published groups -------------------------
def peer_grouping(b: Bundle, rssd: int | None = None) -> Exhibit:
    banks = b.banks.set_index("rssd_id")
    card_id = b.meta["card_cluster"]
    fig = _figure(13, 6.4)
    ax = fig.add_axes((0.06, 0.2, 0.42, 0.62))
    _style(ax)
    ax.grid(axis="y", color=GRID, linewidth=0.6)
    share = banks["card_share_of_loans"] * 100
    lta = banks["loans_to_assets"] * 100
    ax.scatter(share, lta, s=6, color=GRID, linewidth=0, label="all other clustered banks")
    members = banks[banks["cluster"] == card_id] if card_id is not None else banks.iloc[:0]
    is_card = members["ubpr_group"].astype(str).str.startswith("X")
    elsewhere = members[~is_card]
    ax.scatter(members.loc[is_card, "card_share_of_loans"] * 100,
               members.loc[is_card, "loans_to_assets"] * 100, s=70, color=BLUE,
               edgecolor=SURFACE, linewidth=1.5, zorder=3,
               label=f"card cluster, UBPR card specialist ({int(is_card.sum())})")  # fmt: skip
    ax.scatter(elsewhere["card_share_of_loans"] * 100, elsewhere["loans_to_assets"] * 100, s=90,
               color=ORANGE, marker="D", edgecolor=SURFACE, linewidth=1.5, zorder=4,
               label=f"card cluster, UBPR classifies elsewhere ({len(elsewhere)})")  # fmt: skip
    for rid, row in elsewhere.iterrows():
        right = row["card_share_of_loans"] > 0.75  # label to the left near the right edge
        ax.annotate(f"{_short(b.name(_int(rid)))}\nUBPR {row['ubpr_group']}",
                    (row["card_share_of_loans"] * 100, row["loans_to_assets"] * 100),
                    xytext=(-8, 10) if right else (8, -4), textcoords="offset points",
                    ha="right" if right else "left", fontsize=7.5, color=TEXT,
                    weight="bold")  # fmt: skip
    ax.axvline(50, color=TEXT, linewidth=1, linestyle=(0, (4, 2)))
    ax.axhline(50, color=TEXT2, linewidth=1, linestyle=(0, (1, 2)))
    ax.text(51, 101, "UBPR test 1: card loans > 50% of loans", fontsize=7, color=TEXT, va="bottom")
    ax.text(101, 51, "UBPR test 2 (approx.)", fontsize=7, color=TEXT2, ha="right", va="bottom")
    ax.set_xlim(-2, 103)
    ax.set_ylim(0, 105)
    ax.set_xlabel("card loans, % of total loans", fontsize=8.5, color=TEXT2)
    ax.set_ylabel("loans, % of total assets", fontsize=8.5, color=TEXT2)
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.11), ncol=2, fontsize=7.5, frameon=False,
              labelcolor=TEXT)  # fmt: skip

    # Right: the card cluster, bank by bank.
    tbl = members.assign(share=members["card_share_of_loans"], lta=members["loans_to_assets"])
    tbl = tbl.sort_values("share", ascending=False)
    x0, y0, dy = 0.53, 0.80, min(0.042, 0.6 / max(len(tbl), 1))
    heads = (("Card cluster member", 0.0), ("UBPR", 0.22), ("Card/loans", 0.29),
             ("Loans/assets", 0.36), ("Assets", 0.43))  # fmt: skip
    for t, dx in heads:
        fig.text(x0 + dx, y0 + 0.02, t, fontsize=8, color=TEXT2, weight="bold")
    rows = []
    for i, (rid, row) in enumerate(tbl.iterrows()):
        y = y0 - i * dy
        out = not str(row["ubpr_group"]).startswith("X")
        mark = "*" if bool(row.get("is_medoid")) else ""
        style: dict[str, Any] = {"color": TEXT, "fontsize": 8,
                                 "weight": "bold" if out else "normal"}  # fmt: skip
        fig.text(x0 - 0.012, y, "\u25c6" if out else "\u25cf", fontsize=8,
                 color=ORANGE if out else BLUE)  # fmt: skip
        fig.text(x0, y, (_short(b.name(_int(rid)))[:34] + mark), **style)
        fig.text(x0 + 0.22, y, str(row["ubpr_group"]), **style)
        fig.text(x0 + 0.29, y, f"{row['share'] * 100:.1f}%", **style)
        fig.text(x0 + 0.36, y, f"{row['lta'] * 100:.0f}%", **style)
        fig.text(x0 + 0.43, y, _fmt("total_assets", row["total_assets"]), **style)
        if rssd is not None and _int(rid) == rssd:
            fig.text(x0 - 0.03, y, "\u25b6", fontsize=8, color=TEXT)  # the selected bank
        rows.append({"rssd_id": _int(rid), "name": b.name(_int(rid)),
                     "ubpr_group": row["ubpr_group"],
                     "card_share_of_loans": row["share"], "loans_to_assets": row["lta"],
                     "total_assets": row["total_assets"], "ubpr_classifies_elsewhere": out,
                     "medoid": bool(row.get("is_medoid"))})  # fmt: skip
    note_y = y0 - len(tbl) * dy - 0.03
    names = ", ".join(
        f"{_short(b.name(_int(r)))} ({g})" for r, g in elsewhere["ubpr_group"].items()
    )
    fig.text(x0, note_y, textwrap.fill(
        f"UBPR calls a bank a credit card specialist only if card loans exceed 50% of loans AND "
        f"loans plus securitized and sold cards exceed 50% of assets. The card cluster holds "
        f"{int(is_card.sum())} UBPR card specialists and {len(elsewhere)} banks UBPR classifies "
        f"elsewhere: {names}. Each misses one cut-off.", 88), fontsize=7.5, color=TEXT,
        va="top")  # fmt: skip
    n_card_total = int(banks["ubpr_group"].astype(str).str.startswith("X").sum())
    _header(
        fig,
        "Our card cluster holds all of UBPR's card specialists"
        if n_card_total == int(is_card.sum())
        else "Our card cluster against UBPR's card specialists",
        f"Medoid clusters on structure only (k = {b.meta['k']}, {b.meta['clustered']} banks) "
        f"against UBPR's published peer groups · {b.target}",
    )
    caption = _footer(
        fig,
        [
            f"Period: {b.target}. Coverage: {b.meta['clustered']} banks clustered; "
            f"{b.meta['not_clustered']} not clustered for a missing feature. UBPR card "
            f"specialists in the panel: {n_card_total}; in the card cluster: {int(is_card.sum())}."
            f" Agreement of all {b.meta['k']} clusters with UBPR's groups: ARI "
            f"{_float(b.meta['ari']):.3f}. * = cluster medoid.",
            "UBPR test 2 is drawn on loans/assets only: securitized and sold card balances are not "
            "loaded here, so the dotted line is an approximation of UBPR's test, not the test.",
        ],
    )
    return Exhibit("peer_grouping", "Peer grouping: our clusters against UBPR", _png(fig),
                   caption, pd.DataFrame(rows), ())  # fmt: skip


# ---- 7. interchange coverage ----------------------------------------------------------------
def interchange_coverage(b: Bundle, rssd: int | None = None) -> Exhibit:
    t = b.interchange
    years = sorted(t["report_date"].unique()) if len(t) else []
    latest = years[-1] if years else b.target
    cur = t[t["report_date"] == latest].set_index("cluster").sort_index()
    own_cluster = (
        _int(b.banks.set_index("rssd_id").at[rssd, "cluster"]) if rssd is not None else None
    )
    fig = _figure(11, 2.8 + 0.3 * len(cur))
    ax = fig.add_axes((0.13, 0.26, 0.5, 0.56))
    _style(ax)
    cols = (("disclosers", BLUE, "disclosers"),
            ("eligible_non_disclosers", ORANGE, "eligible, not disclosing"),
            ("not_applicable", GREY, "not applicable"))  # fmt: skip
    totals = cur[[c for c, _, _ in cols]].sum(axis=1).replace(0, np.nan)
    y = np.arange(len(cur))[::-1]
    left = np.zeros(len(cur))
    for c, colour, label in cols:
        share = (cur[c] / totals).fillna(0).to_numpy() * 100
        ax.barh(y, share, left=left, color=colour, edgecolor=SURFACE, linewidth=2, height=0.7,
                label=label)  # fmt: skip
        left += share
    for yi, (_cl, row) in zip(y, cur.iterrows(), strict=True):
        ax.text(102, yi, f"{int(row['disclosers'])} / {int(row['eligible_non_disclosers'])} / "
                f"{int(row['not_applicable'])}", va="center", fontsize=7, color=TEXT,
                clip_on=False)  # fmt: skip
    ax.text(102, len(cur) - 0.3, "disc. / elig. / n.a.", fontsize=7, color=TEXT2,
            va="bottom", clip_on=False)  # fmt: skip
    labels = [
        ("not clustered" if cl == -1 else f"cluster {cl}")
        + (" (card)" if cl == b.meta["card_cluster"] else "")
        + (" \u25c0" if cl == own_cluster else "")
        for cl in cur.index
    ]
    ax.set_yticks(y, labels, fontsize=7.5)
    ax.set_xlim(0, 100)
    ax.set_xlabel(f"share of banks in the peer group, {latest} (%)", fontsize=8, color=TEXT2)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, fontsize=7.5, frameon=False,
              labelcolor=TEXT)  # fmt: skip
    # Side panel: each December, all groups together.
    ax2 = fig.add_axes((0.8, 0.5, 0.17, 0.32))
    _style(ax2)
    tot = t.groupby("report_date")[[c for c, _, _ in cols]].sum()
    bottom = np.zeros(len(tot))
    for c, colour, _ in cols:
        ax2.bar(range(len(tot)), tot[c], bottom=bottom, color=colour, edgecolor=SURFACE,
                linewidth=1, width=0.7)  # fmt: skip
        bottom += tot[c].to_numpy()
    for xi, v in enumerate(tot["disclosers"]):
        ax2.text(xi, bottom[xi], f"{int(v)} disc.", ha="center", va="bottom", fontsize=7,
                 color=TEXT)  # fmt: skip
    ax2.set_xticks(range(len(tot)), [d[:4] for d in tot.index], fontsize=7.5)
    ax2.set_title("All banks, each December", fontsize=8, color=TEXT, pad=12)
    fig.text(0.76, 0.42, textwrap.fill(
        "Interchange is collected from FFIEC 051 filers in December only, so the series has "
        f"one point a year: {len(years)} across the span, not {len(b.quarters)}.", 44),
        fontsize=7.5, color=TEXT2, va="top")  # fmt: skip
    _header(
        fig,
        "Interchange coverage by peer group",
        f"Who discloses interchange (RI-E 1.f) · {latest} · medoid-cluster peer groups",
    )
    caption = _footer(
        fig,
        [
            f"Period: {', '.join(years)} (Decembers only). Coverage at {latest}: "
            f"{int(cur['disclosers'].sum())} disclosers, "
            f"{int(cur['eligible_non_disclosers'].sum())} eligible non-disclosers, "
            f"{int(cur['not_applicable'].sum())} not applicable.",
            "Not applicable: the card book is below the interchange materiality floor "
            "(card loans under $100 million or under 5% of loans). No interchange claim is made "
            "for a bank without a disclosed value.",
        ],
    )
    return Exhibit("interchange_coverage", "Interchange coverage", _png(fig), caption,
                   t.copy(), ())  # fmt: skip


# ---- the set ----------------------------------------------------------------------------------
def exhibit_set(b: Bundle, rssd: int, peers: str, metric: str) -> list[Exhibit]:
    """Every exhibit for one institution, peer definition and metric, in deck order. The
    peer-definition-free exhibits (peer grouping, Oaxaca, interchange coverage) are the same
    whichever definition is asked for."""
    makers: list[Callable[[], Exhibit]] = [
        lambda: peer_grouping(b, rssd),
        lambda: scorecard(b, rssd, peers),
        lambda: quartile_position(b, rssd, peers, metric),
        lambda: dupont_waterfall(b, rssd, peers),
        lambda: rank_migration(b, rssd, peers, metric),
        lambda: oaxaca_split(b),
        lambda: interchange_coverage(b, rssd),
    ]
    return [m() for m in makers]
