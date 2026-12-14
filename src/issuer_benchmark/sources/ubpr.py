"""FFIEC Uniform Bank Performance Report ratios from the CDR bulk download.

Source file
    "UBPR Ratio -- Four Periods", tab-delimited, one zip per calendar year (the single-period
    UBPR product is offered only as XBRL). Each text file has a header row of UBPR concept
    codes after "Reporting Period" and "ID RSSD", two caption rows, then one row per bank
    per quarter, with "Reporting Period" like "12/31/2025 11:59:59 PM". Ratios are in
    percent, as FFIEC publishes them (already annualized where the concept is annualized).

Every UBPR field the dictionary declares must be found in some file of the zip, or
``MissingFieldError`` names it. A ratio FFIEC leaves blank (e.g. a zero denominator) stays
null; nothing is filled.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from issuer_benchmark.schema.fields import FIELDS, Source
from issuer_benchmark.schema.keys import parse_report_date, parse_rssd
from issuer_benchmark.sources.base import (
    Cache,
    Fetcher,
    FetchResult,
    RefreshPolicy,
    RunManifest,
    Vintage,
)
from issuer_benchmark.sources.call_report import CdrBulkClient, MissingFieldError, _read_table

__all__ = ["SOURCE_NAME", "UBPR_FIELDS", "UbprLoad", "load_ubpr", "parse_ubpr", "ubpr_fetcher"]

SOURCE_NAME = "ubpr"
UBPR_FIELDS: tuple[str, ...] = tuple(i for i, f in FIELDS.items() if f.source is Source.UBPR)
_PERIOD, _RSSD = "Reporting Period", "ID RSSD"


@dataclass
class UbprLoad:
    frame: pd.DataFrame  # rssd_id, report_date, every UBPR field
    report_date: pd.Timestamp
    produced: str  # "produced ... on" timestamp in the Readme
    located: dict[str, str]  # field -> file


def _read_ubpr_table(z: zipfile.ZipFile, name: str) -> pd.DataFrame:
    """UBPR files carry two caption rows; reuse the CRLF-safe reader and drop the second."""
    df = _read_table(z, name, caption_row=True)
    if len(df) and df.iloc[0][_PERIOD].strip() == "":
        df = df.iloc[1:]
    return df.reset_index(drop=True)


def parse_ubpr(path: Path | str, report_date: object) -> UbprLoad:
    date = parse_report_date(report_date)
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.endswith(".txt") and "UBPR Ratios" in n]
        readme = next((n for n in z.namelist() if n.lower() == "readme.txt"), None)
        produced = ""
        if readme:
            text = z.read(readme).decode("latin-1")
            marker = "on "
            line = next((ln for ln in text.splitlines() if "(CDR) on" in ln), "")
            produced = line.split(marker)[-1].rstrip(".").strip() if line else ""
        headers = {}
        for n in names:
            with z.open(n) as fh:
                headers[n] = [c.strip() for c in fh.readline().decode("latin-1").split("\t")]
        located: dict[str, str] = {}
        missing = []
        for ident in UBPR_FIELDS:
            code = FIELDS[ident].codes[0]
            hit = [n for n in names if code in headers[n]]
            if not hit:
                missing.append(f"{ident} ({code})")
            else:
                located[ident] = hit[0]
        if missing:
            raise MissingFieldError("declared UBPR fields not found: " + "; ".join(missing))

        out: pd.DataFrame | None = None
        for ident, name in located.items():
            code = FIELDS[ident].codes[0]
            t = _read_ubpr_table(z, name)
            periods = t[_PERIOD].map(parse_report_date)
            t = t[(periods == date).to_numpy()]
            if t.empty:
                raise LookupError(f"{Path(name).name} has no rows for {date.date()}")
            part = pd.DataFrame(
                {
                    "rssd_id": parse_rssd(t[_RSSD], what=f"{Path(name).name} ID RSSD").to_numpy(),
                    ident: pd.to_numeric(t[code].str.strip().replace("", None), errors="raise")
                    .astype("float64")
                    .to_numpy(),
                }
            )
            if part["rssd_id"].duplicated().any():
                raise ValueError(f"{Path(name).name}: duplicate ID RSSD for {date.date()}")
            out = part if out is None else out.merge(part, on="rssd_id", how="outer")
    assert out is not None
    out.insert(1, "report_date", pd.Series(date, index=out.index).astype("datetime64[us]"))
    return UbprLoad(
        frame=out[["rssd_id", "report_date", *UBPR_FIELDS]],
        report_date=date,
        produced=produced,
        located={k: Path(v).name for k, v in located.items()},
    )


def ubpr_fetcher(report_date: object, client: CdrBulkClient | None = None) -> Fetcher:
    year = str(parse_report_date(report_date).year)

    def fetch() -> FetchResult:
        c = client or CdrBulkClient()
        return c.download("PerformanceReportingSeriesFourPeriods", year)

    return fetch


def load_ubpr(
    report_date: object,
    cache: Cache,
    policy: RefreshPolicy,
    manifest: RunManifest | None = None,
) -> tuple[UbprLoad, Vintage]:
    """The four-period file is cached under the year's December report date, since one
    file serves every quarter of that year."""
    date = parse_report_date(report_date)
    key = pd.Timestamp(year=date.year, month=12, day=31)
    vintage = cache.get(SOURCE_NAME, key, ubpr_fetcher(date), policy, manifest)
    return parse_ubpr(vintage.path, date), vintage
