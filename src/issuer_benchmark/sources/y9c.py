"""FR Y-9C holding-company data and the NIC relationship file (FFIEC National Information
Center, https://www.ffiec.gov/npw/FinancialReport/DataDownload).

NIC refuses scripted clients (HTTP 403, checked 2026-12-14), so these files are downloaded
by a person and brought into the cache with ``Cache.import_manual``, which records who
fetched them and when. Nothing here touches the network.

FR Y-9C file ("BHCF<YYYYMMDD>.ZIP")
    One caret-delimited text file. Header row of MDRM codes, one row per holding company.
    The June and December files also carry FR Y-9SP filers (small holding companies,
    semiannual), so the file's row count is not the Y-9C filer count: a row is a Y-9C
    filer when it reports BHCK2170 (total assets, FR Y-9C). Codes, verified in MDRM:
    RSSD9001 'RSSD ID', RSSD9999 'REPORTING DATE', RSSD9017 'LEGAL NAME',
    BHCK2170 'TOTAL ASSETS' (FR Y-9C, from 1981-06-30).

Relationships file ("CSV_RELATIONSHIPS.zip")
    Every parent-offspring relationship NIC records, with its start and end dates, so
    one file serves any as-of date. Columns used: ID_RSSD_PARENT, ID_RSSD_OFFSPRING,
    CTRL_IND (1 = control), DT_START and DT_END (YYYYMMDD; 99991231 = open-ended).
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from issuer_benchmark.schema.keys import parse_report_date, parse_rssd
from issuer_benchmark.sources.call_report import MissingFieldError

__all__ = [
    "RELATIONSHIP_COLUMNS",
    "SOURCE_NAME",
    "SOURCE_RELATIONSHIPS",
    "Y9C_CODES",
    "Y9cLoad",
    "parse_relationships",
    "parse_y9c",
]

SOURCE_NAME = "y9c"
SOURCE_RELATIONSHIPS = "nic_relationships"
Y9C_CODES = {"rssd_id": "RSSD9001", "report_date": "RSSD9999", "name": "RSSD9017"}
Y9C_TOTAL_ASSETS = "BHCK2170"
RELATIONSHIP_COLUMNS = ("ID_RSSD_PARENT", "ID_RSSD_OFFSPRING", "CTRL_IND", "DT_START", "DT_END")


@dataclass
class Y9cLoad:
    frame: pd.DataFrame  # rssd_id, report_date, name, total_assets (Y-9C filers only)
    report_date: pd.Timestamp
    rows_in_file: int  # Y-9C plus Y-9SP rows
    y9c_filers: int


def _single_member(path: Path | str) -> tuple[str, str]:
    with zipfile.ZipFile(path) as z:
        members = [n for n in z.namelist() if not n.endswith("/")]
        if len(members) != 1:
            raise ValueError(f"{path}: expected one file in the zip, found {members}")
        return members[0], z.read(members[0]).decode("latin-1")


def parse_y9c(path: Path | str) -> Y9cLoad:
    _, text = _single_member(path)
    df = pd.read_csv(io.StringIO(text), sep="^", dtype=str, keep_default_na=False)
    df.columns = [c.strip() for c in df.columns]
    need = [*Y9C_CODES.values(), Y9C_TOTAL_ASSETS]
    missing = [c for c in need if c not in df.columns]
    if missing:
        raise MissingFieldError(f"FR Y-9C file lacks {missing}")
    dates = df[Y9C_CODES["report_date"]].map(parse_report_date)
    if dates.nunique() != 1:
        raise ValueError("an FR Y-9C file must carry one report date")
    assets = df[Y9C_TOTAL_ASSETS].str.strip()
    filer = assets.ne("")
    frame = pd.DataFrame(
        {
            "rssd_id": parse_rssd(df.loc[filer, Y9C_CODES["rssd_id"]], what="RSSD9001").to_numpy(),
            "report_date": pd.to_datetime(dates[filer]).astype("datetime64[us]").to_numpy(),
            "name": df.loc[filer, Y9C_CODES["name"]].str.strip().astype("str").to_numpy(),
            "total_assets": pd.to_numeric(assets[filer], errors="raise").astype("Int64").to_numpy(),
        }
    )
    if frame["rssd_id"].duplicated().any():
        raise ValueError("FR Y-9C file lists a holding company twice")
    return Y9cLoad(
        frame=frame,
        report_date=pd.Timestamp(dates.iloc[0]),
        rows_in_file=len(df),
        y9c_filers=len(frame),
    )


def parse_relationships(path: Path | str) -> pd.DataFrame:
    _, text = _single_member(path)
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    df.columns = [c.strip().lstrip("#") for c in df.columns]
    missing = [c for c in RELATIONSHIP_COLUMNS if c not in df.columns]
    if missing:
        raise MissingFieldError(f"NIC relationships file lacks {missing}")
    return df[list(RELATIONSHIP_COLUMNS)]
