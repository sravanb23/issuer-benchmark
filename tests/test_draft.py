"""M8: the generator, tested without a model. Stubs and a stubbed API response only; the
test-wide network ban (conftest.py) makes any real call fail."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from issuer_benchmark.narrative.draft import (
    DRAFT_MODEL,
    SYSTEM_PROMPT,
    AnthropicModel,
    FactSheet,
    GenerationError,
    fact_sheet,
    format_figure,
    generate,
    generate_and_validate,
)
from issuer_benchmark.narrative.validate import PipelineContext, validate
from tests.narrative_helpers import DRAFTS, PERIOD, TARGET, context, draft

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def ctx() -> PipelineContext:
    return context()


@pytest.fixture(scope="module")
def sheet(ctx: PipelineContext) -> FactSheet:
    return fact_sheet(ctx, TARGET, PERIOD)


class Stub:
    """A DraftModel that returns fixed text and records every call."""

    def __init__(self, text: str, name: str = "stub") -> None:
        self.text, self.name = text, name
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str) -> str:
        self.calls.append((system, prompt))
        return self.text


# --- what the generator is given -------------------------------------------------------
def _section(sheet: FactSheet, metric: str) -> str:
    return sheet.body.split(f"## {metric}:", 1)[1].split("\n## ", 1)[0]


def test_the_fact_sheet_carries_gate_states_and_what_may_not_be_claimed(
    sheet: FactSheet,
) -> None:
    roa = _section(sheet, "return_on_assets")
    assert "MATERIAL, above peers" in roa and "claim kind=material" in roa and "dir=above" in roa
    nim = _section(sheet, "net_interest_margin")
    assert "SIGNIFICANT BUT SMALL" in nim and "never call it material" in nim
    eff = _section(sheet, "efficiency_ratio")
    assert "NOT SIGNIFICANT" in eff and "do not say it is in line with" in eff
    nco = _section(sheet, "card_net_chargeoff_rate")
    assert "UNDERPOWERED" in nco and "Do not give a direction, a gap" in nco
    assert "gap to peer median" not in nco  # no gap is computed, so none is offered
    ta = _section(sheet, "total_assets")
    assert "DESCRIPTOR" in ta and "claim kind=position" in ta and "gap" not in ta.split("gate")[0]
    assert "kind=material" not in ta and "gap to peer median" not in ta
    assert "Make no claim about interchange income at all" in sheet.body
    for rule in ("Only a MATERIAL gate result may be called material", "DESCRIPTOR",
                 "no claim about interchange income"):  # fmt: skip
        assert rule in SYSTEM_PROMPT


def test_only_material_metrics_are_offered_a_material_claim(sheet: FactSheet) -> None:
    offered = re.findall(r"claim kind=material metric=(\w+)", sheet.body)
    assert offered == ["return_on_assets"]


def test_the_fact_sheet_holds_computed_results_not_raw_panel_data(sheet: FactSheet) -> None:
    for raw in ("cr_", "ubpr_", "RIAD", "RCON", "RCFD", "UBPR", "null_detail"):
        assert raw not in sheet.body


def test_every_figure_offered_to_the_generator_validates(
    sheet: FactSheet, ctx: PipelineContext
) -> None:
    """Copying every figure marker verbatim must pass: the sheet's own formatting sits
    inside the validator's tolerances."""
    markers = re.findall(r"\[[^\[\]]+\]\{fig [^}]+\}", sheet.body)
    assert len(markers) >= 20
    report = validate("; ".join(markers), ctx)
    assert report.ok, report.render()


def test_the_knn_fact_sheet_reports_the_knn_gate(ctx: PipelineContext) -> None:
    knn = fact_sheet(ctx, TARGET, PERIOD, "knn")
    assert "NOT SIGNIFICANT" in _section(knn, "net_interest_margin")  # small on the cluster


@pytest.mark.parametrize(
    ("x", "unit", "signed", "out"),
    [
        (50.0, "bp", True, "+50 bp"),
        (-0.42, "pp", True, "-0.42 pp"),
        (1.5, "pct", False, "1.50%"),
        (4800.4, "usd_mn", False, "$4,800 million"),
        (4.8, "usd_mn", True, "+$5 million"),  # found on real data: never "$+5 million"
        (-1234.5, "usd_k", True, "-$1,234 thousand"),
        (100.0, "pctile", False, "100th percentile"),
        (53.3, "pctile", False, "53rd percentile"),
        (12.0, "pctile", False, "12th percentile"),
        (30, "count", False, "30"),
    ],
)
def test_figures_are_formatted_at_the_precision_the_tolerance_assumes(
    x: float, unit: str, signed: bool, out: str
) -> None:
    assert format_figure(x, unit, signed=signed) == out


# --- one call, no retry --------------------------------------------------------------------
def test_generation_makes_exactly_one_call_with_the_fact_sheet(sheet: FactSheet) -> None:
    stub = Stub(draft("clean.md"))
    d = generate(stub, sheet)
    assert len(stub.calls) == 1
    system, prompt = stub.calls[0]
    assert system == SYSTEM_PROMPT and prompt == sheet.prompt()
    assert d.text == draft("clean.md") and d.model == "stub" and len(d.prompt_sha256) == 64


def test_a_failing_draft_is_reported_not_regenerated(
    sheet: FactSheet, ctx: PipelineContext
) -> None:
    stub = Stub(draft("three_faults.md"))
    d, report = generate_and_validate(stub, sheet, ctx)
    assert len(stub.calls) == 1  # no second attempt
    assert not report.ok and len(report.failures) == 4
    assert d.text == draft("three_faults.md")  # returned exactly as written


def test_a_clean_draft_passes_through(sheet: FactSheet, ctx: PipelineContext) -> None:
    _, report = generate_and_validate(Stub(draft("clean.md")), sheet, ctx)
    assert report.ok


