"""Propose TCCP institution -> RSSD ID candidates, with evidence, for human review.

    python scripts/tccp_crosswalk_candidates.py [--date 2025-12-31] > candidates.csv

Reads cached files only (data/raw): the TCCP release, the Call Report Panel of Reporters
for the same date, and the NIC attribute and relationship files. For every TCCP
institution it lists candidate entities whose normalized legal name equals the TCCP name,
with the facts a reviewer needs: entity type (NIC), NCUA / FDIC identifiers, city and
state, whether the entity files a Call Report, its card loans, and the states the TCCP
products are offered in. Where the TCCP name is a holding company, it also lists the
Call Report banks that company controls on the date.

This script only proposes. data/reference/tccp_crosswalk.csv is the reviewed result;
nothing maps a TCCP name to an RSSD ID unless a row there is confirmed.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import zipfile
from pathlib import Path

import pandas as pd

from issuer_benchmark.schema.keys import _active_controlling, parse_report_date
from issuer_benchmark.sources.base import Cache
from issuer_benchmark.sources.call_report import parse_call_report
from issuer_benchmark.sources.y9c import parse_relationships

_DROP = re.compile(r"\b(THE|INC|N ?A|NATIONAL ASSOCIATION|CO|COMPANY)\b")


def normalize(name: str) -> str:
    s = str(name).upper().replace("&", " AND ").replace("'S", "S")
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\bFEDERAL CREDIT UNION\b", "FCU", s)
    s = re.sub(r"\bCREDIT UNION\b", "CU", s)
    s = re.sub(r"\bFEDERAL SAVINGS BANK\b", "FSB", s)
    s = _DROP.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def _nic_attributes(path: Path) -> pd.DataFrame:
    z = zipfile.ZipFile(path)
    cols = ["#ID_RSSD", "NM_LGL", "ENTITY_TYPE", "CITY", "STATE_ABBR_NM", "ID_NCUA", "ID_FDIC_CERT"]
    a = pd.read_csv(io.StringIO(z.read(z.namelist()[0]).decode("latin-1")), dtype=str, usecols=cols)
    a.columns = [c.lstrip("#") for c in a.columns]
    for c in a.columns:
        a[c] = a[c].str.strip()
    a["key"] = a["NM_LGL"].map(normalize)
    return a.drop_duplicates("ID_RSSD")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date", default="2025-12-31")
    ap.add_argument("--attributes", default="data/raw/manual/CSV_ATTRIBUTES_ACTIVE.zip")
    args = ap.parse_args()
    date = parse_report_date(args.date)
    cache = Cache()

    tccp = pd.read_excel(cache.latest("tccp", date).path, header=None, dtype=object)
    h = int(
        tccp.apply(
            lambda r: r.astype(str).str.strip().eq("Institution Name").any(), axis=1
        ).idxmax()
    )
    tccp.columns = [str(c).strip() for c in tccp.iloc[h]]
    tccp = tccp.iloc[h + 1 :]
    tccp = tccp[tccp["Institution Name"].notna()]
    states = (
        tccp.groupby("Institution Name")["State"]
        .apply(lambda s: "; ".join(sorted({str(x) for x in s.dropna()}))[:60])
        .to_dict()
    )
    products = tccp.groupby("Institution Name").size().to_dict()

    call = parse_call_report(cache.latest("call_report", date).path).frame
    filers = dict(zip(call["rssd_id"].astype(str), call["institution_name"], strict=True))
    cards = dict(zip(call["rssd_id"].astype(str), call["cr_card_loans"], strict=True))
    attrs = _nic_attributes(Path(args.attributes))
    edges = _active_controlling(
        parse_relationships(cache.latest("nic_relationships", date).path), date
    )
    children: dict[str, list[str]] = {}
    for p, c in zip(edges["parent"].astype(str), edges["child"].astype(str), strict=True):
        children.setdefault(p, []).append(c)

    def controlled_banks(rssd: str) -> list[str]:
        out, stack, seen = [], list(children.get(rssd, [])), set()
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            if x in filers:
                out.append(x)
            stack.extend(children.get(x, []))
        return out

    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(
        [
            "tccp_institution_name",
            "tccp_products",
            "tccp_states",
            "candidate_rssd",
            "candidate_legal_name",
            "entity_type",
            "id_ncua",
            "id_fdic_cert",
            "city",
            "state",
            "files_call_report",
            "card_loans_usd_thousands",
            "relation",
        ]
    )
    for name in sorted(products):
        hits = attrs[attrs["key"] == normalize(name)]
        if hits.empty:
            w.writerow(
                [
                    name,
                    products[name],
                    states.get(name, ""),
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "no candidate",
                ]
            )
        for _, a in hits.iterrows():
            r = a["ID_RSSD"]
            w.writerow(
                [
                    name,
                    products[name],
                    states.get(name, ""),
                    r,
                    a["NM_LGL"],
                    a["ENTITY_TYPE"],
                    a["ID_NCUA"],
                    a["ID_FDIC_CERT"],
                    a["CITY"],
                    a["STATE_ABBR_NM"],
                    r in filers,
                    cards.get(r, ""),
                    "name",
                ]
            )
            for b in controlled_banks(r):
                w.writerow(
                    [
                        name,
                        products[name],
                        states.get(name, ""),
                        b,
                        filers[b],
                        "",
                        "",
                        "",
                        "",
                        "",
                        True,
                        cards.get(b, ""),
                        f"bank controlled by {r}",
                    ]
                )


if __name__ == "__main__":
    main()
