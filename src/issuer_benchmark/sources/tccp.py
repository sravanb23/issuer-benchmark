"""CFPB Terms of Credit Card Plans (TCCP) survey release workbook.

Source file
    https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_<YYYY-MM-DD>.xlsx, one
    sheet ("TCCP Survey") with a title block above a header row that starts with
    "Institution Name". One row per surveyed card product.

What CFPB documents, and what it does not (checked 2026-12-14)
    The web data dictionary defines a single "Purchase APR" ("as it is disclosed in the
    card product's credit card agreement as of the last business day of the reporting
    period"). It does not define the release columns "Purchase APR no score / poor / good /
    great / min / median / max", does not mention 999, and lists "Periodic Fee Type" valid
    values "Annual, Monthly, Weekly, or Other" with no "None". The survey user guide linked
    from the TCCP page returned 404. The FAQ and technical Q&A pages address none of these.

What the 2025-12-31 workbook itself shows (the basis for the checks below)
    * Purchase APR min / median / max are present for every product that offers a purchase
      APR (625 of 663), including the 229 whose APR does not vary by credit tier and that
      have no tier APRs at all. So "median" is not computed from the four credit-tier
      columns; it is an issuer-reported point inside the product's own APR range
      (min <= median <= max in all 599 rows without a sentinel). What it is a median of
      (accounts, offers, or the disclosed range) is undocumented.
    * 9.99 (999 percent entered, stored as a fraction) appears in the tier columns and in
      "Purchase APR median" (26 rows), never in min or max. No other APR value is >= 1.
      999 also appears once in "Median Length of Balance Transfer APR" (not loaded).
    * "Periodic Fee Type" is blank for 545 products. For every one of them every periodic
      fee amount column (Annual, Monthly, Weekly, Other) is blank, and no product reports a
      $0 annual fee. Since "None" is not an answer option, blank is the only way the file can
      say "no periodic fee". The loader enforces this: a blank type next to any fee amount
      raises, so blank never silently stands for something else.
    * (institution, product name, report date) is not unique: same-named variants differ
      in fees, APRs or features, and one pair is an exact duplicate. Every row is kept; the
      load report counts them.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from issuer_benchmark.schema.fields import FIELDS
from issuer_benchmark.schema.keys import parse_report_date
from issuer_benchmark.schema.panel import TCCP_COLUMNS
from issuer_benchmark.sources.base import (
    Cache,
    Fetcher,
    FetchResult,
    RefreshPolicy,
    RunManifest,
    Vintage,
)
from issuer_benchmark.sources.call_report import MissingFieldError

__all__ = ["SOURCE_NAME", "TccpLoad", "load_tccp", "parse_tccp", "tccp_fetcher", "tccp_url"]

SOURCE_NAME = "tccp"
_HEADER_ANCHOR = "Institution Name"
_PERIODIC_AMOUNTS = ("Annual Fee", "Monthly Fee", "Weekly Fee", "Other Periodic Fee Amount")
_APR_COLUMNS = (
    "Purchase APR no score",
    "Purchase APR poor",
    "Purchase APR good",
    "Purchase APR great",
    "Purchase APR min",
    "Purchase APR median",
    "Purchase APR max",
)


def tccp_url(report_date: object) -> str:
    d = parse_report_date(report_date)
    return f"https://files.consumerfinance.gov/f/documents/cfpb_tccp-data_{d:%Y-%m-%d}.xlsx"


@dataclass
class TccpLoad:
    frame: pd.DataFrame  # TCCP_COLUMNS
    report_date: pd.Timestamp
    products: int
    institutions: int
    duplicate_keys: int  # rows sharing (institution, product, report date) with another
    exact_duplicates: int  # rows identical to an earlier row in every column
    sentinel_counts: dict[str, int] = field(default_factory=dict)  # APR column -> 9.99/999 rows
    blank_fee_type: int = 0


def parse_tccp(content: bytes | Path | str) -> TccpLoad:
    src = io.BytesIO(content) if isinstance(content, bytes) else Path(content)
    raw = pd.read_excel(src, header=None, dtype=object)
    anchor = raw.apply(lambda r: r.astype(str).str.strip().eq(_HEADER_ANCHOR).any(), axis=1)
    if not anchor.any():
        raise MissingFieldError(f"no header row containing {_HEADER_ANCHOR!r}")
    h = int(anchor.to_numpy().argmax())
    header = [str(c).strip() if pd.notna(c) else "" for c in raw.iloc[h]]
    df = raw.iloc[h + 1 :].copy()
    df.columns = header
    df = df.loc[:, [c for c in header if c]]
    df = df[df[_HEADER_ANCHOR].notna()].reset_index(drop=True)

    declared = {i: FIELDS[i].codes[0] for i in TCCP_COLUMNS}
    needed = set(declared.values()) | set(_PERIODIC_AMOUNTS) | set(_APR_COLUMNS)
    missing = sorted(needed - set(df.columns))
    if missing:
        raise MissingFieldError(f"TCCP workbook lacks declared columns {missing}")

    # Undocumented-encoding checks (see module docstring). Fail loudly, never reinterpret.
    for c in _APR_COLUMNS:
        v = pd.to_numeric(df[c], errors="raise")
        sentinels = FIELDS["tccp_purchase_apr_median"].missing_sentinels
        odd = v[(v >= 1) & ~v.isin(sentinels)]
        if len(odd):
            raise ValueError(f"{c}: values >= 1 that are not a declared sentinel: {list(odd[:5])}")
    fee_type = df["Periodic Fee Type"].map(lambda x: None if pd.isna(x) else str(x).strip())
    blank = fee_type.isna() | fee_type.eq("")
    amounts = df[list(_PERIODIC_AMOUNTS)].notna().any(axis=1)
    if (blank & amounts).any():
        raise ValueError(
            f"{int((blank & amounts).sum())} products have a blank Periodic Fee Type but a "
            "periodic fee amount; blank cannot be read as 'no periodic fee'"
        )
    has_annual = (
        fee_type.fillna("").str.split(";").map(lambda p: "Annual" in [t.strip() for t in p])
    )
    if (has_annual & df["Annual Fee"].isna()).any():
        raise ValueError("a product lists an Annual periodic fee without an Annual Fee amount")

    dates = df["Report Date"].map(parse_report_date)
    out = pd.DataFrame(
        {
            "tccp_institution_name": df["Institution Name"].astype(str).str.strip().astype("str"),
            "tccp_product_name": df["Product Name"].astype(str).str.strip().astype("str"),
            "tccp_report_date": pd.to_datetime(dates).astype("datetime64[us]"),
            "tccp_purchase_apr_median": pd.to_numeric(
                df["Purchase APR median"], errors="raise"
            ).astype("float64"),
            "tccp_periodic_fee_type": fee_type.where(~blank, None).astype("str"),
            "tccp_annual_fee": pd.to_numeric(df["Annual Fee"], errors="raise").astype("Float64"),
        }
    )[list(TCCP_COLUMNS)]
    if out["tccp_report_date"].nunique() != 1:
        raise ValueError("a TCCP release must carry one report date")
    key = ["tccp_institution_name", "tccp_product_name", "tccp_report_date"]
    sentinels = FIELDS["tccp_purchase_apr_median"].missing_sentinels
    return TccpLoad(
        frame=out,
        report_date=pd.Timestamp(out["tccp_report_date"].iloc[0]),
        products=len(out),
        institutions=int(out["tccp_institution_name"].nunique()),
        duplicate_keys=int(out.duplicated(key, keep=False).sum()),
        exact_duplicates=int(
            df.drop(columns=[c for c in df.columns if c == ""]).duplicated().sum()
        ),
        sentinel_counts={c: int(pd.to_numeric(df[c]).isin(sentinels).sum()) for c in _APR_COLUMNS},
        blank_fee_type=int(blank.sum()),
    )


def tccp_fetcher(report_date: object) -> Fetcher:
    url = tccp_url(report_date)

    def fetch() -> FetchResult:
        import urllib.request

        req = urllib.request.Request(url, headers={"User-Agent": "issuer-benchmark (python)"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return FetchResult(r.read(), Path(url).name, url)

    return fetch


def load_tccp(
    report_date: object,
    cache: Cache,
    policy: RefreshPolicy,
    manifest: RunManifest | None = None,
) -> tuple[TccpLoad, Vintage]:
    vintage = cache.get(SOURCE_NAME, report_date, tccp_fetcher(report_date), policy, manifest)
    return parse_tccp(Path(vintage.path)), vintage
