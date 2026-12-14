"""Command-line entry point. Stub only: supports --version."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from issuer_benchmark import __version__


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
