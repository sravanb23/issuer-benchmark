"""M8: the citation format. An incomplete marker is a parse error, never a silent pass."""

from __future__ import annotations

import pytest

from issuer_benchmark.narrative.markers import (
    Claim,
    Escape,
    Figure,
    parse,
    parse_number,
    render,
)

FIG = (
    "[+50 bp]{fig metric=return_on_assets rssd=1001 period=2025-12-31 "
    "stat=gap_to_median peers=cluster unit=bp}"
)
FIG_KEYS = ("metric", "rssd", "period", "stat", "peers", "unit")


def _drop(marker: str, key: str) -> str:
    head, body = marker.split("]{", 1)
    parts = [p for p in body.rstrip("}").split() if not p.startswith(key + "=")]
    return head + "]{" + " ".join(parts) + "}"


def test_a_complete_figure_parses_to_every_field() -> None:
    doc = parse(f"ROA gap {FIG}.")
    assert not doc.errors
    (f,) = doc.figures
    assert isinstance(f, Figure)
    assert (f.metric, f.rssd, f.period, f.stat, f.peers, f.unit, f.number) == (
        "return_on_assets", 1001, "2025-12-31", "gap_to_median", "cluster", "bp", 50.0,
    )  # fmt: skip
    assert (f.span.line, f.span.col) == (1, 9)


@pytest.mark.parametrize("key", FIG_KEYS)
def test_a_figure_missing_any_key_is_a_parse_error_naming_it(key: str) -> None:
    doc = parse(_drop(FIG, key))
    assert not doc.figures
    (e,) = doc.errors
    assert f"missing {key}" in e.message


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("stat=gap_to_median", "stat=gap_to_mean"), "unknown stat"),
        (("peers=cluster", "peers=ubpr"), "unknown peers"),
        (("unit=bp", "unit=basis"), "unknown unit"),
        (("peers=cluster", "peers=none"), "peers=none goes with stat=value"),
        (("rssd=1001", "rssd=JPM"), "rssd must be an integer"),
        (("period=2025-12-31", "period=2025Q4"), "period must be YYYY-MM-DD"),
        (("unit=bp", "unit=bp floor=0.25"), "unknown key"),
        (("unit=bp", "unit=bp unit=pp"), "duplicate key"),
    ],
)
def test_malformed_figures_are_parse_errors(change: tuple[str, str], message: str) -> None:
    doc = parse(FIG.replace(*change))
    assert not doc.figures and len(doc.errors) == 1
    assert message in doc.errors[0].message


def test_an_own_value_must_say_peers_none() -> None:
    marker = "[1.50%]{fig metric=return_on_assets rssd=1001 period=2025-12-31 stat=value "
    assert not parse(marker + "peers=none unit=pct}").errors
    assert parse(marker + "peers=cluster unit=pct}").errors


@pytest.mark.parametrize("display", ["50 to 60 bp", "about fifty bp", "bp"])
def test_a_figure_display_holds_exactly_one_numeral(display: str) -> None:
    doc = parse(FIG.replace("+50 bp", display))
    assert not doc.figures and "exactly one numeral" in doc.errors[0].message


@pytest.mark.parametrize(
    ("display", "value"),
    [("+50 bp", 50.0), ("−50 bp", -50.0), ("-0.42 pp", -0.42), ("$4,800 million", 4800.0),
     ("+$3,000 million", 3000.0), ("1.50%", 1.5), ("70th percentile", 70.0),
     ("1st percentile", 1.0)],
)  # fmt: skip
def test_numerals_in_a_display_read_with_sign_separators_and_dollars(
    display: str, value: float
) -> None:
    parsed = parse_number(display)
    assert not isinstance(parsed, str) and parsed[0] == value


CLAIM = (
    "[materially above peers]{claim kind=material metric=return_on_assets rssd=1001 "
    "period=2025-12-31 peers=cluster dir=above}"
)


