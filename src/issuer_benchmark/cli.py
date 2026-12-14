"""Command-line entry point.

Subcommands:
  docs    regenerate docs/metrics.md from the metric dictionary (``--check`` to verify)
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from issuer_benchmark import __version__
from issuer_benchmark.metrics import METRICS, Family, by_family
from issuer_benchmark.schema import FIELDS, Verification

DEFAULT_METRICS_DOC = Path("docs") / "metrics.md"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_metrics_markdown() -> str:
    """Render docs/metrics.md from METRICS and FIELDS. Deterministic: no timestamps."""
    out: list[str] = [
        "<!-- GENERATED FILE: do not edit by hand. -->",
        "<!-- Regenerate with: issuer-benchmark docs -->",
        "",
        "# Metric dictionary",
        "",
        f"{len(METRICS)} metrics, generated from `issuer_benchmark.metrics.dictionary`. "
        "Source fields are declared in `issuer_benchmark.schema.fields`.",
        "",
        "Formulas use source-field identifiers. Call Report income items are calendar "
        "year-to-date; `FLOW_ANNUALIZED` metrics scale the YTD flow by 4/q (q = quarter of "
        "the report date) before dividing.",
        "",
        "## Summary",
        "",
        "| Key | Label | Family | Source | Unit | Higher is better |",
        "|---|---|---|---|---|---|",
    ]
    for m in METRICS.values():
        hib = "n/a" if m.higher_is_better is None else ("yes" if m.higher_is_better else "no")
        out.append(
            f"| `{m.key}` | {_cell(m.label)} | {m.family.name} | {m.source.name} "
            f"| {m.unit.name} | {hib} |"
        )
    for family in Family:
        out += ["", f"## {family.name}: {family.value}"]
        for m in by_family(family):
            hib = "not meaningful" if m.higher_is_better is None else str(m.higher_is_better)
            out += [
                "",
                f"### `{m.key}`",
                "",
                f"**{m.label}**",
                "",
                f"- Formula: `{m.formula}`",
                f"- Source fields: {', '.join(f'`{f}`' for f in m.source_fields)}",
                f"- Source: {m.source.name}",
                f"- Unit: {m.unit.name}",
                f"- Periodicity: {m.periodicity.name}",
                f"- Disclosure: {m.disclosure.name}",
                f"- Higher is better: {hib}",
                f"- Eligibility: {m.eligibility.text if m.eligibility else 'all institutions'}",
                "",
                m.notes,
            ]
    out += [
        "",
        "## Source fields",
        "",
        "Identity = code/column and meaning confirmed against the agency dictionary. "
        "Line = printed line-item number confirmed.",
        "",
        "| Identifier | Source | Schedule / table | Line item | Codes | Identity | Line |",
        "|---|---|---|---|---|---|---|",
    ]
    for f in FIELDS.values():
        ident = "verified" if f.verification is Verification.VERIFIED else "**UNVERIFIED**"
        line = "verified" if f.line_item_verified else "unverified"
        out.append(
            f"| `{f.identifier}` | {f.source.name} | {_cell(f.schedule)} | {_cell(f.line_item)} "
            f"| {', '.join(f'`{c}`' for c in f.codes)} | {ident} | {line} |"
        )
    conditional = [f for f in FIELDS.values() if f.is_conditional]
    out += [
        "",
        "## Conditional availability",
        "",
        "These fields are reported only when the condition holds. A missing value means "
        "'not reported', never zero. Any metric using one evaluates to null when it is "
        "unavailable, never to a partial computation.",
        "",
    ]
    for f in conditional:
        users = [m.key for m in METRICS.values() if f.identifier in m.source_fields]
        out.append(
            f"- `{f.identifier}` (used by {', '.join(f'`{u}`' for u in users)}): "
            f"{_cell(f.availability_condition)}"
        )
    todos = [f for f in FIELDS.values() if f.todo]
    out += ["", "## Open verification TODOs", ""]
    for f in todos:
        out.append(f"- `{f.identifier}`: {_cell(f.todo)}")
    return "\n".join(out) + "\n"


def _cmd_docs(args: argparse.Namespace) -> int:
    path: Path = args.output
    rendered = render_metrics_markdown().encode("utf-8")
    if args.check:
        current = path.read_bytes() if path.exists() else b""
        if current != rendered:
            print(f"{path} is out of date; run: issuer-benchmark docs", file=sys.stderr)
            return 1
        print(f"{path} is up to date")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(rendered)
    print(f"wrote {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="issuer-benchmark",
        description="Benchmarking of issuers against their peers.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    sub = parser.add_subparsers(dest="command")
    docs = sub.add_parser("docs", help="regenerate docs/metrics.md from the metric dictionary")
    docs.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_METRICS_DOC,
        help=f"output path (default: {DEFAULT_METRICS_DOC.as_posix()})",
    )
    docs.add_argument(
        "--check",
        action="store_true",
        help="exit 1 if the file differs from what would be generated",
    )
    docs.set_defaults(func=_cmd_docs)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
