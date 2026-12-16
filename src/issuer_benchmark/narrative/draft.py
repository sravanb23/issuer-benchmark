"""Draft generation behind an interface: one well-structured model call, no framework.

The generator gets a **fact sheet** and nothing else. A fact sheet holds computed results
only: metric values, gate outcomes, coverage and peer membership, each figure already
formatted and wrapped in the citation marker the writer must copy. It never carries the
raw panel, so the writer has nothing to compute a number from. The sheet states, per
metric, which claim kinds the gate permits and what may not be said: nothing material
that the gate did not mark material, no gap or performance language for descriptors, no
interchange claim without coverage.

``DraftModel`` is the swappable interface. ``AnthropicModel`` is one implementation, over
the Anthropic SDK, an optional dependency (``pip install issuer-benchmark[narrative]``). It
uses exactly one configured model, ``DRAFT_MODEL``, with no fallback: a refusal fails the
run, naming the model and the reason.
Credentials come from the environment, which the SDK resolves; no key is ever passed,
stored or logged here. Tests use stubs and never call a model.

NO RETRY. ``generate_and_validate`` makes exactly one call and returns the draft with its
validation report, pass or fail. A draft that fails validation is reported, never quietly
regenerated: a harness that retries until green validates nothing.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Protocol

import pandas as pd

from issuer_benchmark.analysis.significance import DEFAULT_FLOOR, MIN_CONTRIBUTORS
from issuer_benchmark.metrics.dictionary import METRICS, Unit
from issuer_benchmark.narrative.validate import (
    GATE_COLUMN,
    TOLERANCES,
    PipelineContext,
    Report,
    validate,
)

__all__ = [
    "DRAFT_MODEL",
    "SYSTEM_PROMPT",
    "AnthropicModel",
    "Draft",
    "DraftModel",
    "FactSheet",
    "GenerationError",
    "fact_sheet",
    "format_figure",
    "generate",
    "generate_and_validate",
]

# The one model drafts are generated with. No fallback model exists anywhere in this module.
DRAFT_MODEL = "claude-opus-5-5"
INTERCHANGE = "interchange_yield"


class DraftModel(Protocol):
    """Anything that turns (system, prompt) into text. The validator never sees which."""

    name: str

    def complete(self, system: str, prompt: str) -> str: ...


class GenerationError(RuntimeError):
    """The model returned no usable draft (refusal, truncation, empty). Not retried."""


@dataclass(frozen=True)
class Draft:
    text: str
    model: str  # provenance for the record; never an input to validation
    prompt_sha256: str


# --- formatting figures ------------------------------------------------------------------
_PRECISION = {"bp": 0, "pp": 2, "pct": 2, "usd_k": 0, "usd_mn": 0, "usd_bn": 2, "iqr": 2}


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def format_figure(x: float, unit: str, *, signed: bool = False) -> str:
    """The display text for a figure at the precision its tolerance assumes."""
    if unit == "pctile":
        return f"{_ordinal(round(x))} percentile"
    if unit == "count":
        return str(int(round(x)))
    p = _PRECISION[unit]
    sign = "+" if signed else ""
    num = f"{x:{sign},.{p}f}"
    if unit.startswith("usd"):  # the sign goes before the dollar sign: "+$5 million"
        lead, digits = (num[0], num[1:]) if num[0] in "+-" else ("", num)
        word = {"usd_k": "thousand", "usd_mn": "million", "usd_bn": "billion"}[unit]
        return f"{lead}${digits} {word}"
    return {
        "bp": f"{num} bp",
        "pp": f"{num} pp",
        "pct": f"{num}%",
        "iqr": f"{num} IQR",
    }[unit]


def _preferred(metric: str, stat: str) -> tuple[str, float]:
    unit = METRICS[metric].unit
    if stat in ("value", "peer_median"):
        return {
            Unit.RATIO: ("pct", 100.0),
            Unit.PERCENT: ("pct", 1.0),
            Unit.USD_THOUSANDS: ("usd_mn", 1e-3),
        }[unit]
    if stat == "gap_to_median":
        return {
            Unit.RATIO: ("bp", 10_000.0),
            Unit.PERCENT: ("pp", 1.0),
            Unit.USD_THOUSANDS: ("usd_mn", 1e-3),
        }[unit]
    return {
        "gap_to_median_iqr": ("iqr", 1.0),
        "percentile": ("pctile", 100.0),
        "peers_contributing": ("count", 1.0),
    }[stat]


def _marker(metric: str, rssd: int, period: str, stat: str, peers: str, raw: float) -> str:
    unit, factor = _preferred(metric, stat)
    display = format_figure(raw * factor, unit, signed=stat.startswith("gap"))
    return (
        f"[{display}]{{fig metric={metric} rssd={rssd} period={period} stat={stat} "
        f"peers={peers} unit={unit}}}"
    )


# --- the fact sheet ----------------------------------------------------------------------
@dataclass(frozen=True)
class FactSheet:
    rssd: int
    period: str
    peers: str
    name: str
    body: str  # the computed results, each figure as a ready-to-copy marker

    def prompt(self) -> str:
        return (
            f"Write a short benchmarking narrative for {self.name} against its "
            f"{'medoid-cluster' if self.peers == 'cluster' else 'nearest-neighbour'} peers. "
            "Use only the facts below.\n\n" + self.body
        )


_CLAIM_KIND = {
    "SIGNIFICANT_AND_LARGE": "material",
    "SIGNIFICANT_BUT_SMALL": "small",
    "NOT_SIGNIFICANT": "not_significant",
    "UNDERPOWERED": "underpowered",
}


def _gate_text(cell: str, gap: float | None) -> tuple[str, str]:
    side = "" if gap is None else ("above" if gap > 0 else "below")
    return {
        "SIGNIFICANT_AND_LARGE": (
            f"MATERIAL, {side} peers",
            f"material (dir={side}). You may call this gap material or meaningful.",
        ),
        "SIGNIFICANT_BUT_SMALL": (
            f"SIGNIFICANT BUT SMALL, {side} peers",
            f"small (dir={side}). Say it is statistically significant but small; never call "
            "it material, meaningful, large or substantial.",
        ),
        "NOT_SIGNIFICANT": (
            "NOT SIGNIFICANT",
            "not_significant. Say no difference from peers was established. Do not give a "
            "direction, and do not say it is in line with, similar to or comparable to peers.",
        ),
        "UNDERPOWERED": (
            f"UNDERPOWERED (fewer than {MIN_CONTRIBUTORS} peers report it)",
            "underpowered. Say there were too few reporting peers to test it. Do not give a "
            "direction, a gap or any comparison with peers.",
        ),
    }[cell]


def fact_sheet(ctx: PipelineContext, rssd: int, period: str, peers: str = "cluster") -> FactSheet:
    """The computed results for one institution, period and peer definition, as the
    generator will see them. Built from the same scorecard the validator recomputes."""
    card = ctx.scorecard(rssd, period, peers)
    name = str(ctx.names.get(rssd, f"RSSD {rssd}")) if ctx.names is not None else f"RSSD {rssd}"
    lines: list[str] = []
    interchange_ok = False
    for metric, row in card.iterrows():
        m = str(metric)
        d = METRICS[m]
        sig = row["significance_raw"]
        direction = {True: "higher is better", False: "lower is better", None: "no direction"}[
            d.higher_is_better
        ]
        head = f"## {m}: {d.label} ({direction})"
        claim = (
            f"[<your words>]{{claim kind=KIND metric={m} rssd={rssd} period={period} "
            f"peers={peers}EXTRA}}"
        )
        if sig == "NO_VALUE":
            lines += [head, f"No value ({row['null_reason']}). Do not mention this metric.", ""]
            continue

        def fig(stat: str, raw: object, m: str = m) -> str:
            p = "none" if stat == "value" else peers
            return _marker(m, rssd, period, stat, p, float(raw))  # type: ignore[arg-type]

        value = fig("value", row["value"])
        count = fig("peers_contributing", row["contributing"])
        if m == INTERCHANGE and sig not in ("UNDERPOWERED", "NO_VALUE"):
            interchange_ok = True
        block = [head, f"value: {value}", f"peers reporting: {count}"]
        if sig == "DESCRIPTOR":
            block += [
                "gate: DESCRIPTOR. This metric describes what kind of bank this is. It is "
                "never tested: no gap, no significance, no better or worse.",
                f"peer median: {fig('peer_median', row['peer_median'])}",
                f"percentile: {fig('percentile', row['rank'])}",
                "permitted claim, position only: "
                + claim.replace("KIND", "position").replace(
                    "EXTRA", f" quartile={int(row['quartile'])}"
                ),
            ]
        else:
            cell = str(row[GATE_COLUMN])
            gap = None if pd.isna(row.get("gap")) else float(row["gap"])
            label, rule = _gate_text(cell, gap)
            block.append(f"gate (BH-adjusted, floor {DEFAULT_FLOOR:g} IQR): {label}")
            if cell != "UNDERPOWERED":
                block += [
                    f"peer median: {fig('peer_median', row['peer_median'])}",
                    f"gap to peer median: {fig('gap_to_median', gap or 0.0)}",
                    f"gap / peer IQR: {fig('gap_to_median_iqr', row['standardized_gap'])}",
                    f"percentile: {fig('percentile', row['rank'])}",
                ]
            kind = _CLAIM_KIND[cell]
            extra = f" dir={'above' if (gap or 0) > 0 else 'below'}" if kind in (
                "material", "small"
            ) else ""  # fmt: skip
            block += [
                f"permitted claim: {claim.replace('KIND', kind).replace('EXTRA', extra)}",
                f"rule: {rule}",
            ]
        lines += [*block, ""]
    if not interchange_ok:
        lines += [
            "## interchange",
            "Interchange has no usable coverage here (no value, or too few reporting peers). "
            "Make no claim about interchange income at all.",
            "",
        ]
    members: list[int] = (
        [int(i) for i in ctx.groups.index[ctx.groups == ctx.groups.get(rssd)]]
        if peers == "cluster"
        else []
    )
    if members:
        lines.append(
            f"peer group: the institution's medoid cluster "
            f"({_count_escape([int(i) for i in members if int(i) != rssd])} peers)."
        )
    return FactSheet(rssd, period, peers, name, "\n".join(lines))


def _count_escape(ids: list[int]) -> str:
    return f"[{len(ids)}]{{lit count of={','.join(map(str, ids))}}}"


SYSTEM_PROMPT = f"""You write benchmarking narratives for bank analysts. Every number in \
your text is checked by a program that recomputes it, and every comparison with peers is \
checked against a statistical gate. A draft with one unchecked number fails.

