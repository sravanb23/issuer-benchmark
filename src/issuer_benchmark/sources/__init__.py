"""Loaders for the four agency sources: Call Report and UBPR (FFIEC CDR), FR Y-9C and the
NIC relationship file (FFIEC NIC), and the CFPB TCCP survey.

Every loader parses raw files that the cache layer (``sources.base``) has stored.
Downloads happen only through the cache; parsers never touch the network.

``load_quarter`` runs one report date end to end: the bank-quarter panel (Call Report +
UBPR, validated by the same ``validate_bank_quarters`` as the synthetic panel), the TCCP
product table, and the bank -> holding-company join, together with the vintage of every
file it used.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from issuer_benchmark.schema.keys import (
    attach_holding_company,
    holding_company_lookup,
    parse_report_date,
)
from issuer_benchmark.schema.panel import (
    BANK_QUARTER_COLUMNS,
    validate_bank_quarters,
    validate_tccp_products,
)
from issuer_benchmark.sources import call_report, tccp, ubpr, y9c
from issuer_benchmark.sources.base import Cache, RefreshPolicy, RunManifest

# The project's target quarter (M4.1). On the FFIEC 051, which 76% of Call Report filers use
# (3,327 of 4,394 at 2025-12-31), Schedule RI-E items 1 and 2, interchange among them, are
# collected only in the December report (FFIEC 051 General Instructions). Interchange is
# therefore an annual series for most of the population, and any non-December quarter is
# blind to it. See docs/methodology.md.
TARGET_QUARTER = "2025-12-31"

__all__ = [
    "CONSOLIDATION_TOLERANCE",
    "TARGET_QUARTER",
    "QuarterLoad",
    "assemble_bank_quarters",
    "check_consolidation",
    "load_quarter",
]


def assemble_bank_quarters(cr: call_report.CallReportLoad, ub: ubpr.UbprLoad) -> pd.DataFrame:
    """Call Report fields + UBPR ratios, joined on (RSSD ID, report date). Both sources
    must cover exactly the same banks: a Call Report filer without a UBPR row would
    otherwise get silently null ratios."""
    if cr.report_date != ub.report_date:
        raise ValueError(f"Call Report {cr.report_date.date()} vs UBPR {ub.report_date.date()}")
    a, b = set(cr.frame["rssd_id"]), set(ub.frame["rssd_id"])
    if a != b:
        raise ValueError(
            f"Call Report and UBPR cover different banks: {len(a - b)} only in the Call "
            f"Report (e.g. {sorted(a - b)[:5]}), {len(b - a)} only in the UBPR "
            f"(e.g. {sorted(b - a)[:5]})"
        )
    bank = cr.frame.merge(ub.frame, on=["rssd_id", "report_date"], how="inner", validate="1:1")
    bank = bank[list(BANK_QUARTER_COLUMNS)].sort_values("rssd_id", ignore_index=True)
    validate_bank_quarters(bank)
    return bank


@dataclass
class QuarterLoad:
    report_date: pd.Timestamp
    bank_quarters: pd.DataFrame
    tccp_products: pd.DataFrame
    holding_companies: pd.DataFrame  # bank rows with hc_* columns (see attach_holding_company)
    call_report: call_report.CallReportLoad
    ubpr: ubpr.UbprLoad
    tccp: tccp.TccpLoad
    y9c: y9c.Y9cLoad
    manifest: RunManifest


def load_quarter(report_date: object, cache: Cache, policy: RefreshPolicy) -> QuarterLoad:
    """Load one report date from the cache (fetching what the policy allows). Y-9C and
    the NIC relationship file must already be in the cache (``Cache.import_manual``)."""
    date = parse_report_date(report_date)
    manifest = RunManifest()
    cr, _ = call_report.load_call_report(date, cache, policy, manifest)
    ub, _ = ubpr.load_ubpr(date, cache, policy, manifest)
    bank = assemble_bank_quarters(cr, ub)

    tc, _ = tccp.load_tccp(date, cache, policy, manifest)
    validate_tccp_products(tc.frame)

    yv = cache.get(y9c.SOURCE_NAME, date, None, policy, manifest)
    hc = y9c.parse_y9c(yv.path)
    if hc.report_date != date:
        raise ValueError(f"cached FR Y-9C is for {hc.report_date.date()}, not {date.date()}")
    rv = cache.get(y9c.SOURCE_RELATIONSHIPS, date, None, policy, manifest)
    rel = y9c.parse_relationships(rv.path)
    lookup = holding_company_lookup(bank["rssd_id"], rel, set(hc.frame["rssd_id"]), date)
    joined = attach_holding_company(bank, lookup, hc.frame.drop(columns="report_date"))
    check_consolidation(joined, bank)
    return QuarterLoad(date, bank, tc.frame, joined, cr, ub, tc, hc, manifest)


# A holding company's consolidated total assets can sit slightly below its bank's after
# intercompany eliminations (at 2025-12-31, nine matched holding companies are smaller by at
# most 0.4%). One far smaller cannot be consolidating the bank, so its figures were not
# earned by the bank.
CONSOLIDATION_TOLERANCE = 0.95


def check_consolidation(joined: pd.DataFrame, bank: pd.DataFrame) -> None:
    """Raise if a matched holding company is too small to consolidate its bank."""
    m = joined.merge(bank[["rssd_id", "cr_total_assets"]], on="rssd_id")
    m = m[m["hc_rssd_id"].notna()]
    hc_assets = m["hc_total_assets"].astype("float64")
    too_small = hc_assets < CONSOLIDATION_TOLERANCE * m["cr_total_assets"].astype("float64")
    if too_small.any():
        pairs = list(zip(m.loc[too_small, "rssd_id"], m.loc[too_small, "hc_rssd_id"], strict=True))
        raise ValueError(f"holding companies too small to consolidate their bank: {pairs[:10]}")
