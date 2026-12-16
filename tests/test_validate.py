"""M8: the validator. Acceptance tests 1-8 against committed draft fixtures and a
deterministic synthetic pipeline (tests/narrative_helpers.py). No network, no model."""

from __future__ import annotations

import inspect

import pytest

from issuer_benchmark.narrative import validate as validate_module
from issuer_benchmark.narrative.markers import DISPLAY_UNITS
from issuer_benchmark.narrative.validate import (
    NUMBER_WORDS,
    TOLERANCES,
    FailureKind,
    PipelineContext,
    Report,
    main,
    validate,
)
from tests.narrative_helpers import DRAFTS, context, draft

K = FailureKind
M = "rssd=1001 period=2025-12-31"


@pytest.fixture(scope="module")
def ctx() -> PipelineContext:
    return context()


def kinds(report: Report) -> list[FailureKind]:
    return [f.kind for f in report.failures]


def fig(display: str, metric: str, stat: str, unit: str, peers: str = "cluster") -> str:
    return f"[{display}]{{fig metric={metric} {M} stat={stat} peers={peers} unit={unit}}}"


def claim(words: str, kind: str, metric: str, extra: str = "", peers: str = "cluster") -> str:
    return f"[{words}]{{claim kind={kind} metric={metric} {M} peers={peers}{extra}}}"


# 6 ------------------------------------------------------------------------------------
def test_6_a_clean_draft_passes_and_the_harness_exits_zero(
    ctx: PipelineContext, capsys: pytest.CaptureFixture[str]
) -> None:
    report = validate(draft("clean.md"), ctx)
    assert report.ok, report.render()
    assert len(report.figures) == 11 and len(report.claims) == 6 and len(report.escapes) == 4
    assert main([str(DRAFTS / "clean.md")], context_factory=lambda _: ctx) == 0
    out = capsys.readouterr().out
    assert "RESULT: PASS (0 failures)" in out


# 1 ------------------------------------------------------------------------------------
def test_1_a_corrupted_figure_fails_naming_figure_cited_and_recomputed(
    ctx: PipelineContext, capsys: pytest.CaptureFixture[str]
) -> None:
    report = validate(draft("corrupted_figure.md"), ctx)
    (f,) = report.failures
    assert f.kind is K.FIGURE_MISMATCH and f.text == "+58 bp"
    assert "return_on_assets RSSD 1001 2025-12-31 gap_to_median/cluster" in f.message
    assert "cited 58 bp" in f.message and "recomputed 50 bp" in f.message
    assert main([str(DRAFTS / "corrupted_figure.md")], context_factory=lambda _: ctx) == 1
    assert "FIGURE_MISMATCH" in capsys.readouterr().out


# 2 ------------------------------------------------------------------------------------
def test_2_an_uncited_numeral_fails_naming_it(ctx: PipelineContext) -> None:
    report = validate(draft("uncited_numeral.md"), ctx)
    assert set(kinds(report)) == {K.UNCITED_NUMERAL}
    assert [f.text for f in report.failures] == ["12", "percent"]
    assert (report.failures[0].line, report.failures[0].col) == (7, 20)


@pytest.mark.parametrize(
    "sentence",
    [
        "Card loans doubled.",
        "Expenses were twice the peers' level.",
        "It grew by one third.",
        "Losses fell by one-third.",
        "Losses rose 3.5 points.",
        "The bank has 1,200 branches.",
        "Fees were up in Q4.",
    ],
)
def test_2b_spelled_out_and_embedded_numbers_are_uncited_numerals(
    ctx: PipelineContext, sentence: str
) -> None:
    assert K.UNCITED_NUMERAL in kinds(validate(sentence, ctx))


def test_2c_a_numeral_inside_a_claims_own_words_is_still_uncited(ctx: PipelineContext) -> None:
    text = claim("materially above peers, by 50 bp", "material", "return_on_assets", " dir=above")
    report = validate(text, ctx)
    assert [(f.kind, f.text) for f in report.failures] == [
        (K.UNCITED_NUMERAL, "50"),
        (K.UNCITED_NUMERAL, "bp"),
    ]


def test_2d_the_number_word_list_is_not_quietly_narrowed() -> None:
    for w in ("zero", "one", "two", "ten", "twenty", "hundred", "million", "twice", "half"):
        assert w in NUMBER_WORDS