def test_an_empty_draft_is_an_error(sheet: FactSheet) -> None:
    with pytest.raises(GenerationError, match="empty"):
        generate(Stub("   "), sheet)


def test_the_validator_does_not_care_which_model_wrote_the_draft(
    sheet: FactSheet, ctx: PipelineContext
) -> None:
    text = draft("three_faults.md")
    a = generate_and_validate(Stub(text, "model-a"), sheet, ctx)[1]
    b = generate_and_validate(Stub(text, "model-b"), sheet, ctx)[1]
    assert a.render() == b.render()


# --- the Anthropic implementation, against a stubbed response -----------------------------
def _ns(obj: Any) -> Any:
    if isinstance(obj, dict):
        return SimpleNamespace(**{k: _ns(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return [_ns(v) for v in obj]
    return obj


class FakeClient:
    """Stands in for anthropic.Anthropic(): records the request, returns a stub. It has
    only the plain Messages endpoint; nothing here offers a beta or fallback path."""

    def __init__(self, response: dict[str, Any]) -> None:
        self.requests: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self._create)
        self._response = response

    def _create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        return _ns(self._response)


def _stubbed() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((DRAFTS / "stubbed_response.json").read_text("utf-8"))
    return data


REFUSAL = {
    "stop_reason": "refusal",
    "content": [],
    "stop_details": {
        "type": "refusal",
        "category": "general_harms",
        "explanation": "stubbed refusal reason",
    },
}


def test_the_anthropic_model_sends_one_request_to_one_model(sheet: FactSheet) -> None:
    client = FakeClient(_stubbed())
    d = generate(AnthropicModel(client=client), sheet)
    (req,) = client.requests
    assert req["model"] == DRAFT_MODEL == "claude-opus-5-5"
    assert req["system"] == SYSTEM_PROMPT
    assert req["messages"] == [{"role": "user", "content": sheet.prompt()}]
    assert req["max_tokens"] == 16_000 and req["output_config"] == {"effort": "high"}
    assert set(req) == {"model", "max_tokens", "system", "messages", "output_config"}
    assert "fallbacks" not in req and "betas" not in req  # no second model, no beta path
    assert d.text == draft("clean.md") and d.model == DRAFT_MODEL


def test_a_refusal_surfaces_as_a_failure_not_a_draft(
    sheet: FactSheet, ctx: PipelineContext
) -> None:
    """If the configured model declines, the run fails, naming the model and the reason.
    No draft and no validation report come back, and nothing is tried again."""
    client = FakeClient({**_stubbed(), **REFUSAL})
    result = None
    with pytest.raises(GenerationError) as exc:
        result = generate_and_validate(AnthropicModel(client=client), sheet, ctx)
    assert result is None
    message = str(exc.value)
    assert DRAFT_MODEL in message
    assert "general_harms" in message and "stubbed refusal reason" in message
    assert len(client.requests) == 1


def test_a_response_from_any_other_model_is_a_failure(sheet: FactSheet) -> None:
    client = FakeClient({**_stubbed(), "model": "claude-opus-4-8"})
    with pytest.raises(
        GenerationError,
        match="requested claude-opus-5-5 but the response came from claude-opus-4-8",
    ):
        generate(AnthropicModel(client=client), sheet)


def test_truncation_raises_and_is_not_retried(sheet: FactSheet) -> None:
    client = FakeClient({**_stubbed(), "stop_reason": "max_tokens"})
    with pytest.raises(GenerationError, match="claude-opus-5-5: the draft was cut off"):
        generate(AnthropicModel(client=client), sheet)
    assert len(client.requests) == 1


def test_no_fallback_model_is_configured_anywhere() -> None:
    import issuer_benchmark.narrative.draft as draft_module

    src = Path(draft_module.__file__).read_text(encoding="utf-8")
    assert "fallbacks=" not in src and "server-side-fallback" not in src
    assert ".beta." not in src


def test_constructing_the_model_touches_nothing() -> None:
    m = AnthropicModel()  # no client built, no import, no network until complete()
    assert m.name == DRAFT_MODEL and m._client is None


# --- 9: no committed fixture contains an API key ------------------------------------------
KEY_PATTERNS = [
    re.compile(rb"sk-ant-[A-Za-z0-9_\-]{20,}"),  # Anthropic keys
    re.compile(rb"sk-[A-Za-z0-9]{32,}"),  # other providers' secret-key shape
    re.compile(
        rb"(?i)(?:api[_-]?key|x-api-key|authorization|bearer)[\"']?\s*[:=]\s*[\"']?"
        rb"(?:Bearer\s+)?[A-Za-z0-9_\-]{16,}"
    ),
]


def _hits(blob: bytes) -> list[bytes]:
    return [m.group(0) for p in KEY_PATTERNS for m in p.finditer(blob)]


def test_9_the_key_detector_catches_planted_keys() -> None:
    planted = ("sk-" + "ant-" + "api03-" + "x" * 40).encode()  # built at runtime, never committed
    assert _hits(b"key: " + planted)
    assert _hits(b'"x-api-key": "' + b"A" * 24 + b'"')
    assert _hits(b"Authorization: Bearer " + b"z" * 30)
    assert not _hits(b"sk-ant- is the prefix; see ANTHROPIC_API_KEY in the environment")


def test_9_no_committed_fixture_contains_an_api_key() -> None:
    files = [p for p in FIXTURES.rglob("*") if p.is_file()]
    assert any(p.parent.name == "drafts" for p in files)
    offenders = {str(p.relative_to(FIXTURES)): _hits(p.read_bytes()) for p in files}
    assert {k: v for k, v in offenders.items() if v} == {}
