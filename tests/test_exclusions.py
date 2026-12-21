"""The exclusions table: machine-readable, merged by quarter, every row either reviewed or
flagged, and the committed copy in step with the written assessments."""

from __future__ import annotations

import json
from pathlib import Path

from issuer_benchmark.sources.exclusions import (
    ASSESSMENTS,
    EXCLUSION_COLUMNS,
    Exclusion,
    read_exclusions,
    write_exclusions,
)

ROOT = Path(__file__).resolve().parents[1]
COMMITTED = ROOT / "docs" / "exclusions.csv"
METHODOLOGY = ROOT / "docs" / "methodology.md"


def _ex(rssd: int, date: str, check: str = "negative_value") -> Exclusion:
    return Exclusion(rssd, date, f"BANK {rssd}", check, "why", {"x": -1.0})


def test_a_run_replaces_its_own_quarters_and_keeps_the_rest(tmp_path: Path) -> None:
    p = tmp_path / "ex.csv"
    write_exclusions(p, [_ex(1, "2024-03-31"), _ex(2, "2024-06-30")], ["2024-03-31", "2024-06-30"])
    # A later run over 2024-06-30 only: its rows are replaced, 2024-03-31 is kept.
    rows = write_exclusions(p, [_ex(3, "2024-06-30")], ["2024-06-30"])
    assert [(r["rssd_id"], r["report_date"]) for r in rows] == [
        ("1", "2024-03-31"),
        ("3", "2024-06-30"),
    ]
    assert read_exclusions(p) == rows
    assert tuple(rows[0]) == EXCLUSION_COLUMNS
    # A run that clears a quarter leaves no stale row behind.
    assert write_exclusions(p, [], ["2024-03-31", "2024-06-30"]) == []


def test_an_exclusion_without_a_written_assessment_is_marked_unreviewed(tmp_path: Path) -> None:
    (row,) = write_exclusions(tmp_path / "ex.csv", [_ex(1, "2024-03-31")], ["2024-03-31"])
    assert row["reviewed"] == "no" and row["assessment"] == ""
    assert json.loads(row["failed_values"]) == {"x": -1.0}


def test_the_committed_table_is_fully_reviewed_and_matches_the_assessments() -> None:
    rows = read_exclusions(COMMITTED)
    assert rows, "docs/exclusions.csv is missing or empty"
    assert all(r["reviewed"] == "yes" for r in rows)
    assert {(int(r["rssd_id"]), r["report_date"]) for r in rows} == set(ASSESSMENTS)
    for r in rows:
        assert r["assessment"] == ASSESSMENTS[(int(r["rssd_id"]), r["report_date"])]
        assert json.loads(r["failed_values"])  # the values that failed are recorded


def test_flagstar_gaps_are_explained_in_writing() -> None:
    flagstar = [r for r in read_exclusions(COMMITTED) if r["rssd_id"] == "694904"]
    assert {r["report_date"] for r in flagstar} == {"2023-09-30", "2024-06-30"}
    for r in flagstar:
        values = json.loads(r["failed_values"])
        assert values["RCFD2122"] - values["RCON2122"] == 1  # $1 thousand
        assert values["RCFN2200"] == 0
        assert "rounding" in r["assessment"] and "rule is not" in r["assessment"]


def test_the_methodology_note_lists_every_exclusion() -> None:
    text = METHODOLOGY.read_text("utf-8")
    for r in read_exclusions(COMMITTED):
        assert f"| {r['rssd_id']} | {r['report_date']} |" in text, r
