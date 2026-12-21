"""Bank-quarter exclusions: one bank's record fails a data-quality check, so that bank is
dropped from that quarter and the quarter itself is kept.

The checks are not relaxed. A record that fails one is removed from the panel, and the run
records the removal with the values that failed, so every exclusion is visible:

  - in ``CallReportLoad.exclusions`` and ``PanelAssembly.exclusions`` as the run goes;
  - in the exclusions table the run writes (``write_exclusions``), one row per failure:
    ``rssd_id, report_date, institution_name, check, reason, failed_values, reviewed,
    assessment``. The table is merged by quarter, so a run over some quarters replaces
    those quarters' rows and keeps the rest. Its row count is the running count.

``ASSESSMENTS`` holds the written review of each exclusion, keyed by (RSSD ID, report date).
An exclusion without one is written with ``reviewed = no`` and printed as UNREVIEWED: the run
still drops the record, but the gap has no explanation yet. Nothing here fills, imputes or
corrects a value.

``MAX_EXCLUSIONS_PER_QUARTER`` is a guard, not a tuning knob. Two or three bad records in a
quarter of four thousand filers is plausible; dozens means the parser or a field mapping is
wrong, and dropping banks would hide that. Past the limit the quarter fails outright.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "ASSESSMENTS",
    "EXCLUSION_COLUMNS",
    "MAX_EXCLUSIONS_PER_QUARTER",
    "Exclusion",
    "ExclusionLimitError",
    "check_limit",
    "read_exclusions",
    "write_exclusions",
]

MAX_EXCLUSIONS_PER_QUARTER = 10

EXCLUSION_COLUMNS = (
    "rssd_id",
    "report_date",
    "institution_name",
    "check",
    "reason",
    "failed_values",
    "reviewed",
    "assessment",
)


@dataclass(frozen=True)
class Exclusion:
    rssd_id: int
    report_date: str  # ISO date
    institution_name: str
    check: str  # short id of the check that failed
    reason: str  # what failed, in words
    failed_values: Mapping[str, int | float | None] = field(default_factory=dict)

    @property
    def key(self) -> tuple[int, str]:
        return (self.rssd_id, self.report_date)

    def row(self) -> dict[str, str]:
        assessment = ASSESSMENTS.get(self.key, "")
        return {
            "rssd_id": str(self.rssd_id),
            "report_date": self.report_date,
            "institution_name": self.institution_name,
            "check": self.check,
            "reason": self.reason,
            "failed_values": json.dumps(dict(self.failed_values), sort_keys=True),
            "reviewed": "yes" if assessment else "no",
            "assessment": assessment,
        }


class ExclusionLimitError(RuntimeError):
    """More bank-quarters failed a check than a few bad records would explain."""


def check_limit(exclusions: Iterable[Exclusion], report_date: str) -> None:
    banks = sorted({e.rssd_id for e in exclusions})
    if len(banks) > MAX_EXCLUSIONS_PER_QUARTER:
        raise ExclusionLimitError(
            f"{report_date}: {len(banks)} banks fail data-quality checks (limit "
            f"{MAX_EXCLUSIONS_PER_QUARTER}). That many points at the parser or a field "
            f"mapping, not at individual records; the quarter is not loaded. "
            f"First RSSD IDs: {banks[:10]}"
        )


# ---- written assessments -----------------------------------------------------------------
_FLAGSTAR = (
    "Flagstar Bank, N.A. files FFIEC 031 and leaves RCFN3404 (average interest-bearing "
    "deposits in foreign offices) blank. The loader sets that blank to 0 only when "
    "consolidated loans (RCFD2122) equal domestic loans (RCON2122) and foreign-office "
    "deposits (RCFN2200) are blank or 0. Flagstar filed FFIEC 041 at 2023-03-31 and "
    "2023-06-30 and FFIEC 031 from 2023-09-30, so ten of the twelve quarters 2023-03-31 to "
    "2025-12-31 are on the 031. In two of those ten consolidated exceeds domestic by $1 "
    "thousand (2023-09-30: 85,920,917 vs 85,920,916; 2024-06-30: 82,398,175 vs "
    "82,398,174); in the other eight the two figures match exactly; RCFN2200 is 0 or blank "
    "in all ten. This reads as rounding rather than foreign-office activity. The rule is not "
    "changed: it cannot tell a $1 thousand rounding difference from a $1 thousand foreign "
    "loan, so the record is excluded rather than guessed at, and Flagstar has a gap in "
    "these two quarters."
)
_LINDSAY = (
    "The First National Bank of Lindsay (Lindsay, OK) reports an allowance for credit "
    "losses on loans and leases (RCON3123) of -7,427 thousand, against +2,753 at "
    "2024-03-31 and +2,768 at 2024-06-30, on total assets of about $114 million. A negative "
    "allowance is not a valid balance. The bank files no Call Report after this quarter; a "
    "closure would explain that, but it has not been verified here. The record is excluded "
    "and not corrected."
)

ASSESSMENTS: dict[tuple[int, str], str] = {
    (694904, "2023-09-30"): _FLAGSTAR,
    (694904, "2024-06-30"): _FLAGSTAR,
    (296858, "2024-09-30"): _LINDSAY,
}


# ---- the table ---------------------------------------------------------------------------
def read_exclusions(path: Path | str) -> list[dict[str, str]]:
    p = Path(path)
    if not p.exists():
        return []
    with p.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if rows and tuple(rows[0]) != EXCLUSION_COLUMNS:
        raise ValueError(f"{p}: columns {tuple(rows[0])}, expected {EXCLUSION_COLUMNS}")
    return rows


def write_exclusions(
    path: Path | str, exclusions: Iterable[Exclusion], quarters: Iterable[str]
) -> list[dict[str, str]]:
    """Replace the rows for ``quarters`` with ``exclusions``, keep every other row, and
    write the table sorted by (report date, RSSD ID, check). Returns all rows written."""
    covered = set(quarters)
    kept = [r for r in read_exclusions(path) if r["report_date"] not in covered]
    rows = kept + [e.row() for e in exclusions]
    rows.sort(key=lambda r: (r["report_date"], int(r["rssd_id"]), r["check"], r["reason"]))
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=EXCLUSION_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return rows