Rules:
1. Every figure must be copied exactly as it appears in the fact sheet, marker and all: \
[display]{{fig ...}}. Never compute, convert, round, add or compare numbers yourself, and \
never edit a marker.
2. No numerals and no number words outside a marker, including "one", "twice", "half", \
"percent". The only exceptions are written as escapes: a year [2025]{{lit year}}, a date \
[December 31, 2025]{{lit date value=2025-12-31}}, an RSSD ID [1001]{{lit rssd}}, or a count \
of entities you name, given in the fact sheet as [n]{{lit count of=...}}.
3. Any statement comparing the institution with its peers (above, below, higher, lower, \
gap, material, meaningful, significant, outperforms, lags, in line with, quartile, \
percentile) must sit inside the claim marker the fact sheet gives for that metric: replace \
<your words> with your sentence fragment. You may put that metric's figure markers inside \
it. Use only the claim kind the fact sheet permits.
4. Only a MATERIAL gate result may be called material, meaningful, large or substantial. \
SIGNIFICANT BUT SMALL is "statistically significant but small". NOT SIGNIFICANT means no \
difference was established, which is not the same as being in line with peers. \
UNDERPOWERED means too few peers reported it to test anything: give no direction.
5. A DESCRIPTOR (total assets, card share of loans, and similar) gets only a position \
claim. Never describe a gap, a significance or better or worse performance for it.
6. Make no claim about interchange income unless the fact sheet gives it a gate result.
7. The gate is Benjamini-Hochberg-adjusted at a floor of {DEFAULT_FLOOR:g} IQR. Do not \
mention other floors or unadjusted results.
8. Output only the narrative: a few short paragraphs of plain text, no headings, no lists, \
no preamble.