# 3 ------------------------------------------------------------------------------------
def test_3_a_non_existent_metric_key_fails(ctx: PipelineContext) -> None:
    (f,) = validate(draft("unknown_metric.md"), ctx).failures
    assert f.kind is K.UNKNOWN_REFERENCE and "return_on_equity" in f.message


@pytest.mark.parametrize(
    ("marker", "message"),
    [
        (fig("1.50%", "return_on_assets", "value", "pct", "none").replace("1001", "9999"),
         "no such entity"),
        (fig("1.50%", "return_on_assets", "value", "pct", "none").replace("2025-12-31",
         "2024-12-31"), "no such period"),
        (fig("20.00%", "median_purchase_apr", "value", "pct", "none"),
         "not computed at bank level"),
        (claim("in the top quartile", "position", "return_on_equity", " quartile=4"),
         "unknown metric key"),
    ],
)  # fmt: skip
def test_3b_unknown_entities_periods_and_uncomputed_metrics_fail(
    ctx: PipelineContext, marker: str, message: str
) -> None:
    (f,) = validate(marker, ctx).failures
    assert f.kind is K.UNKNOWN_REFERENCE and message in f.message


# 4 ------------------------------------------------------------------------------------
def test_4_asserting_materiality_where_the_gate_says_underpowered_fails(
    ctx: PipelineContext,
) -> None:
    (f,) = validate(draft("material_underpowered.md"), ctx).failures
    assert f.kind is K.GATE_CONTRADICTION
    assert f.text == "its charge-off rate is meaningfully above its peers"
    assert "claim says material" in f.message and "says UNDERPOWERED" in f.message


@pytest.mark.parametrize(
    ("text", "kind", "message"),
    [
        # gate says SIGNIFICANT_BUT_SMALL
        (claim("materially above peers", "material", "net_interest_margin", " dir=above"),
         K.GATE_CONTRADICTION, "says SIGNIFICANT_BUT_SMALL"),
        # gate says NOT_SIGNIFICANT
        (claim("statistically significant but small", "small", "efficiency_ratio", " dir=above"),
         K.GATE_CONTRADICTION, "says NOT_SIGNIFICANT"),
        # gate says SIGNIFICANT_AND_LARGE: understating is also a contradiction
        (claim("no difference was established", "not_significant", "return_on_assets"),
         K.GATE_CONTRADICTION, "says SIGNIFICANT_AND_LARGE"),
        # right kind, wrong direction
        (claim("materially below peers", "material", "return_on_assets", " dir=below"),
         K.GATE_CONTRADICTION, "gap to the peer median is +0.005"),
        # the cluster gate says small, the kNN gate says not significant
        (claim("significant but small", "small", "net_interest_margin", " dir=above", "knn"),
         K.GATE_CONTRADICTION, "says NOT_SIGNIFICANT"),
        # wrong quartile
        (claim("in the second quartile", "position", "return_on_assets", " quartile=2"),
         K.GATE_CONTRADICTION, "quartile 4"),
    ],
)  # fmt: skip
def test_4b_every_claim_kind_is_checked_against_the_gate(
    ctx: PipelineContext, text: str, kind: FailureKind, message: str
) -> None:
    (f,) = validate(text, ctx).failures
    assert f.kind is kind and message in f.message


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (claim("meaningfully above its peers", "small", "net_interest_margin", " dir=above"),
         "only a material gap may be called large"),
        (claim("in line with its peers", "not_significant", "efficiency_ratio"),
         "equivalence language"),
        (claim("slightly above its peers, but not significant", "not_significant",
               "efficiency_ratio"), "direction language"),
        (claim("significantly higher than peers", "not_significant", "efficiency_ratio"),
         "only a material gap"),
        (claim("below peers on thin data", "underpowered", "card_net_chargeoff_rate"),
         "direction language"),
        (claim("similar to its peers", "underpowered", "card_net_chargeoff_rate"),
         "equivalence language"),
        (claim("materially behind its peers", "material", "return_on_assets", " dir=above"),
         "wording points the other way"),
    ],
)  # fmt: skip
def test_4c_wording_may_not_overstate_or_contradict_its_kind(
    ctx: PipelineContext, text: str, message: str
) -> None:
    failures = validate(text, ctx).failures
    assert failures and all(f.kind is K.CLAIM_WORDING for f in failures)
    assert any(message in f.message for f in failures)


