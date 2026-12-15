"""Rebuild the committed real-data samples from cached raw files (no network).

    python tests/fixtures/real/make_samples.py

Reads the vintages in data/raw (git-ignored) and writes small samples next to this file,
keeping each source's exact format: same file names, delimiters, caption rows, CRLF
record ends, quoting and every column of the schedules used. Only rows are cut down,
to the banks listed in SAMPLE_BANKS (each chosen to exercise one parsing rule) and the
holding companies and relationship rows above them. PROVENANCE.json records which
vintage every sample came from.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import openpyxl
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))

from issuer_benchmark.sources.base import Cache  # noqa: E402

DATE = "2025-12-31"
SAMPLE_BANKS = {
    # FFIEC 031
    1216022: "Synchrony Bank: card specialist; blank RCFN items resolved to structural 0",
    1394676: "American Express NB: RCFN2200 reported 0, RCFN3404 blank",
    112837: "Capital One NA: largest card book; has foreign offices",
    852218: "JPMorgan Chase Bank NA: foreign offices",
    476810: "Citibank NA: negative interchange (net of rewards)",
    3284070: "Ally Bank: blank RCFN items",
    526452: "1st Financial Bank USA: 031 reporting only the RC-C real-estate total (RCFD1410); "
    "card share 37%, outside UBPR's credit card group",
    # FFIEC 041
    485559: "First Horizon Bank: interchange disclosed",
    2736291: "Popular Bank: interchange not itemized (blank) with card balances",
    936462: "Mechanics Bank: jointly controlled holding company",
    643340: "Eastern Michigan Bank: UBPR efficiency ratio blank",
    3353154: "BMO Harris Central NA: negative total noninterest expense",
    460350: "First Security Bank: other borrowed money blank (size test)",
    # FFIEC 051
    238737: "TerraBank NA: interchange stored as 0 (CDR zero-fill); no controlling parent",
    3547131: "FineMark National Bank & Trust: interchange disclosed, no card loans",
    4457536: "Thrivent Bank: other borrowed money blank on the 051",
    732178: "Grand Savings Bank: negative card interest income",
}
CALL_SCHEDULES = ("RC", "RCCI", "RCN", "RCK", "RI", "RIBI", "RIE")
UBPR_FILES = ("Summary Ratios", "Noninterest Income and Expenses", "Concept Not In Presentation")
Y9C_KEEP_COLUMNS = 40  # leading columns of the caret file (identity block and more)


def _records(raw: str) -> list[str]:
    recs = raw.split("\r\n")
    return recs[:-1] if recs and recs[-1] == "" else recs


def _id(record: str) -> str:
    return record.split("\t", 1)[0].strip().strip('"')


def call_sample(src: Path, dst: Path) -> list[int]:
    """Rows of SAMPLE_BANKS plus the first RI-E filer whose free text holds a bare LF."""
    keep = {str(k) for k in SAMPLE_BANKS}
    with zipfile.ZipFile(src) as z:
        rie = next(n for n in z.namelist() if "Schedule RIE " in n)
        for rec in _records(z.read(rie).decode("latin-1"))[2:]:
            if "\n" in rec:
                keep.add(_id(rec))
                break
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
            for n in z.namelist():
                schedule = n.split("Schedule ")[-1].split(" ")[0] if "Schedule" in n else None
                if n == "Readme.txt":
                    out.writestr(n, z.read(n))
                elif "Call Bulk POR" in n or schedule in CALL_SCHEDULES:
                    recs = _records(z.read(n).decode("latin-1"))
                    head = recs[:1] if "POR" in n else recs[:2]
                    body = [r for r in recs[len(head) :] if _id(r) in keep]
                    out.writestr(n, ("\r\n".join(head + body) + "\r\n").encode("latin-1"))
    return sorted(int(k) for k in keep)


def ubpr_sample(src: Path, dst: Path, banks: list[int]) -> None:
    keep = {str(b) for b in banks}
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        for n in z.namelist():
            if n == "Readme.txt":
                out.writestr(n, z.read(n))
            elif any(f"Ratios {f} " in n for f in UBPR_FILES):
                recs = _records(z.read(n).decode("latin-1"))
                body = [r for r in recs[3:] if r.split("\t")[1].strip() in keep]
                out.writestr(n, ("\r\n".join(recs[:3] + body) + "\r\n").encode("latin-1"))


def relationships_sample(src: Path, dst: Path, banks: list[int]) -> set[int]:
    """Every relationship row (any date) on the upward closure of the sample banks."""
    with zipfile.ZipFile(src) as z:
        (name,) = z.namelist()
        text = z.read(name).decode("latin-1")
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    child, parent = df["ID_RSSD_OFFSPRING"].astype(int), df["#ID_RSSD_PARENT"].astype(int)
    closure, frontier = set(banks), set(banks)
    while frontier:
        nxt = set(parent[child.isin(frontier)]) - closure
        closure |= nxt
        frontier = nxt
    lines = text.split("\r\n")
    keep_rows = df.index[child.isin(closure)]
    body = [lines[i + 1] for i in keep_rows]
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr(name, ("\r\n".join([lines[0], *body]) + "\r\n").encode("latin-1"))
    return closure


def y9c_sample(src: Path, dst: Path, entities: set[int]) -> None:
    """Y-9C rows for the entities above the sample banks, plus three FR Y-9SP rows."""
    with zipfile.ZipFile(src) as z:
        (name,) = z.namelist()
        lines = z.read(name).decode("latin-1").splitlines()
    head = lines[0].split("^")
    keep_cols = list(range(Y9C_KEEP_COLUMNS))
    for code in ("RSSD9001", "RSSD9999", "RSSD9017", "BHCK2170"):
        if head.index(code) not in keep_cols:
            keep_cols.append(head.index(code))
    i_assets = head.index("BHCK2170")
    rows, sp = [], 0
    for ln in lines[1:]:
        cells = ln.split("^")
        rssd = int(cells[0])
        is_y9c = cells[i_assets].strip() != ""
        if rssd in entities or (not is_y9c and sp < 3):
            sp += 0 if rssd in entities else 1
            rows.append("^".join(cells[i] for i in keep_cols))
    out_head = "^".join(head[i] for i in keep_cols)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr(name, ("\r\n".join([out_head, *rows]) + "\r\n").encode("latin-1"))


def tccp_sample(src: Path, dst: Path) -> list[int]:
    """Title block, header, and rows chosen to cover every TCCP check."""
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    h = next(i for i, r in enumerate(rows) if r and "Institution Name" in [str(c) for c in r])
    col = {str(c).strip(): i for i, c in enumerate(rows[h]) if c is not None}
    data = rows[h + 1 :]
    picks: list[int] = []

    def add(pred, k):  # noqa: ANN001
        got = [i for i, r in enumerate(data) if r[col["Institution Name"]] and pred(r)]
        picks.extend(i for i in got[:k] if i not in picks)

    add(lambda r: r[col["Purchase APR median"]] == 9.99, 2)  # sentinel
    add(lambda r: str(r[col["Product Name"]]).startswith("JAL USA"), 3)  # duplicate keys
    add(
        lambda r: (
            "Wyndham Rewards Earner" in str(r[col["Product Name"]])
            and str(r[col["Product Name"]]).endswith("  Card")
        ),
        2,
    )  # an exact duplicate pair
    add(lambda r: r[col["Periodic Fee Type"]] in ("Annual",), 3)
    add(lambda r: r[col["Periodic Fee Type"]] == "Annual; Other", 1)
    add(lambda r: r[col["Periodic Fee Type"]] is None, 4)  # blank fee type
    add(lambda r: r[col["Purchase APR Offered?"]] == "No", 1)
    add(lambda r: r[col["Purchase APR median"]] == 0, 1)
    add(lambda r: str(r[col["Institution Name"]]).startswith("Synchrony"), 2)
    out = openpyxl.Workbook()
    o = out.active
    o.title = ws.title
    for r in rows[: h + 1]:
        o.append(list(r))
    for i in sorted(picks):
        o.append(list(data[i]))
    out.save(dst)
    return sorted(picks)


def main() -> None:
    cache = Cache(ROOT / "data" / "raw")
    v = {s: cache.latest(s, DATE) for s in ("call_report", "ubpr", "tccp", "nic_relationships")}
    v["y9c"] = cache.latest("y9c", DATE)
    missing = [k for k, x in v.items() if x is None and k != "y9c"]
    if missing:
        raise SystemExit(f"cache lacks {missing} for {DATE}")
    banks = call_sample(Path(v["call_report"].path), HERE / "call_report_sample.zip")
    ubpr_sample(Path(v["ubpr"].path), HERE / "ubpr_sample.zip", banks)
    closure = relationships_sample(
        Path(v["nic_relationships"].path), HERE / "nic_relationships_sample.zip", banks
    )
    y9c_src = Path(v["y9c"].path) if v["y9c"] else ROOT / "data/raw/manual/BHCF20260630.ZIP"
    y9c_sample(y9c_src, HERE / "y9c_sample.zip", closure)
    tccp_rows = tccp_sample(Path(v["tccp"].path), HERE / "tccp_sample.xlsx")
    prov = {
        "built_from": {k: (x.__dict__ if x else {"path": str(y9c_src)}) for k, x in v.items()},
        "sample_banks": {
            str(k): SAMPLE_BANKS.get(k, "first RI-E filer with a bare LF in text") for k in banks
        },
        "tccp_rows": tccp_rows,
    }
    for x in prov["built_from"].values():
        x.pop("path", None)
    prov["y9c_file"] = y9c_src.name
    (HERE / "PROVENANCE.json").write_text(json.dumps(prov, indent=2) + "\n", encoding="utf-8")
    print("wrote samples for", len(banks), "banks")


if __name__ == "__main__":
    main()
