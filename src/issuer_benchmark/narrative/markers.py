"""Citation markers: the format every figure, gate claim and non-figure numeral in a
narrative is written in, and the parser that reads them back.

A narrative is plain text in which three kinds of span carry a marker, written
``[display]{kind key=value ...}``. The display text is what a reader sees, and the braces
hold what a machine needs. ``render`` turns markers into footnotes for reading.

FIGURE. A number the pipeline computed (a marker may wrap across lines)::

    [+50 bp]{fig metric=return_on_assets rssd=1001 period=2025-12-31
             stat=gap_to_median peers=cluster unit=bp}

Every key is mandatory. A figure missing any one of them cannot be recomputed, so it is a
parse error, never a pass:

* ``metric``: a metric-dictionary key.
* ``rssd``: the entity.
* ``period``: the report date, ISO ``YYYY-MM-DD``.
* ``stat``: which figure. One of ``value`` (the institution's own value), ``peer_median``,
  ``gap_to_median`` (value minus the median of the peers' values), ``gap_to_median_iqr``
  (that gap over the peers' interquartile range), ``percentile`` (mid-rank position among
  the peers) or ``peers_contributing`` (how many peers have a value). The only peer
  statistic the gate computes is the median, and the stat name says so.
* ``peers``: the comparison context. ``cluster`` is the medoid-cluster peer group and
  ``knn`` the nearest-neighbour peer set. ``none`` is required for ``stat=value``, which
  involves no peers, and forbidden otherwise.
* ``unit``: the unit the display is written in (``DISPLAY_UNITS``). It must suit the
  metric's dictionary unit and the stat: basis points are not percentage points.

The display must hold exactly one numeral, and its unit word must agree with ``unit``.

CLAIM. A statement about the materiality gate, wrapping the words that make it. It may
contain figure markers::

    [[+50 bp]{fig ...} above the peer median, a material gap]{claim kind=material
        metric=return_on_assets rssd=1001 period=2025-12-31 peers=cluster dir=above}

* ``kind``: ``material``, ``small`` (significant but small), ``not_significant``,
  ``underpowered`` or ``position`` (a quartile statement).
* ``metric``, ``rssd``, ``period`` and ``peers`` (``cluster`` or ``knn``): all required.
* ``dir`` (``above`` or ``below``): required for ``material`` and ``small``, forbidden
  otherwise.
* ``quartile`` (1 to 4): required for ``position``, forbidden otherwise.

There is no floor key and no raw-versus-BH key. A claim is checked against the gate as the
methodology fixes it: BH-adjusted, at the default floor. A narrative cannot shop for a
floor.

ESCAPE. A numeral that is genuinely not a figure. Every escape is listed in the
validator's output, and each kind is checked as far as it can be:

* ``[2025]{lit year}``: a four-digit year between 1900 and 2100.
* ``[December 31, 2025]{lit date value=2025-12-31}``: the display must parse to ``value``.
* ``[852218]{lit rssd}``: an RSSD ID, which must exist in the pipeline.
* ``[3]{lit count of=852218,476810,480228}``: a count of named entities. It must equal the
  number of distinct IDs listed, and each must exist.

Nothing else may be escaped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = [
    "CLAIM_KINDS",
    "DISPLAY_UNITS",
    "ESCAPE_KINDS",
    "PEERS",
    "STATS",
    "Claim",
    "Document",
    "Escape",
    "Figure",
    "ParseError",
    "parse",
    "parse_number",
    "render",
]

STATS = (
    "value",
    "peer_median",
    "gap_to_median",
    "gap_to_median_iqr",
    "percentile",
    "peers_contributing",
)
PEERS = ("cluster", "knn", "none")
CLAIM_KINDS = ("material", "small", "not_significant", "underpowered", "position")
ESCAPE_KINDS = ("year", "date", "rssd", "count")


@dataclass(frozen=True)
class DisplayUnit:
    name: str
    words: str  # regex for the unit text written next to the numeral (case-insensitive)
    description: str


# The unit text that may accompany the numeral inside a figure's display.
DISPLAY_UNITS: dict[str, DisplayUnit] = {
    u.name: u
    for u in (
        DisplayUnit("bp", r"bps?|basis points?", "basis points (1 bp = 0.01 percentage point)"),
        DisplayUnit("pp", r"pp|percentage points?", "percentage points"),
        DisplayUnit("pct", r"%|percent", "percent (a level, not a difference)"),
        DisplayUnit("usd_k", r"thousand|k", "US dollars, thousands"),
        DisplayUnit("usd_mn", r"million|mn|m", "US dollars, millions"),
        DisplayUnit("usd_bn", r"billion|bn|b", "US dollars, billions"),
        DisplayUnit("iqr", r"iqrs?|x (?:the )?peer iqr", "multiples of the peers' IQR"),
        DisplayUnit("pctile", r"(?:st|nd|rd|th)?\s*percentile", "percentile (0-100)"),
        DisplayUnit("count", r"(?:peers?|banks?|institutions?)?", "a count"),
    )
}

_KEYS = {
    "fig": ("metric", "rssd", "period", "stat", "peers", "unit"),
    "claim": ("kind", "metric", "rssd", "period", "peers"),
    "lit": (),
}
_OPTIONAL = {"fig": (), "claim": ("dir", "quartile"), "lit": ("value", "of")}
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
# One numeral: optional sign (ASCII hyphen-minus, Unicode minus or plus), digits with optional
# thousands separators and decimals. Not part of a longer word or number.
# A dollar sign may sit between the sign and the digits ("+$3,000 million"). An ordinal
# suffix may follow ("70th percentile"); it stays in the unit text, where only the pctile
# unit accepts it.
_NUMBER = re.compile(
    r"(?<![\w.])([-+−]?)(\$?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?=(?:st|nd|rd|th)?(?!\w))"
)


@dataclass(frozen=True)
class ParseError:
    line: int
    col: int
    message: str
    raw: str


@dataclass(frozen=True)
class _Span:
    start: int  # offset of "[" in the text
    end: int  # offset just past "}"
    display: str
    display_start: int  # offset of the display's first character
    raw: str
    line: int
    col: int


@dataclass(frozen=True)
class Figure:
    span: _Span
    metric: str
    rssd: int
    period: str
    stat: str
    peers: str
    unit: str
    number: float  # the numeral in the display, signed


@dataclass(frozen=True)
class Claim:
    span: _Span
    kind: str
    metric: str
    rssd: int
    period: str
    peers: str
    dir: str | None
    quartile: int | None
    figures: tuple[Figure, ...]  # figure markers nested inside the claim


@dataclass(frozen=True)
class Escape:
    span: _Span
    kind: str
    value: str | None  # date escapes: the ISO date
    of: tuple[int, ...]  # count escapes: the entities counted


@dataclass
class Document:
    """A parsed narrative. ``bare`` is the text a reader sees with every figure and escape
    blanked out (same length and line structure as the source), so whatever numerals or
    claim words remain are, by construction, uncited. ``unbound`` is ``bare`` with every
    claim's display blanked too: the text that is bound to no gate outcome."""

    text: str
    figures: list[Figure] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)
    escapes: list[Escape] = field(default_factory=list)
    errors: list[ParseError] = field(default_factory=list)
    bare: str = ""
    unbound: str = ""