@pytest.mark.parametrize(
    "sentence",
    [
        "Return on assets is meaningfully strong.",
        "Its efficiency ratio is well below its peers.",
        "The bank outperforms on margin.",
        "Charge-offs are in line with the peer group.",
        "The gap on margin is notable.",
        "Margin lags the cluster median.",
        "It is a top-quartile performer.",
    ],
)
def test_4d_gate_language_outside_a_claim_marker_fails(ctx: PipelineContext, sentence: str) -> None:
    assert K.UNBOUND_CLAIM in kinds(validate(sentence, ctx))


def test_4e_a_gate_figure_the_pipeline_did_not_compute_fails(ctx: PipelineContext) -> None:
    gap = fig("+10 bp", "card_net_chargeoff_rate", "gap_to_median", "bp")
    (f,) = validate(gap, ctx).failures
    assert f.kind is K.NOT_COMPUTED and "underpowered" in f.message
    ich = fig("1.00%", "interchange_yield", "value", "pct", "none")
    (g,) = validate(ich, ctx).failures
    assert g.kind is K.NOT_COMPUTED and "NOT_APPLICABLE" in g.message


# 5 ------------------------------------------------------------------------------------
def test_5_a_gap_claim_about_a_descriptor_fails(ctx: PipelineContext) -> None:
    report = validate(draft("descriptor_gap.md"), ctx)
    assert kinds(report) == [K.DESCRIPTOR_CLAIM, K.DESCRIPTOR_CLAIM]
    claim_fail, figure_fail = report.failures
    assert "never gated, so no material claim exists" in claim_fail.message
    assert figure_fail.text == "+$3,000 million" and "has no gap" in figure_fail.message


@pytest.mark.parametrize(
    "text",
    [
        claim("not significantly different", "not_significant", "total_assets"),
        claim("too few peers", "underpowered", "total_assets"),
        claim("in the top quartile, outperforming peers", "position", "total_assets",
              " quartile=4"),
        fig("+1.20 IQR", "total_assets", "gap_to_median_iqr", "iqr"),
    ],
)  # fmt: skip
def test_5b_descriptors_get_position_only(ctx: PipelineContext, text: str) -> None:
    assert K.DESCRIPTOR_CLAIM in kinds(validate(text, ctx))


def test_5c_a_plain_position_claim_on_a_descriptor_passes(ctx: PipelineContext) -> None:
    text = claim("in the top quartile of its peers by size", "position", "total_assets",
                 " quartile=4")  # fmt: skip
    assert validate(text, ctx).ok


# 7 ------------------------------------------------------------------------------------
ROA_GAP_BP = 50.0  # return_on_assets gap to the cluster median: 0.005 = 50 bp exactly


def _roa_gap(display: str, unit: str) -> str:
    return fig(display, "return_on_assets", "gap_to_median", unit)


@pytest.mark.parametrize("off", [0.0, 0.5, -0.5, 0.25])
def test_7a_bp_figures_within_half_a_basis_point_pass(ctx: PipelineContext, off: float) -> None:
    assert validate(_roa_gap(f"{ROA_GAP_BP + off:+g} bp", "bp"), ctx).ok


@pytest.mark.parametrize("off", [0.51, 1.0, -1.0, 8.0])
def test_7b_bp_figures_beyond_half_a_basis_point_fail(ctx: PipelineContext, off: float) -> None:
    (f,) = validate(_roa_gap(f"{ROA_GAP_BP + off:+g} bp", "bp"), ctx).failures
    assert f.kind is K.FIGURE_MISMATCH and "tolerance 0.5 bp" in f.message


def test_7c_the_boundary_moves_with_the_tolerance_both_ways(ctx: PipelineContext) -> None:
    one_bp_off = _roa_gap("+51 bp", "bp")
    assert not validate(one_bp_off, ctx).ok  # 1 bp off fails at the 0.5 bp tolerance
    looser = {**TOLERANCES, "bp": 1.0}
    assert validate(one_bp_off, ctx, looser).ok  # and passes once the tolerance is 1 bp
    assert not validate(_roa_gap("+51.01 bp", "bp"), ctx, looser).ok  # just past it fails


