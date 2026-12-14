"""Institution identity and reporting periods.

RSSD ID
    The Federal Reserve's identifier for every regulated entity, and the only key this
    project joins on. Never names (they change and collide) and never FDIC certificate
    numbers (holding companies have none). A bank's RSSD is not its holding company's
    RSSD: the bank-to-holding-company relationship is a lookup through the FFIEC National
    Information Center (NIC) relationship file, valid for a date, never an equality.

Report dates
    Every agency source encodes the quarter-end differently (CDR "12312025" in file names
    and "12/31/2025 11:59:59 PM" in UBPR rows, NIC "20251231"). ``parse_report_date``
    accepts each and rejects anything that is not a calendar quarter-end.

Holding-company lookup
    ``holding_company_lookup`` walks each bank's *controlling* parents (NIC ``CTRL_IND``
    = 1) that are in force on the report date and assigns the highest-tier FR Y-9C filer
    in that chain, i.e. the most consolidated U.S. holding company that files the Y-9C
    (under joint control, the highest filer common to every controlling path).
    Every bank gets exactly one outcome (``HcMatch``); nothing is silently dropped.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from enum import Enum
from typing import Any, cast

import numpy as np
import pandas as pd

__all__ = [
    "HcMatch",
    "attach_holding_company",
    "cdr_date_token",
    "holding_company_lookup",
    "nic_date_token",
    "parse_report_date",
    "parse_rssd",
    "previous_june_30",
]

_QUARTER_MONTHS = (3, 6, 9, 12)
_CDR_TOKEN = re.compile(r"^(\d{2})(\d{2})(\d{4})$")  # MMDDYYYY
_NIC_TOKEN = re.compile(r"^(\d{4})(\d{2})(\d{2})$")  # YYYYMMDD
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_SLASHED = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+\d{1,2}:\d{2}:\d{2}\s*[AP]M)?$")


def parse_report_date(value: object) -> pd.Timestamp:
    """Quarter-end ``Timestamp`` from any agency encoding; ValueError otherwise."""
    if isinstance(value, pd.Timestamp | np.datetime64) or hasattr(value, "year"):
        ts = pd.Timestamp(cast(Any, value))
    else:
        text = str(value).strip().strip('"')
        candidates: list[tuple[int, int, int]] = []  # (year, month, day)
        if m := _SLASHED.match(text):
            month, day, year = (int(g) for g in m.groups())
            candidates.append((year, month, day))
        elif m := _ISO.match(text):
            year, month, day = (int(g) for g in m.groups())
            candidates.append((year, month, day))
        elif len(text) == 8 and text.isdigit():
            # YYYYMMDD (NIC) or MMDDYYYY (CDR). They cannot both be valid dates: in
            # MMDDYYYY the 5th-6th digits are the century (19/20), never a month.
            n, c = _NIC_TOKEN.match(text), _CDR_TOKEN.match(text)
            assert n is not None and c is not None
            y, mo, d = (int(g) for g in n.groups())
            candidates.append((y, mo, d))
            mo, d, y = (int(g) for g in c.groups())
            candidates.append((y, mo, d))
        valid = [t for t in candidates if 1 <= t[1] <= 12 and 1 <= t[2] <= 31]
        if len(valid) != 1:
            raise ValueError(f"unrecognised report date {value!r}")
        year, month, day = valid[0]
        ts = pd.Timestamp(year=year, month=month, day=day)
    ts = ts.normalize()
    if ts.month not in _QUARTER_MONTHS or not ts.is_month_end:
        raise ValueError(f"{value!r} is not a calendar quarter-end")
    return ts


def cdr_date_token(date: pd.Timestamp) -> str:
    """'12312025': the CDR bulk-file spelling of a report date."""
    return parse_report_date(date).strftime("%m%d%Y")


def nic_date_token(date: pd.Timestamp) -> str:
    """'20251231': the NIC / FR Y-9C file spelling of a report date."""
    return parse_report_date(date).strftime("%Y%m%d")


def previous_june_30(date: pd.Timestamp) -> pd.Timestamp:
    """June 30 of the previous calendar year: the size-test date for Call Report shifts in
    reporting status (FFIEC 031/041 and 051 General Instructions)."""
    return pd.Timestamp(year=parse_report_date(date).year - 1, month=6, day=30)


def parse_rssd(values: Iterable[object], *, what: str = "RSSD ID") -> pd.Series:
    """int64 RSSD IDs; ValueError naming the offending values if any is blank, non-numeric
    or not positive. Agency files quote some headers and pad some values."""
    s = pd.Series(list(values), dtype="object").map(
        lambda v: v if v is None or (isinstance(v, float) and np.isnan(v)) else str(v).strip()
    )
    s = s.str.strip('"')
    ok = s.notna() & s.str.fullmatch(r"\d+", na=False)
    if not ok.all():
        raise ValueError(f"{what}: {int((~ok).sum())} invalid value(s), e.g. {list(s[~ok][:5])}")
    out = s.astype("int64")
    if (out <= 0).any():
        raise ValueError(f"{what}: RSSD IDs must be positive")
    return out


# ---- bank -> holding company -------------------------------------------------------
class HcMatch(Enum):
    """Outcome of the holding-company lookup for one bank on one report date."""

    MATCHED = "a controlling parent chain reaches an FR Y-9C filer"
    NO_CONTROLLING_PARENT = "no controlling parent in force on the report date"
    PARENT_FILES_NO_Y9C = (
        "controlled, but no holding company in the chain files the FR Y-9C "
        "(below the filing threshold, exempt, or a foreign or non-BHC parent)"
    )


def _active_controlling(relationships: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    """Controlling parent -> offspring edges in force on ``as_of`` (NIC relationships
    columns ``ID_RSSD_PARENT``, ``ID_RSSD_OFFSPRING``, ``CTRL_IND``, ``DT_START``,
    ``DT_END``; dates as YYYYMMDD integers, 99991231 for open-ended)."""
    need = ["ID_RSSD_PARENT", "ID_RSSD_OFFSPRING", "CTRL_IND", "DT_START", "DT_END"]
    missing = [c for c in need if c not in relationships.columns]
    if missing:
        raise KeyError(f"relationships file lacks columns {missing}")
    day = int(as_of.strftime("%Y%m%d"))
    r = relationships
    start = pd.to_numeric(r["DT_START"], errors="raise")
    end = pd.to_numeric(r["DT_END"], errors="raise")
    ctrl = pd.to_numeric(r["CTRL_IND"], errors="raise")
    live = r[(ctrl == 1) & (start <= day) & (end >= day)]
    return pd.DataFrame(
        {
            "parent": parse_rssd(live["ID_RSSD_PARENT"], what="ID_RSSD_PARENT").to_numpy(),
            "child": parse_rssd(live["ID_RSSD_OFFSPRING"], what="ID_RSSD_OFFSPRING").to_numpy(),
        }
    ).drop_duplicates()


def holding_company_lookup(
    banks: Iterable[int],
    relationships: pd.DataFrame,
    y9c_filers: Collection[int],
    as_of: pd.Timestamp,
) -> pd.DataFrame:
    """One row per bank: ``rssd_id``, ``hc_rssd_id`` (Int64, NA unless MATCHED),
    ``hc_match`` (HcMatch name), ``hc_chain_y9c_filers`` (how many Y-9C filers sit
    above the bank; >1 means a mid-tier filer under a top-tier one) and
    ``hc_top_tier_filers`` (>1 means joint control).

    The assigned holding company is the highest-tier Y-9C filer reachable through
    controlling parents in force on ``as_of``. Under joint control (several unrelated
    top-tier filers, e.g. two investment vehicles that each control one operating holding
    company) it is the highest filer that lies on every controlling path; if no filer
    does, the lookup raises rather than choosing one.
    """
    as_of = parse_report_date(as_of)
    edges = _active_controlling(relationships, as_of)
    parents: dict[int, list[int]] = {}
    for p, c in zip(edges["parent"].tolist(), edges["child"].tolist(), strict=True):
        parents.setdefault(c, []).append(p)
    filers = {int(x) for x in y9c_filers}

    rows: list[tuple[int, object, str, int, int]] = []
    for bank in (int(b) for b in banks):
        direct = parents.get(bank, [])
        # Breadth-first walk upward, tracking each ancestor's depth from the bank.
        depth: dict[int, int] = {}
        frontier, d = list(direct), 1
        while frontier:
            nxt = []
            for a in frontier:
                if a in depth or a == bank:
                    continue
                depth[a] = d
                nxt.extend(parents.get(a, []))
            frontier, d = nxt, d + 1
        in_chain = [a for a in depth if a in filers]
        if not direct:
            rows.append((bank, pd.NA, HcMatch.NO_CONTROLLING_PARENT.name, 0, 0))
        elif not in_chain:
            rows.append((bank, pd.NA, HcMatch.PARENT_FILES_NO_Y9C.name, 0, 0))
        else:
            # Highest tier = a filer none of whose own ancestors is a filer.
            tops = sorted({a for a in in_chain if not _has_filer_ancestor(a, parents, filers)})
            if len(tops) == 1:
                rows.append((bank, tops[0], HcMatch.MATCHED.name, len(in_chain), 1))
                continue
            # Joint control: several unrelated top-tier filers (e.g. two investment
            # vehicles each holding a minority stake in one operating holding company).
            # Use the highest filer that every one of them controls, i.e. the filer on
            # every controlling path. If there is none, refuse to choose.
            common = [c for c in in_chain if set(tops) <= _ancestors(c, parents)]
            if not common:
                raise ValueError(
                    f"bank {bank}: controlled by {len(tops)} unrelated Y-9C filers {tops} "
                    f"with no common filer below them on {as_of.date()}; refusing to choose"
                )
            best = max(common, key=lambda c: (depth[c], c))
            rows.append((bank, best, HcMatch.MATCHED.name, len(in_chain), len(tops)))
    out = pd.DataFrame(
        rows,
        columns=["rssd_id", "hc_rssd_id", "hc_match", "hc_chain_y9c_filers", "hc_top_tier_filers"],
    )
    out["rssd_id"] = out["rssd_id"].astype("int64")
    out["hc_rssd_id"] = out["hc_rssd_id"].astype("Int64")
    out["hc_chain_y9c_filers"] = out["hc_chain_y9c_filers"].astype("int64")
    out["hc_top_tier_filers"] = out["hc_top_tier_filers"].astype("int64")
    if out["rssd_id"].duplicated().any():
        raise ValueError("duplicate bank RSSD IDs passed to holding_company_lookup")
    return out


def _ancestors(node: int, parents: dict[int, list[int]]) -> set[int]:
    seen: set[int] = set()
    stack = list(parents.get(node, []))
    while stack:
        a = stack.pop()
        if a not in seen:
            seen.add(a)
            stack.extend(parents.get(a, []))
    return seen


def _has_filer_ancestor(node: int, parents: dict[int, list[int]], filers: set[int]) -> bool:
    seen: set[int] = set()
    stack = list(parents.get(node, []))
    while stack:
        a = stack.pop()
        if a in seen:
            continue
        seen.add(a)
        if a in filers:
            return True
        stack.extend(parents.get(a, []))
    return False


def attach_holding_company(
    banks: pd.DataFrame, lookup: pd.DataFrame, holding_companies: pd.DataFrame
) -> pd.DataFrame:
    """Return ``banks[['rssd_id', 'report_date']]`` with the lookup's columns and every
    column of ``holding_companies`` (prefixed ``hc_``) attached by RSSD.

    A bank gains holding-company figures only through its own lookup row, and only when
    that row is MATCHED to an RSSD that is in ``holding_companies``. Row count and order
    are preserved; a bank is never matched to itself. Anything else raises.
    """
    if lookup["rssd_id"].duplicated().any():
        raise ValueError("lookup has duplicate rssd_id")
    if holding_companies["rssd_id"].duplicated().any():
        raise ValueError("holding_companies has duplicate rssd_id")
    hc = holding_companies.rename(columns=lambda c: c if c == "rssd_id" else f"hc_{c}")
    hc = hc.rename(columns={"rssd_id": "hc_rssd_id"})
    hc["hc_rssd_id"] = hc["hc_rssd_id"].astype("Int64")
    out = banks[["rssd_id", "report_date"]].merge(
        lookup, on="rssd_id", how="left", validate="many_to_one"
    )
    if out["hc_match"].isna().any():
        raise ValueError(f"{int(out['hc_match'].isna().sum())} bank rows have no lookup row")
    out = out.merge(hc, on="hc_rssd_id", how="left", validate="many_to_one")
    matched = out["hc_match"] == HcMatch.MATCHED.name
    unknown_hc = matched & ~out["hc_rssd_id"].isin(hc["hc_rssd_id"])
    if unknown_hc.any():
        raise ValueError(f"{int(unknown_hc.sum())} matched banks point at a non-filer")
    hc_cols = [c for c in hc.columns if c != "hc_rssd_id"]
    if out.loc[~matched, hc_cols].notna().any().any():
        raise AssertionError("an unmatched bank gained holding-company figures")
    if (out["hc_rssd_id"] == out["rssd_id"]).fillna(False).any():
        raise AssertionError("a bank was matched to itself")
    if len(out) != len(banks):
        raise AssertionError("the join changed the number of bank rows")
    return out
