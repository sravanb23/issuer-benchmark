"""Validate peer groups against the UBPR's published peer group assignments.

UBPR peer groups (UBPR User's Guide, Technical Information, pp. 11-13, version dated
2026-11-18, https://cdr.ffiec.gov/CDRDownload/CDR/UserGuide/v191/Technical%20Information.pdf):

* insured commercial banks, groups 1-8, by RC-K average assets only (1: over $100 billion;
  2: $10-100 billion; 3: $3-10 billion; 4: $1-3 billion; 5: $300 million-$1 billion;
  6: $100-300 million; 7: $50-100 million; 8: under $50 million). In 2026 the groups were
  cut from 17 to 8 and office count and MSA location were removed from the criteria;
* de novo banks, grouped by year of opening (e.g. 2024) for five years;
* savings banks, groups 101-104, by average assets;
* credit card specialty banks, groups 201-203, by average assets, for banks whose card loans
  exceed 50% of total loans and whose loans plus securitized and sold cards exceed 50% of
  total assets;
* bankers' banks, group 301.

Group 401 (code T) appears in the bulk file but is not defined on those pages; its members
are trust companies.

The assignment is published per bank in the CDR UBPR bulk file "Concept Not In
Presentation" as UBPRD164 (ASET_PEER_GRP_CDE: C commercial, S savings, X credit card,
B bankers' bank, N de novo, T trust) and UBPRD186 (the group number). The published group
is the pair, e.g. "C5" or "X201".
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from issuer_benchmark.schema.keys import parse_report_date, parse_rssd
from issuer_benchmark.sources.call_report import MissingFieldError, _read_table

__all__ = [
    "UBPR_PEER_CODES",
    "Validation",
    "adjusted_rand_index",
    "compare_with_ubpr",
    "load_ubpr_peer_groups",
]

UBPR_PEER_CODES = ("UBPRD164", "UBPRD186")
_FILE = "Concept Not In Presentation"


def adjusted_rand_index(a: np.ndarray, b: np.ndarray) -> float:
    """Hubert-Arabie adjusted Rand index between two labelings of the same items."""
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape or a.ndim != 1:
        raise ValueError("labelings must be 1-d and the same length")
    _, ai = np.unique(a, return_inverse=True)
    _, bi = np.unique(b, return_inverse=True)
    table = np.zeros((len(np.unique(ai)), len(np.unique(bi))), dtype=np.int64)
    np.add.at(table, (ai, bi), 1)

    def comb2(x: np.ndarray) -> float:
        x = x.astype(np.float64)
        return float((x * (x - 1) / 2).sum())

    index = comb2(table)
    rows, cols = comb2(table.sum(axis=1)), comb2(table.sum(axis=0))
    total = comb2(np.array([len(a)]))
    expected = rows * cols / total if total else 0.0
    maximum = (rows + cols) / 2
    if maximum == expected:  # both labelings trivial (all one group or all singletons)
        return 1.0
    return (index - expected) / (maximum - expected)


def load_ubpr_peer_groups(path: Path | str, report_date: object) -> pd.Series:
    """Published UBPR peer group per RSSD ID for the date, e.g. 'C5', from the bulk zip."""
    date = parse_report_date(report_date)
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if _FILE in n]
        if not names:
            raise MissingFieldError(f"UBPR zip has no '{_FILE}' file")
        t = _read_table(z, names[0], caption_row=True)
    if len(t) and t.iloc[0]["Reporting Period"].strip() == "":
        t = t.iloc[1:]
    missing = [c for c in UBPR_PEER_CODES if c not in t.columns]
    if missing:
        raise MissingFieldError(f"UBPR file lacks peer group codes {missing}")
    t = t[t["Reporting Period"].map(parse_report_date) == date]
    letter, number = t["UBPRD164"].str.strip(), t["UBPRD186"].str.strip()
    if (letter == "").any() or (number == "").any():
        raise ValueError("a bank has no published UBPR peer group")
    return pd.Series(
        (letter + number).to_numpy(),
        index=parse_rssd(t["ID RSSD"]).to_numpy(),
        name="ubpr_peer_group",
    )


@dataclass(frozen=True)
class Validation:
    ari: float
    compared: int
    clusters_missing_ubpr: int  # clustered banks with no published group (should be 0)
    contingency: pd.DataFrame  # rows: UBPR group, columns: cluster
    splits: pd.DataFrame  # per UBPR group: size, clusters it spans, share in its main cluster
    merges: pd.DataFrame  # per cluster: size, UBPR groups it spans, its main UBPR group


def compare_with_ubpr(assignments: pd.DataFrame, ubpr: pd.Series) -> Validation:
    """ARI and a split/merge view of clusters against published UBPR peer groups."""
    a = assignments.set_index("rssd_id")["cluster"]
    common = a.index.intersection(ubpr.index)
    a, u = a.loc[common], ubpr.loc[common]
    table = pd.crosstab(u.rename("ubpr_peer_group"), a.rename("cluster"))
    splits = pd.DataFrame(
        {
            "size": table.sum(axis=1),
            "clusters_spanned": (table > 0).sum(axis=1),
            "main_cluster": table.idxmax(axis=1),
            "share_in_main_cluster": (table.max(axis=1) / table.sum(axis=1)).round(3),
        }
    )
    merges = pd.DataFrame(
        {
            "size": table.sum(axis=0),
            "ubpr_groups_spanned": (table > 0).sum(axis=0),
            "main_ubpr_group": table.idxmax(axis=0),
            "share_of_main_ubpr_group": (table.max(axis=0) / table.sum(axis=0)).round(3),
        }
    )
    return Validation(
        ari=adjusted_rand_index(a.to_numpy(), u.to_numpy()),
        compared=len(common),
        clusters_missing_ubpr=int(len(assignments) - len(common)),
        contingency=table,
        splits=splits,
        merges=merges,
    )
