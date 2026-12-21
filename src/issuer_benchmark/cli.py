"""Command-line entry point.

Subcommands:
  docs    regenerate docs/metrics.md from the metric dictionary (``--check`` to verify)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from issuer_benchmark import __version__
from issuer_benchmark.metrics import METRICS, Family, by_family
from issuer_benchmark.schema import FIELDS, Verification
from issuer_benchmark.sources import TARGET_QUARTER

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


def _cmd_import_manual(args: argparse.Namespace) -> int:
    from datetime import datetime

    from issuer_benchmark.sources.base import Cache

    when = datetime.fromisoformat(args.retrieved)
    if when.tzinfo is None:
        raise SystemExit("--retrieved needs a timezone, e.g. 2026-12-14T16:59:00-05:00")
    v = Cache(args.raw_dir).import_manual(
        args.source, args.date, args.file, retrieved_at=when, origin=args.origin
    )
    print(json.dumps(v.__dict__, indent=2))
    return 0


def _cmd_load(args: argparse.Namespace) -> int:
    from issuer_benchmark.sources import load_quarter
    from issuer_benchmark.sources.base import Cache, RefreshPolicy

    policy = (
        RefreshPolicy.offline(accept_stale=args.accept_stale)
        if args.offline
        else RefreshPolicy(accept_stale=args.accept_stale)
    )
    q = load_quarter(args.date, Cache(args.raw_dir), policy)
    hc = q.holding_companies
    summary = {
        "report_date": str(q.report_date.date()),
        "call_report": {
            "cdr_as_of": q.call_report.cdr_as_of,
            "filers_by_form": q.call_report.filers_by_form,
            "structural_zeros": q.call_report.structural_zeros,
        },
        "ubpr": {"produced": q.ubpr.produced, "banks": len(q.ubpr.frame)},
        "bank_quarters": len(q.bank_quarters),
        "tccp": {
            "products": q.tccp.products,
            "institutions": q.tccp.institutions,
            "duplicate_keys": q.tccp.duplicate_keys,
            "exact_duplicates": q.tccp.exact_duplicates,
            "blank_fee_type": q.tccp.blank_fee_type,
            "sentinel_counts": q.tccp.sentinel_counts,
        },
        "y9c": {"rows_in_file": q.y9c.rows_in_file, "y9c_filers": q.y9c.y9c_filers},
        "holding_company_join": {
            "by_outcome": hc["hc_match"].value_counts().to_dict(),
            "distinct_holding_companies_matched": int(hc["hc_rssd_id"].nunique()),
            "joint_control_banks": int((hc["hc_top_tier_filers"] > 1).sum()),
        },
    }
    print(json.dumps(summary, indent=2))
    if args.manifest:
        Path(args.manifest).write_text(q.manifest.to_json(), encoding="utf-8")
        print(f"wrote {args.manifest}")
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

    load = sub.add_parser("load", help="load one report date from all four sources")
    load.add_argument(
        "--date",
        default=TARGET_QUARTER,
        help=f"report date (default: target quarter {TARGET_QUARTER}; see docs/methodology.md)",
    )
    load.add_argument("--raw-dir", type=Path, default=Path("data") / "raw")
    load.add_argument("--offline", action="store_true", help="never fetch; use the cache only")
    load.add_argument(
        "--accept-stale", action="store_true", help="use (and flag) vintages past max age"
    )
    load.add_argument("--manifest", type=Path, help="write the run's vintage manifest here")
    load.set_defaults(func=_cmd_load)

    imp = sub.add_parser(
        "import-manual", help="cache a file downloaded by hand (e.g. from NIC) as a vintage"
    )
    imp.add_argument("--source", required=True, help="y9c or nic_relationships, ...")
    imp.add_argument("--date", required=True, help="report date the file is used for")
    imp.add_argument("--file", required=True, type=Path)
    imp.add_argument("--retrieved", required=True, help="ISO time it was downloaded, with tz")
    imp.add_argument("--origin", required=True, help="where it came from (URL or page)")
    imp.add_argument("--raw-dir", type=Path, default=Path("data") / "raw")
    imp.set_defaults(func=_cmd_import_manual)

    bf = sub.add_parser(
        "backfill",
        help="run the Call Report and UBPR loaders over a quarter range; report per quarter",
    )
    bf.add_argument("--start", default="2023-03-31")
    bf.add_argument("--end", default=TARGET_QUARTER)
    bf.add_argument("--raw-dir", type=Path, default=Path("data") / "raw")
    bf.add_argument("--offline", action="store_true", help="never fetch; use the cache only")
    bf.add_argument("--report", type=Path, help="also write the per-quarter report as JSON")
    bf.add_argument(
        "--exclusions",
        type=Path,
        default=Path("docs") / "exclusions.csv",
        help="exclusions table to update (rows for the quarters run are replaced)",
    )
    bf.set_defaults(func=_cmd_backfill)

    run = sub.add_parser(
        "run",
        help="clean checkout to deck and dashboard: load 12 quarters, compute, write the "
        "deck, start the dashboard (needs the manual FR Y-9C drop for the target quarter)",
    )
    run.add_argument("--institution", type=int, required=True, help="RSSD ID for the deck")
    run.add_argument("--metric", default="return_on_assets", help="metric for the per-metric "
                     "exhibits (quartile position, rank migration)")  # fmt: skip
    run.add_argument("--raw-dir", type=Path, default=Path("data") / "raw")
    run.add_argument("--out", type=Path, default=Path("data") / "processed" / "run")
    run.add_argument("--offline", action="store_true", help="never fetch; use the cache only")
    run.add_argument("--resamples", type=int, default=None, help="bootstrap resamples")
    run.add_argument("--port", type=int, default=8501)
    run.add_argument(
        "--narrative",
        action="store_true",
        help="draft the institution's narrative with the configured model (needs "
        "ANTHROPIC_API_KEY) and validate it; a failing draft fails the run",
    )
    run.add_argument("--narrative-peers", choices=("cluster", "knn"), default="knn")
    run.add_argument(
        "--check-dashboard",
        action="store_true",
        help="start the dashboard, confirm it answers, then stop it and exit",
    )
    run.set_defaults(func=_cmd_run)

    val = sub.add_parser(
        "validate-narrative",
        help="recompute every cited figure and check every claim; exit 1 on any failure",
    )
    val.add_argument("draft", type=Path)
    val.add_argument("--date", default=TARGET_QUARTER, help="report date whose pipeline to load")
    val.set_defaults(func=_cmd_validate_narrative)
    return parser


def _cmd_backfill(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from issuer_benchmark.sources.backfill import backfill
    from issuer_benchmark.sources.base import Cache, RefreshPolicy
    from issuer_benchmark.sources.exclusions import write_exclusions

    policy = RefreshPolicy.offline(accept_stale=True) if args.offline else RefreshPolicy()
    rows = backfill(args.start, args.end, Cache(args.raw_dir), policy)
    for r in rows:
        status = r.missing_fields or r.error or "ok"
        print(
            f"{r.report_date}  filers {r.call_report_filers}  ubpr {r.ubpr_banks}  "
            f"panel {r.bank_quarters}  excluded {len(r.exclusions)}  "
            f"interchange {r.interchange_disclosers_by_form}  y9c {r.y9c}  {status}"
        )
    if args.report:
        Path(args.report).write_text(json.dumps([asdict(r) for r in rows], indent=2), "utf-8")
    loaded = [r.report_date for r in rows if not (r.missing_fields or r.error)]
    table = write_exclusions(
        args.exclusions, [e for r in rows for e in r.exclusions], quarters=loaded
    )
    print(f"exclusions: {len(table)} bank-quarter(s) in {args.exclusions}")
    for e in table:
        flag = "" if e["reviewed"] == "yes" else "  UNREVIEWED"
        print(f"  {e['report_date']}  {e['rssd_id']}  {e['institution_name']}  {e['check']}{flag}")
    failed = [r.report_date for r in rows if r.missing_fields or r.error]
    if failed:
        print(f"FAILED quarters: {failed}")
    return 1 if failed else 0


def _cmd_run(args: argparse.Namespace) -> int:
    from issuer_benchmark.analysis.bootstrap import DEFAULT_RESAMPLES
    from issuer_benchmark.exhibits.pipeline import ManualDataMissing, RunFailed, run
    from issuer_benchmark.sources.base import RefreshPolicy

    policy = RefreshPolicy.offline(accept_stale=True) if args.offline else RefreshPolicy()
    try:
        result = run(
            args.institution,
            raw_dir=args.raw_dir,
            out_dir=args.out,
            metric=args.metric,
            policy=policy,
            resamples=args.resamples or DEFAULT_RESAMPLES,
            port=args.port,
            narrative=args.narrative,
            narrative_peers=args.narrative_peers,
        )
    except (ManualDataMissing, RunFailed) as exc:
        print(exc, file=sys.stderr)
        return 2
    assert result.server is not None
    if args.check_dashboard:
        result.server.terminate()
        result.server.wait(timeout=30)
        print("dashboard answered its health check; stopped (--check-dashboard)")
        return 0
    print("dashboard running; Ctrl-C to stop")
    try:
        result.server.wait()
    except KeyboardInterrupt:
        result.server.terminate()
    return 0


def _cmd_validate_narrative(args: argparse.Namespace) -> int:
    from issuer_benchmark.narrative.validate import main as validate_main

    return validate_main([str(args.draft), "--date", args.date])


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