def _position(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    col = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, col


def parse_number(display: str) -> tuple[float, str] | str:
    """The single numeral in a figure's display, and the display with it removed. Returns
    an error message instead if there is not exactly one."""
    found = list(_NUMBER.finditer(display))
    if len(found) != 1:
        return f"display must hold exactly one numeral, found {len(found)}: {display!r}"
    m = found[0]
    sign = -1.0 if m.group(1) in ("-", "−") else 1.0
    value = sign * float(m.group(3).replace(",", "") + (m.group(4) or ""))
    rest = (display[: m.start()] + " " + display[m.end() :]).strip()
    return value, rest


def _attrs(body: str) -> tuple[str, dict[str, str]] | str:
    parts = body.split()
    if not parts:
        return "empty marker"
    kind, out = parts[0], {}
    if kind not in _KEYS:
        return f"unknown marker kind {kind!r} (fig, claim or lit)"
    for i, p in enumerate(parts[1:]):
        if "=" not in p:
            if kind == "lit" and i == 0:  # [2025]{lit year}: the escape kind, unkeyed
                out["kind"] = p
                continue
            return f"expected key=value, got {p!r}"
        k, v = p.split("=", 1)
        if not _KEY_RE.match(k) or not v:
            return f"malformed attribute {p!r}"
        if k in out:
            return f"duplicate key {k!r}"
        out[k] = v
    return kind, out


def _find_close(text: str, start: int) -> int:
    """Offset of the "]" matching the "[" at ``start``, or -1."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "[":
            depth += 1
        elif text[i] == "]":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _validate_fig(a: dict[str, str]) -> str | None:
    if a["stat"] not in STATS:
        return f"unknown stat {a['stat']!r}; one of {', '.join(STATS)}"
    if a["peers"] not in PEERS:
        return f"unknown peers {a['peers']!r}; one of {', '.join(PEERS)}"
    if (a["stat"] == "value") != (a["peers"] == "none"):
        return "peers=none goes with stat=value and only with it"
    if a["unit"] not in DISPLAY_UNITS:
        return f"unknown unit {a['unit']!r}; one of {', '.join(DISPLAY_UNITS)}"
    return None


def _validate_common(a: dict[str, str]) -> str | None:
    if not a["rssd"].isdigit():
        return f"rssd must be an integer: {a['rssd']!r}"
    if not _ISO.match(a["period"]):
        return f"period must be YYYY-MM-DD: {a['period']!r}"
    return None


def _validate_claim(a: dict[str, str]) -> str | None:
    if a["kind"] not in CLAIM_KINDS:
        return f"unknown claim kind {a['kind']!r}; one of {', '.join(CLAIM_KINDS)}"
    if a["peers"] not in ("cluster", "knn"):
        return "a claim's peers must be cluster or knn"
    directional = a["kind"] in ("material", "small")
    if directional and a.get("dir") not in ("above", "below"):
        return f"a {a['kind']} claim needs dir=above or dir=below"
    if not directional and "dir" in a:
        return f"a {a['kind']} claim takes no dir"
    if a["kind"] == "position":
        if a.get("quartile") not in ("1", "2", "3", "4"):
            return "a position claim needs quartile=1..4"
    elif "quartile" in a:
        return f"a {a['kind']} claim takes no quartile"
    return None


def _validate_lit(a: dict[str, str]) -> str | None:
    k = a.get("kind")
    if k not in ESCAPE_KINDS:
        return f"unknown escape {k!r}; one of {', '.join(ESCAPE_KINDS)}"
    if k == "date" and not _ISO.match(a.get("value", "")):
        return "a date escape needs value=YYYY-MM-DD"
    if k != "date" and "value" in a:
        return f"a {k} escape takes no value"
    if k == "count":
        ids = a.get("of", "").split(",")
        if not a.get("of") or not all(i.isdigit() for i in ids):
            return "a count escape needs of=<rssd>,<rssd>,..."
    elif "of" in a:
        return f"a {k} escape takes no of"
    return None


def parse(text: str) -> Document:
    """Parse every marker. Errors are collected, not raised, so one run reports them all."""
    doc = Document(text=text)
    bare = list(text)
    unbound = list(text)

    def blank(chars: list[str], start: int, end: int) -> None:
        for i in range(start, end):
            if chars[i] != "\n":
                chars[i] = " "

    def error(offset: int, message: str, raw: str) -> None:
        line, col = _position(text, offset)
        doc.errors.append(ParseError(line, col, message, raw))

    def read(start: int, nested: bool) -> tuple[int, Figure | Claim | Escape | None]:
        """Parse the marker whose "[" is at ``start``. Returns (offset after it, marker)."""
        close = _find_close(text, start)
        if close < 0 or close + 1 >= len(text) or text[close + 1] != "{":
            return start + 1, None  # an ordinary bracket, not a marker
        brace = text.find("}", close + 2)
        if brace < 0:
            error(start, "marker has no closing '}'", text[start : start + 80])
            return len(text), None
        end = brace + 1
        raw = text[start:end]
        line, col = _position(text, start)
        span = _Span(start, end, text[start + 1 : close], start + 1, raw, line, col)
        parsed = _attrs(text[close + 2 : brace])
        if isinstance(parsed, str):
            error(start, parsed, raw)
            blank(bare, start, end)
            blank(unbound, start, end)
            return end, None
        kind, a = parsed
        allowed = set(_KEYS[kind]) | set(_OPTIONAL[kind]) | ({"kind"} if kind == "lit" else set())
        missing = [k for k in _KEYS[kind] if k not in a]
        unknown = sorted(set(a) - allowed)
        problem = (
            f"incomplete {kind} marker: missing {', '.join(missing)}"
            if missing
            else f"unknown key(s) {', '.join(unknown)} in a {kind} marker"
            if unknown
            else None
        )
        if problem is None:
            if kind == "fig":
                problem = _validate_fig(a) or _validate_common(a)
            elif kind == "claim":
                problem = _validate_claim(a) or _validate_common(a)
            else:
                problem = _validate_lit(a)
        if problem is None and kind in ("fig", "lit") and "[" in span.display:
            problem = f"a {kind} marker cannot contain another marker"
        if problem is None and kind == "claim" and nested:
            problem = "a claim cannot be nested inside another marker"
        if problem is not None:
            error(start, problem, raw)
            blank(bare, start, end)
            blank(unbound, start, end)
            return end, None
        if kind == "fig":
            num = parse_number(span.display)
            if isinstance(num, str):
                error(start, num, raw)
                blank(bare, start, end)
                blank(unbound, start, end)
                return end, None
            fig = Figure(
                span, a["metric"], int(a["rssd"]), a["period"], a["stat"], a["peers"],
                a["unit"], num[0],
            )  # fmt: skip
            blank(bare, start, end)
            blank(unbound, start, end)
            return end, fig
        if kind == "lit":
            esc = Escape(
                span,
                a["kind"],
                a.get("value"),
                tuple(int(i) for i in a["of"].split(",")) if "of" in a else (),
            )
            blank(bare, start, end)
            blank(unbound, start, end)
            return end, esc
        # A claim: parse what it wraps, then blank only its brackets and braces in ``bare``
        # (its words stay, as prose a reader sees) and all of it in ``unbound``.
        inner: list[Figure] = []
        i = start + 1
        while i < close:
            j = text.find("[", i, close)
            if j < 0:
                break
            i, m = read(j, nested=True)
            if isinstance(m, Figure):
                inner.append(m)
                doc.figures.append(m)
            elif isinstance(m, Escape):
                doc.escapes.append(m)
        blank(bare, start, start + 1)
        blank(bare, close, end)
        blank(unbound, start, end)
        claim = Claim(
            span,
            a["kind"],
            a["metric"],
            int(a["rssd"]),
            a["period"],
            a["peers"],
            a.get("dir"),
            int(a["quartile"]) if "quartile" in a else None,
            tuple(inner),
        )
        return end, claim

    i = 0
    while i < len(text):
        j = text.find("[", i)
        if j < 0:
            break
        i, m = read(j, nested=False)
        if isinstance(m, Figure):
            doc.figures.append(m)
        elif isinstance(m, Claim):
            doc.claims.append(m)
        elif isinstance(m, Escape):
            doc.escapes.append(m)
    # A brace block that opens like a marker but is not attached to a "[...]" display.
    b = "".join(bare)
    for orphan in re.finditer(r"\{\s*(fig|claim|lit)\b[^}]*\}?", b):
        error(orphan.start(), "marker braces with no [display] before them", orphan.group(0)[:80])
        blank(bare, orphan.start(), orphan.end())
        blank(unbound, orphan.start(), orphan.end())
    doc.bare = "".join(bare)
    doc.unbound = "".join(unbound)
    return doc


_STAT_TEXT = {
    "value": "value",
    "peer_median": "peer median",
    "gap_to_median": "gap to the peer median",
    "gap_to_median_iqr": "gap to the peer median / peer IQR",
    "percentile": "percentile among peers",
    "peers_contributing": "peers contributing",
}


def render(text: str) -> str:
    """Readable text: each figure and claim becomes its display with a footnote number,
    escapes become their display, and the footnotes follow. The source is unchanged."""
    doc = parse(text)
    if doc.errors:
        raise ValueError(f"cannot render: {len(doc.errors)} marker error(s)")
    notes: list[str] = []
    out: list[str] = []

    def fig_note(f: Figure) -> str:
        peers = "" if f.peers == "none" else f", {f.peers} peers"
        return f"{f.metric}, RSSD {f.rssd}, {f.period}: {_STAT_TEXT[f.stat]}{peers} [{f.unit}]"

    def emit(start: int, end: int) -> None:
        i = start
        found: list[Figure | Claim | Escape] = [*doc.figures, *doc.claims, *doc.escapes]
        markers = sorted(
            (m for m in found if start <= m.span.start < end), key=lambda m: m.span.start
        )
        for m in markers:
            if m.span.start < i:
                continue  # nested inside a claim already emitted
            out.append(text[i : m.span.start])
            if isinstance(m, Figure):
                notes.append(fig_note(m))
                out.append(f"{m.span.display}[{len(notes)}]")
            elif isinstance(m, Escape):
                out.append(m.span.display)
            else:
                d0 = m.span.display_start
                emit(d0, d0 + len(m.span.display))
                extra = f" {m.dir}" if m.dir else f" quartile {m.quartile}" if m.quartile else ""
                basis = (
                    "position among peers"
                    if m.kind == "position"
                    else "gate, BH-adjusted at the default floor"
                )
                notes.append(
                    f"{m.kind}{extra}; {m.metric}, RSSD {m.rssd}, {m.period}, "
                    f"{m.peers} peers ({basis})"
                )
                out.append(f"[{len(notes)}]")
            i = m.span.end
        out.append(text[i:end])

    emit(0, len(text))
    body = "".join(out).rstrip()
    if not notes:
        return body + "\n"
    return body + "\n\n" + "\n".join(f"[{i}] {n}" for i, n in enumerate(notes, 1)) + "\n"
