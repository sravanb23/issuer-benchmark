"""Backfill: run the existing Call Report and UBPR loaders over a range of quarters.

No period-aware field mapping exists or is needed for 2023-03-31 onward. Every declared field
was in force for the whole span (RIADJJ33 from 2019, RCONHK16/HK17 from 2017). The loaders
are used unchanged: a quarter in which a declared field is absent raises
``MissingFieldError``. That error is recorded for the quarter, and the backfill carries on,
so every such quarter is reported rather than only the first.

Each download is cached as a vintage with its retrieval timestamp (``sources.base.Cache``).
The UBPR four-period file is one per year and serves that year's four quarters. FR Y-9C is
never fetched here: NIC refuses scripted clients. The report says which quarters have a
cached Y-9C, which have a manual file waiting to be imported, and which have neither.

A bank whose record fails a data-quality check is dropped from that quarter, and the quarter
is kept (``sources.exclusions``). Every such exclusion is in ``QuarterStatus.exclusions``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from issuer_benchmark.schema.keys import parse_report_date
from issuer_benchmark.sources import assemble_panel, y9c
from issuer_benchmark.sources.base import Cache, RefreshPolicy
from issuer_benchmark.sources.call_report import MissingFieldError, load_call_report
from issuer_benchmark.sources.exclusions import Exclusion
from issuer_benchmark.sources.ubpr import load_ubpr

__all__ = ["QuarterStatus", "backfill", "quarter_range", "y9c_status"]


def quarter_range(start: object, end: object) -> list[pd.Timestamp]:
    """Every calendar quarter-end from ``start`` to ``end`` inclusive."""
    a, b = parse_report_date(start), parse_report_date(end)
    return list(pd.date_range(a, b, freq="QE"))


@dataclass
class QuarterStatus:
    report_date: str
    call_report_retrieved: str = ""
    ubpr_retrieved: str = ""
    call_report_filers: int | None = None
    filers_by_form: dict[str, int] = field(default_factory=dict)
    ubpr_banks: int | None = None
    bank_quarters: int | None = None  # institutions with both sources (the pipeline's panel)
    missing_fields: str = ""  # MissingFieldError text, if any
    error: str = ""  # any other failure
    interchange_disclosers_by_form: dict[str, int] = field(default_factory=dict)
    y9c: str = ""
    exclusions: list[Exclusion] = field(default_factory=list)


def y9c_status(cache: Cache, date: pd.Timestamp) -> str:
    """'cached', 'manual file present, not imported', or 'missing'. Never fetches."""
    if cache.latest(y9c.SOURCE_NAME, date) is not None:
        return "cached"
    manual = Path(cache.root) / "manual" / f"BHCF{date.strftime('%Y%m%d')}.ZIP"
    if manual.exists():
        return "manual file present, not imported"
    return "missing"


def backfill(
    start: object, end: object, cache: Cache, policy: RefreshPolicy
) -> list[QuarterStatus]:
    out = []
    for date in quarter_range(start, end):
        s = QuarterStatus(report_date=date.date().isoformat(), y9c=y9c_status(cache, date))
        try:
            cr, cv = load_call_report(date, cache, policy)
            s.call_report_retrieved = cv.retrieved_at
            s.call_report_filers = sum(cr.filers_by_form.values())  # every filer in the file
            s.filers_by_form = dict(sorted(cr.filers_by_form.items()))
            ich = cr.frame[cr.frame["cr_interchange_fees"].notna()]
            s.interchange_disclosers_by_form = {
                str(k): int(v) for k, v in ich["filing_form"].value_counts().sort_index().items()
            }
            ub, uv = load_ubpr(date, cache, policy)
            s.ubpr_retrieved = uv.retrieved_at
            s.ubpr_banks = len(ub.frame)
            panel = assemble_panel(cr, ub)
            s.bank_quarters = len(panel.frame)
            s.exclusions = panel.exclusions
        except MissingFieldError as exc:
            s.missing_fields = str(exc)
        except Exception as exc:  # recorded per quarter; the run continues
            s.error = f"{type(exc).__name__}: {exc}"
        out.append(s)
    return out