def test_a_claim_parses_and_may_wrap_figures() -> None:
    text = CLAIM.replace("[materially above", f"[at {FIG}, materially above")
    doc = parse(text)
    assert not doc.errors
    (c,) = doc.claims
    assert isinstance(c, Claim) and c.kind == "material" and c.dir == "above"
    assert len(c.figures) == 1 and doc.figures == list(c.figures)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("kind=material", "kind=notable"), "unknown claim kind"),
        ((" dir=above", ""), "needs dir"),
        (("kind=material", "kind=not_significant"), "takes no dir"),
        (("kind=material", "kind=position"), "takes no dir"),
        (("peers=cluster", "peers=none"), "must be cluster or knn"),
        ((" peers=cluster", ""), "missing peers"),
        (("dir=above", "dir=above floor=0.25"), "unknown key"),
    ],
)
def test_malformed_claims_are_parse_errors(change: tuple[str, str], message: str) -> None:
    doc = parse(CLAIM.replace(*change))
    assert not doc.claims and message in doc.errors[0].message


def test_a_position_claim_needs_a_quartile() -> None:
    base = CLAIM.replace("kind=material", "kind=position").replace(" dir=above", "")
    assert "needs quartile" in parse(base).errors[0].message
    assert not parse(base.replace("peers=cluster", "peers=cluster quartile=4")).errors


@pytest.mark.parametrize(
    ("marker", "kind"),
    [
        ("[2025]{lit year}", "year"),
        ("[December 31, 2025]{lit date value=2025-12-31}", "date"),
        ("[852218]{lit rssd}", "rssd"),
        ("[3]{lit count of=1,2,3}", "count"),
    ],
)
def test_the_four_escape_kinds_parse(marker: str, kind: str) -> None:
    (e,) = parse(marker).escapes
    assert isinstance(e, Escape) and e.kind == kind


@pytest.mark.parametrize(
    ("marker", "message"),
    [
        ("[Q4]{lit quarter}", "unknown escape"),
        ("[12]{lit}", "unknown escape"),
        ("[Dec 31]{lit date}", "needs value"),
        ("[3]{lit count}", "needs of="),
        ("[2025]{lit year value=2025-12-31}", "takes no value"),
    ],
)
def test_malformed_escapes_are_parse_errors(marker: str, message: str) -> None:
    doc = parse(marker)
    assert not doc.escapes and message in doc.errors[0].message


def test_structural_errors() -> None:
    assert "no closing" in parse("[50 bp]{fig metric=x").errors[0].message
    orphan = parse("ROA {fig metric=return_on_assets rssd=1 period=2025-12-31} here")
    assert "no [display]" in orphan.errors[0].message
    nested_claim = parse(CLAIM.replace("[materially above", f"[x {CLAIM} y"))
    assert any("cannot be nested" in e.message for e in nested_claim.errors)
    assert (
        "cannot contain another marker"
        in parse(FIG.replace("[+50 bp]", "[+50 bp [2025]{lit year}]")).errors[0].message
    )


def test_every_error_in_a_document_is_collected() -> None:
    text = f"{_drop(FIG, 'unit')} and {_drop(FIG, 'rssd')} and {CLAIM.replace(' dir=above', '')}"
    assert len(parse(text).errors) == 3


def test_ordinary_brackets_are_text_not_markers() -> None:
    doc = parse("See the methodology [section 12] for detail.")
    assert not doc.errors and not doc.figures
    assert "12" in doc.bare  # still visible to the uncited-numeral check


def test_bare_blanks_figures_and_escapes_but_keeps_claim_words() -> None:
    text = f"In [2025]{{lit year}} {CLAIM.replace('[materially', f'[{FIG} materially')}."
    doc = parse(text)
    assert len(doc.bare) == len(text)
    assert "2025" not in doc.bare and "50" not in doc.bare
    assert "materially above peers" in doc.bare
    assert "materially" not in doc.unbound


def test_render_shows_displays_with_footnotes() -> None:
    out = render(f"Return on assets is {CLAIM.replace('[materially', f'[{FIG} materially')}.")
    assert "+50 bp[1] materially above peers[2]" in out
    assert "[1] return_on_assets, RSSD 1001, 2025-12-31: gap to the peer median" in out
    assert "[2] material above" in out
    with pytest.raises(ValueError, match="cannot render"):
        render(_drop(FIG, "unit"))