def test_7d_basis_points_are_not_percentage_points(ctx: PipelineContext) -> None:
    # The same 1 bp discrepancy written in pp: 0.51 pp vs 0.50 pp fails at 0.005 pp.
    assert not validate(_roa_gap("+0.51 pp", "pp"), ctx).ok
    assert validate(_roa_gap("+0.505 pp", "pp"), ctx).ok  # exactly 0.5 bp off: passes
    assert not validate(_roa_gap("+0.506 pp", "pp"), ctx).ok
    # A pp number labelled bp, or a bp number labelled pp, is a unit failure.
    (f,) = validate(_roa_gap("+0.50 pp", "bp"), ctx).failures
    assert f.kind is K.UNIT
    (g,) = validate(_roa_gap("+50 bp", "pp"), ctx).failures
    assert g.kind is K.UNIT
    # A gap may not be written as a percent: percent is a level, not a difference.
    (h,) = validate(_roa_gap("+0.50%", "pct"), ctx).failures
    assert h.kind is K.UNIT and "allowed: bp, pp" in h.message


def test_7e_tolerances_are_recorded_for_every_unit_and_equal_in_rate_terms() -> None:
    assert set(TOLERANCES) == set(DISPLAY_UNITS)
    assert TOLERANCES["bp"] == pytest.approx(TOLERANCES["pp"] * 100)
    assert TOLERANCES["pct"] == TOLERANCES["pp"]
    assert TOLERANCES["count"] == 0


# 8 ------------------------------------------------------------------------------------
def test_8_every_failure_is_reported_in_one_run(
    ctx: PipelineContext, capsys: pytest.CaptureFixture[str]
) -> None:
    report = validate(draft("three_faults.md"), ctx)
    assert {K.FIGURE_MISMATCH, K.UNCITED_NUMERAL, K.GATE_CONTRADICTION} == set(kinds(report))
    assert [f.text for f in report.failures] == [
        "+58 bp",
        "12",
        "percent",
        "its charge-off rate is meaningfully above its peers",
    ]
    assert [f.line for f in report.failures] == sorted(f.line for f in report.failures)
    assert main([str(DRAFTS / "three_faults.md")], context_factory=lambda _: ctx) == 1
    out = capsys.readouterr().out
    for name in ("FIGURE_MISMATCH", "UNCITED_NUMERAL", "GATE_CONTRADICTION"):
        assert name in out
    assert "RESULT: FAIL (4 failures)" in out


# escapes --------------------------------------------------------------------------------
def test_every_escape_is_visible_in_the_output(ctx: PipelineContext) -> None:
    out = validate(draft("clean.md"), ctx).render()
    assert "ESCAPES (4), every one listed:" in out
    for line in ("rssd  '1001'", "date  'December 31, 2025' value=2025-12-31", "year  '2025'"):
        assert line in out
    assert "count '30' of=2001,2002" in out


@pytest.mark.parametrize(
    ("marker", "message"),
    [
        ("[1850]{lit year}", "1900-2100"),
        ("[50]{lit year}", "1900-2100"),
        ("[June 30, 2025]{lit date value=2025-12-31}", "does not read as 2025-12-31"),
        ("[4242]{lit rssd}", "not an RSSD ID in the pipeline"),
        ("[3]{lit count of=1001,2001}", "2 entities are listed"),
        ("[2]{lit count of=1001,1001}", "lists an entity twice"),
        ("[2]{lit count of=1001,9999}", "unknown entities counted: [9999]"),
    ],
)
def test_escapes_are_checked_not_trusted(ctx: PipelineContext, marker: str, message: str) -> None:
    failures = validate(marker, ctx).failures
    assert failures and all(f.kind is K.BAD_ESCAPE for f in failures)
    assert any(message in f.message for f in failures)


# independence from the writer --------------------------------------------------------------
def test_the_validator_takes_the_text_and_nothing_about_who_wrote_it() -> None:
    assert list(inspect.signature(validate).parameters) == ["text", "context", "tolerances"]
    src = inspect.getsource(validate_module)
    assert "narrative.draft" not in src and "anthropic" not in src.lower()