Figure tolerances, for reference: {", ".join(f"{k} {v:g}" for k, v in TOLERANCES.items())}."""


def generate(model: DraftModel, sheet: FactSheet) -> Draft:
    """Exactly one model call."""
    prompt = sheet.prompt()
    text = model.complete(SYSTEM_PROMPT, prompt)
    if not text.strip():
        raise GenerationError("the model returned an empty draft")
    digest = hashlib.sha256((SYSTEM_PROMPT + "\n" + prompt).encode()).hexdigest()
    return Draft(text=text, model=model.name, prompt_sha256=digest)


def generate_and_validate(
    model: DraftModel, sheet: FactSheet, ctx: PipelineContext
) -> tuple[Draft, Report]:
    """One draft, validated once. A failing report is returned as is, never retried."""
    draft = generate(model, sheet)
    return draft, validate(draft.text, ctx)


class AnthropicModel:
    """``DraftModel`` over the Anthropic Messages API (SDK, optional dependency).

    ONE MODEL. The request names exactly one model (``DRAFT_MODEL`` unless another is passed
    explicitly) and carries no fallback: if that model declines, the run fails with the
    model's name and the refusal reason. It never quietly produces a draft from a different
    model. A response reporting any model other than the one requested is also a failure.
    This is the no-retry rule again: a mechanism that turns a failure into an apparent
    success hides the thing worth knowing.

    Refusal, truncation and substitution raise ``GenerationError``; none is retried.
    """

    def __init__(
        self,
        model: str = DRAFT_MODEL,
        *,
        max_tokens: int = 16_000,
        effort: str = "high",
        client: Any = None,
    ) -> None:
        self.name = model
        self.max_tokens = max_tokens
        self.effort = effort
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:  # pragma: no cover - depends on the environment
                raise GenerationError(
                    "the anthropic package is not installed: "
                    "pip install issuer-benchmark[narrative]"
                ) from exc
            self._client = anthropic.Anthropic()  # credentials from the environment
        return self._client

    def complete(self, system: str, prompt: str) -> str:
        response = self._get_client().messages.create(
            model=self.name,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": self.effort},
        )
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) or "no category given"
            explanation = getattr(details, "explanation", None) or "no explanation given"
            raise GenerationError(
                f"{self.name} declined to write the draft ({category}): {explanation}"
            )
        served = getattr(response, "model", None)
        if served != self.name:
            raise GenerationError(f"requested {self.name} but the response came from {served}")
        if response.stop_reason == "max_tokens":
            raise GenerationError(f"{self.name}: the draft was cut off at max_tokens")
        return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
