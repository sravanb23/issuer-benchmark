"""FFIEC Call Report (FFIEC 031, 041 and 051) from the CDR bulk download.

Source file
    "Call Reports -- Single Period", tab-delimited, from
    https://cdr.ffiec.gov/public/PWS/DownloadBulkData.aspx: one zip per report date
    holding the Panel of Reporters (POR) and one text file per schedule (large schedules
    split "(1 of 2)" ...). Every schedule file has a header row of MDRM codes (the first,
    "IDRSSD", quoted), a second row of captions, then one row per filer; values are whole
    USD thousands, blank when not reported.

What the parser guarantees
    * Every Call Report field the dictionary declares is located, in the schedule the
      dictionary names, for every form it exists on. Otherwise ``MissingFieldError``
      names the field and the code. A declared column never silently becomes nulls.
    * Each filer's value comes from its own form's code: RCFD (consolidated) or RCFN
      (foreign offices) on the FFIEC 031, RCON on the 041 and 051, RIAD on all. A field
      that does not exist on a filer's form is null.
    * Two source behaviours are resolved explicitly, and counted in the load report:
      - FFIEC 031 foreign-office items (RCFN) are left blank by 031 filers that have no
        foreign offices (banks filing the 031 because of size, e.g. >= $100 billion).
        Such a blank is a structural zero, the same fact the dictionary already declares
        for 041 and 051 filers (``zero_where_not_on_form``). It is converted to 0 only
        when the filer's own report shows no foreign-office loans (RCFD2122 == RCON2122)
        and no foreign-office deposits (RCFN2200 blank or 0). Any blank that is not so
        corroborated raises.
      - The CDR writes 0 into RI-E item 1 lines a 051 filer did not itemize. The value is
        kept as stored; the dictionary declares 0 a missing sentinel for that field, so
        the compute layer never treats it as a disclosed amount.
"""

from __future__ import annotations

import http.cookiejar
import re
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path

import numpy as np
import pandas as pd

from issuer_benchmark.schema.fields import FIELDS, FilingForm, Source, SourceField
from issuer_benchmark.schema.keys import cdr_date_token, parse_report_date, parse_rssd
from issuer_benchmark.schema.panel import BANK_ID_COLUMNS
from issuer_benchmark.sources.base import (
    Cache,
    Fetcher,
    FetchResult,
    RefreshPolicy,
    RunManifest,
    Vintage,
)
from issuer_benchmark.sources.exclusions import Exclusion

__all__ = [
    "CALL_REPORT_FIELDS",
    "CDR_BULK_URL",
    "CallReportLoad",
    "CdrBulkClient",
    "CountCheck",
    "MissingFieldError",
    "PUBLISHED_COUNTS",
    "PublishedCount",
    "check_institution_count",
    "SOURCE_NAME",
    "call_report_fetcher",
    "code_for",
    "load_call_report",
    "parse_call_report",
]

SOURCE_NAME = "call_report"
CDR_BULK_URL = "https://cdr.ffiec.gov/public/PWS/DownloadBulkData.aspx"
CALL_REPORT_FIELDS: tuple[str, ...] = tuple(
    i for i, f in FIELDS.items() if f.source is Source.CALL_REPORT
)
_FORMS = {"031": FilingForm.FFIEC_031, "041": FilingForm.FFIEC_041, "051": FilingForm.FFIEC_051}
_PREFIXES = {
    FilingForm.FFIEC_031: ("RCFD", "RCFN", "RCON", "RIAD"),
    FilingForm.FFIEC_041: ("RCON", "RIAD"),
    FilingForm.FFIEC_051: ("RCON", "RIAD"),
}
# Columns that corroborate "no foreign offices" for a 031 filer.
_LOANS_CONSOLIDATED, _LOANS_DOMESTIC, _DEPOSITS_FOREIGN = "RCFD2122", "RCON2122", "RCFN2200"
_INTEGER = re.compile(r"^-?\d+$")


class MissingFieldError(KeyError):
    """A declared field could not be located in the source file."""


def code_for(f: SourceField, form: FilingForm) -> str | None:
    """The MDRM column holding ``f`` for a filer of ``form``; None if not on that form."""
    if form not in f.forms:
        return None
    for prefix in _PREFIXES[form]:
        for code in f.codes:
            if code.startswith(prefix):
                return code
    raise MissingFieldError(f"{f.identifier}: no code in {f.codes} is valid on {form.value}")


def _schedule_token(f: SourceField) -> str:
    """'Schedule RC-C Part I' -> 'RCCI', 'Schedule RI Memoranda' -> 'RI' (the CDR file
    naming)."""
    words = f.schedule.removeprefix("Schedule ").split()
    token = words[0].replace("-", "")
    if words[1:3] == ["Part", "I"]:
        token += "I"
    elif words[1:3] == ["Part", "II"]:
        token += "II"
    return token


@dataclass
class CallReportLoad:
    """Parsed Call Report for one report date plus what the parser did to get it."""

    frame: pd.DataFrame  # BANK_ID_COLUMNS + every Call Report field
    report_date: pd.Timestamp
    cdr_as_of: str  # "as of" timestamp in the bulk file's Readme
    filers_by_form: dict[str, int]
    structural_zeros: dict[str, int] = field(default_factory=dict)
    located: dict[str, dict[str, str]] = field(default_factory=dict)  # field -> form -> file
    # Filers whose record fails a data-quality check: dropped from ``frame``, never repaired.
    exclusions: list[Exclusion] = field(default_factory=list)


# ---- parsing ---------------------------------------------------------------------------
def _read_table(z: zipfile.ZipFile, name: str, *, caption_row: bool) -> pd.DataFrame:
    """Records end in CRLF; free-text cells (RI-E, NARR) may contain bare LFs, so a
    generic CSV reader splits them. Split records on CRLF only, cells on tabs, and require
    every record to have the header's cell count."""
    raw = z.read(name).decode("latin-1")
    records = raw.split("\r\n")
    if records and records[-1] == "":
        records.pop()
    cells = [r.split("\t") for r in records]
    header = [c.strip().strip('"') for c in cells[0]]
    body = cells[2:] if caption_row else cells[1:]
    width = len(header)
    ragged = [i for i, r in enumerate(body) if len(r) != width]
    if ragged:
        raise ValueError(f"{name}: {len(ragged)} record(s) do not have {width} cells")
    df = pd.DataFrame(body, columns=header, dtype="str")
    keep = [c for c in header if c]  # trailing tab -> empty last header
    return df[keep]


def _header(z: zipfile.ZipFile, name: str) -> list[str]:
    with z.open(name) as fh:
        first = fh.readline().decode("latin-1").rstrip("\r\n")
    return [c.strip().strip('"') for c in first.split("\t")]


def _schedule_of(name: str) -> str:
    m = re.match(r"FFIEC CDR Call Schedule (\S+) \d{8}", Path(name).name)
    if not m:
        raise ValueError(f"unexpected file in Call Report zip: {name}")
    return m.group(1)


def _integers(values: pd.Series, what: str) -> pd.Series:
    s = values.str.strip()
    blank = s.eq("")
    bad = ~blank & ~s.str.match(_INTEGER)
    if bad.any():
        raise ValueError(f"{what}: non-integer values, e.g. {list(s[bad][:5])}")
    out = pd.Series(pd.NA, index=s.index, dtype="Int64")
    out[~blank] = s[~blank].astype("int64")
    return out


def parse_call_report(path: Path | str) -> CallReportLoad:
    """Parse a CDR "Call Reports -- Single Period" tab-delimited zip."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        por_names = [n for n in names if "Call Bulk POR" in n]
        if len(por_names) != 1:
            raise ValueError(f"expected one Panel of Reporters file, found {por_names}")
        m = re.search(r"(\d{8})\.txt$", por_names[0])
        if not m:
            raise ValueError(f"no report date in {por_names[0]}")
        report_date = parse_report_date(m.group(1))
        readme = next((n for n in names if n.lower() == "readme.txt"), None)
        as_of = ""
        if readme:
            found = re.search(r"as of\s+(\S+)", z.read(readme).decode("latin-1"))
            as_of = found.group(1) if found else ""

        por = _read_table(z, por_names[0], caption_row=False)
        rssd = parse_rssd(por["IDRSSD"], what="POR IDRSSD")
        if rssd.duplicated().any():
            raise ValueError("Panel of Reporters lists an RSSD ID twice")
        form_codes = por["Financial Institution Filing Type"].str.strip()
        unknown = sorted(set(form_codes) - set(_FORMS))
        if unknown:
            raise ValueError(f"unknown filing types in POR: {unknown}")
        base = pd.DataFrame(
            {
                "rssd_id": rssd.to_numpy(),
                "report_date": pd.Series(report_date, index=por.index).astype("datetime64[us]"),
                "institution_name": por["Financial Institution Name"].str.strip().astype("str"),
                "filing_form": form_codes.map(lambda c: _FORMS[c].value).astype("str"),
            }
        )
        forms = form_codes.map(_FORMS)

        # schedule -> files, and the header of each
        files: dict[str, list[str]] = {}
        headers: dict[str, list[str]] = {}
        for n in names:
            if "Call Schedule" in n:
                files.setdefault(_schedule_of(n), []).append(n)
                headers[n] = _header(z, n)

        wanted: dict[str, set[str]] = {}  # file -> codes to read
        located: dict[str, dict[str, str]] = {}
        missing: list[str] = []
        for ident in CALL_REPORT_FIELDS:
            f = FIELDS[ident]
            token = _schedule_token(f)
            for form in f.forms:
                code = code_for(f, form)
                assert code is not None
                hit = [n for n in files.get(token, []) if code in headers[n]]
                if not hit:
                    missing.append(f"{ident} ({code} on {form.value}, schedule {token})")
                    continue
                wanted.setdefault(hit[0], set()).add(code)
                located.setdefault(ident, {})[form.value] = Path(hit[0]).name
        if missing:
            raise MissingFieldError(
                "declared Call Report fields not found in the bulk file: " + "; ".join(missing)
            )
        for extra in (_LOANS_CONSOLIDATED, _LOANS_DOMESTIC):
            wanted.setdefault(next(n for n in files["RCCI"] if extra in headers[n]), set()).add(
                extra
            )
        wanted.setdefault(
            next(n for n in files["RC"] if _DEPOSITS_FOREIGN in headers[n]), set()
        ).add(_DEPOSITS_FOREIGN)

        columns: dict[str, pd.Series] = {}
        for name, codes in wanted.items():
            table = _read_table(z, name, caption_row=True)
            ids = parse_rssd(table["IDRSSD"], what=f"{Path(name).name} IDRSSD")
            if ids.duplicated().any():
                raise ValueError(f"{name}: duplicate IDRSSD")
            if set(ids) != set(rssd):
                raise ValueError(f"{name}: filers differ from the Panel of Reporters")
            table.index = ids.to_numpy()
            for code in codes:
                columns[code] = (
                    _integers(table[code], f"{Path(name).name} {code}")
                    .reindex(rssd.to_numpy())
                    .reset_index(drop=True)
                )

    out = base.copy()
    structural: dict[str, int] = {}
    failed: list[Exclusion] = []  # records that cannot be used, and why
    for ident in CALL_REPORT_FIELDS:
        f = FIELDS[ident]
        col = pd.Series(pd.NA, index=out.index, dtype="Int64")
        for form in f.forms:
            code = code_for(f, form)
            assert code is not None
            rows = (forms == form).to_numpy()
            col[rows] = columns[code][rows]
        if f.zero_where_not_on_form:
            col, zeros, bad = _resolve_foreign_blank(col, forms, columns)
            structural[ident] = zeros
            for i in np.flatnonzero(bad):
                failed.append(
                    _foreign_blank_exclusion(
                        ident, f, base.iloc[int(i)], columns, int(i), report_date
                    )
                )
        out[ident] = col

    excluded = out["rssd_id"].isin({e.rssd_id for e in failed})
    out = out[~excluded].reset_index(drop=True)

    return CallReportLoad(
        frame=out[list(BANK_ID_COLUMNS) + list(CALL_REPORT_FIELDS)],
        report_date=report_date,
        cdr_as_of=as_of,
        filers_by_form={k: int((form_codes == k).sum()) for k in sorted(_FORMS)},
        structural_zeros=structural,
        located=located,
        exclusions=failed,
    )


def _resolve_foreign_blank(
    col: pd.Series, forms: pd.Series, columns: dict[str, pd.Series]
) -> tuple[pd.Series, int, np.ndarray]:
    """Blank foreign-office item on a 031 -> 0, only when the filer shows no foreign
    offices: consolidated loans equal domestic loans and foreign-office deposits are blank
    or 0. A blank on a filer that does not meet that test cannot be resolved; it is returned
    in the mask (third value) so the caller excludes the record. The rule is never loosened
    to fit a record."""
    blank = (forms == FilingForm.FFIEC_031).to_numpy() & col.isna().to_numpy()
    if not blank.any():
        return col, 0, np.zeros(len(col), dtype=bool)
    same_loans = (columns[_LOANS_CONSOLIDATED] == columns[_LOANS_DOMESTIC]).fillna(False)
    dep = columns[_DEPOSITS_FOREIGN]
    no_foreign_deposits = (dep.isna() | (dep == 0)).to_numpy()
    ok = same_loans.to_numpy(dtype=bool) & no_foreign_deposits
    bad = blank & ~ok
    col = col.copy()
    col[blank & ok] = 0
    return col, int((blank & ok).sum()), bad


def _value(columns: dict[str, pd.Series], code: str, i: int) -> int | None:
    v = columns[code].iloc[i]
    return None if pd.isna(v) else int(v)


def _foreign_blank_exclusion(
    ident: str,
    f: SourceField,
    row: pd.Series,
    columns: dict[str, pd.Series],
    i: int,
    report_date: pd.Timestamp,
) -> Exclusion:
    code = code_for(f, FilingForm.FFIEC_031)
    assert code is not None
    return Exclusion(
        rssd_id=int(row["rssd_id"]),
        report_date=report_date.date().isoformat(),
        institution_name=str(row["institution_name"]),
        check="foreign_office_blank",
        reason=(
            f"{ident} ({code}) is blank on FFIEC 031 and the filer does not show zero "
            f"foreign-office activity ({_LOANS_CONSOLIDATED} = {_LOANS_DOMESTIC} and "
            f"{_DEPOSITS_FOREIGN} blank or 0), so the blank cannot be read as 0"
        ),
        failed_values={
            code: None,
            _LOANS_CONSOLIDATED: _value(columns, _LOANS_CONSOLIDATED, i),
            _LOANS_DOMESTIC: _value(columns, _LOANS_DOMESTIC, i),
            _DEPOSITS_FOREIGN: _value(columns, _DEPOSITS_FOREIGN, i),
        },
    )


# ---- download --------------------------------------------------------------------------
class CdrBulkClient:
    """Drives the CDR bulk-download page (an ASP.NET form) the way a browser does:
    choose product, choose period, choose tab-delimited, download. One cookie session per
    client. Network access happens only here, never in parsing or tests."""

    _P = "ctl00$MainContentHolder$"
    USER_AGENT = "issuer-benchmark (python-urllib; public FFIEC bulk data)"

    def __init__(self, url: str = CDR_BULK_URL, timeout: float = 600.0) -> None:
        self.url = url
        self.timeout = timeout
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def _send(self, fields: dict[str, str] | None = None) -> tuple[bytes, dict[str, str]]:
        data = urllib.parse.urlencode(fields).encode() if fields is not None else None
        req = urllib.request.Request(self.url, data=data, headers={"User-Agent": self.USER_AGENT})
        with self._opener.open(req, timeout=self.timeout) as r:
            return r.read(), dict(r.headers.items())

    @staticmethod
    def _hidden(html: str) -> dict[str, str]:
        pairs = re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', html)
        return {n: unescape(v) for n, v in pairs}

    def _options(self, html: str) -> dict[str, str]:
        i = html.find(f'name="{self._P}DatesDropDownList"')
        j = html.find("</select>", i)
        found = re.findall(r'<option(?: selected="selected")? value="([^"]*)">([^<]*)', html[i:j])
        return {label.strip(): value for value, label in found}

    def download(self, product: str, period_label: str) -> FetchResult:
        html = self._send()[0].decode("utf-8")
        form = self._hidden(html) | {
            "__EVENTTARGET": f"{self._P}ListBox1",
            "__EVENTARGUMENT": "",
            f"{self._P}ListBox1": product,
        }
        html = self._send(form)[0].decode("utf-8")
        options = self._options(html)
        if period_label not in options:
            raise LookupError(f"CDR offers no {product} file for {period_label!r}")
        choice = {
            f"{self._P}ListBox1": product,
            f"{self._P}DatesDropDownList": options[period_label],
            f"{self._P}FormatType": "TSVRadioButton",
        }
        html = self._send(
            self._hidden(html)
            | choice
            | {"__EVENTTARGET": f"{self._P}TSVRadioButton", "__EVENTARGUMENT": ""}
        )[0].decode("utf-8")
        body, headers = self._send(
            self._hidden(html)
            | choice
            | {
                "__EVENTTARGET": "",
                "__EVENTARGUMENT": "",
                f"{self._P}TabStrip1$Download_0": "Download",
            }
        )
        disposition = headers.get("Content-Disposition", "")
        m = re.search(r'filename="?([^";]+)', disposition)
        if not m or not body.startswith(b"PK"):
            raise RuntimeError(f"CDR did not return a zip for {product} {period_label}")
        return FetchResult(body, m.group(1).strip(), f"{self.url} [{product} {period_label}]")


def call_report_fetcher(report_date: object, client: CdrBulkClient | None = None) -> Fetcher:
    date = parse_report_date(report_date)

    def fetch() -> FetchResult:
        c = client or CdrBulkClient()
        return c.download("ReportingSeriesSinglePeriod", date.strftime("%m/%d/%Y"))

    return fetch


def load_call_report(
    report_date: object,
    cache: Cache,
    policy: RefreshPolicy,
    manifest: RunManifest | None = None,
) -> tuple[CallReportLoad, Vintage]:
    vintage = cache.get(
        SOURCE_NAME, report_date, call_report_fetcher(report_date), policy, manifest
    )
    load = parse_call_report(vintage.path)
    if load.report_date != parse_report_date(report_date):
        raise ValueError(
            f"cached file is for {load.report_date.date()}, "
            f"not {cdr_date_token(parse_report_date(report_date))}"
        )
    return load, vintage


# ---- reconciliation with the agency's published institution count -------------------------
@dataclass(frozen=True)
class PublishedCount:
    """An agency's own count of reporters for a quarter, and the reporters in it that are
    not Call Report filers (so are absent from the CDR bulk file by construction)."""

    report_date: str
    total: int
    publisher: str
    url: str
    retrieved: str
    not_call_report_filers: frozenset[int]
    why_not_filers: str


# FDIC BankFind Suite financials API, all institutions with REPDTE 20251231 (meta.total),
# retrieved 2026-12-14. The 17 RSSD IDs below are the records in that list that are absent
# from the CDR Call Report bulk file: all 17 are FDIC-insured U.S. branches of foreign
# banks (FDIC class NC / OI), which file the FFIEC 002, not a Call Report.
PUBLISHED_COUNTS: dict[str, PublishedCount] = {
    "2025-12-31": PublishedCount(
        report_date="2025-12-31",
        total=4411,
        publisher="FDIC BankFind Suite (financials, REPDTE 20251231)",
        url="https://api.fdic.gov/banks/financials?filters=REPDTE:20251231",
        retrieved="2026-12-14",
        not_call_report_filers=frozenset(
            {
                3403,
                34014,
                95716,
                217237,
                438818,
                449515,
                727709,
                776006,
                790105,
                887461,
                908508,
                909000,
                958400,
                1218361,
                1358137,
                1751420,
                1820933,
            }
        ),
        why_not_filers="insured U.S. branches of foreign banks (FFIEC 002 filers)",
    )
}


@dataclass(frozen=True)
class CountCheck:
    loaded: int
    published: int
    explained: int  # published reporters known not to file a Call Report
    unexplained: int  # published - explained - loaded; must be 0
    publisher: str

    @property
    def ok(self) -> bool:
        return self.unexplained == 0

    def __str__(self) -> str:
        return (
            f"loaded {self.loaded} Call Report filers; {self.publisher} publishes "
            f"{self.published}, of which {self.explained} file no Call Report; "
            f"unexplained difference {self.unexplained}"
        )


def check_institution_count(rssd_ids: object, report_date: object) -> CountCheck:
    """Reconcile the loaded filer count with the published count for the quarter."""
    key = parse_report_date(report_date).strftime("%Y-%m-%d")
    if key not in PUBLISHED_COUNTS:
        raise LookupError(f"no published institution count recorded for {key}")
    pub = PUBLISHED_COUNTS[key]
    ids = set(parse_rssd(rssd_ids))  # type: ignore[arg-type]
    overlap = ids & pub.not_call_report_filers
    if overlap:
        raise ValueError(f"loaded filers include non-Call-Report reporters {sorted(overlap)}")
    explained = len(pub.not_call_report_filers)
    return CountCheck(
        loaded=len(ids),
        published=pub.total,
        explained=explained,
        unexplained=pub.total - explained - len(ids),
        publisher=pub.publisher,
    )


# ---- RC-C Part I loan mix (M5.1) ---------------------------------------------------------
def parse_loan_mix(path: Path | str) -> pd.DataFrame:
    """Gross loans by RC-C Part I category (schema.fields.LOAN_CATEGORIES), one row per
    filer, USD thousands, indexed by RSSD ID; plus ``re_foreign_offices`` for FFIEC 031
    filers that report only the column A real-estate total.

    Every category code must be present in the file (MissingFieldError names it otherwise),
    and the categories must partition total loans for every filer:
    sum(categories) - unearned income == total loans (RC-C 12). Any filer that breaks the
    identity raises; nothing is reconciled silently.
    """
    from issuer_benchmark.schema.fields import (
        LOAN_CATEGORIES,
        LOAN_TOTAL,
        LOAN_UNEARNED_INCOME,
        RE_FOREIGN_OFFICES,
        RE_TOTAL_031,
    )

    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        por = _read_table(z, next(n for n in names if "Call Bulk POR" in n), caption_row=False)
        rcci = [n for n in names if "Call Schedule RCCI " in n]
        if len(rcci) != 1:
            raise MissingFieldError(f"expected one RC-C Part I file, found {rcci}")
        t = _read_table(z, rcci[0], caption_row=True)
    rssd = parse_rssd(por["IDRSSD"], what="POR IDRSSD")
    forms = por["Financial Institution Filing Type"].str.strip().map(_FORMS).to_numpy()
    t.index = parse_rssd(t["IDRSSD"], what="RCCI IDRSSD").to_numpy()
    t = t.reindex(rssd.to_numpy())

    needed: dict[str, str] = {}
    for cat in LOAN_CATEGORIES:
        for codes in (*cat.codes.values(), cat.codes_031_total_only or ()):
            for code in codes:
                needed[code] = cat.identifier
    for code in (*LOAN_TOTAL.values(), *LOAN_UNEARNED_INCOME.values(), RE_TOTAL_031):
        needed.setdefault(code, "loan totals")
    missing = [f"{cat} ({code})" for code, cat in needed.items() if code not in t.columns]
    if missing:
        raise MissingFieldError("RC-C Part I loan categories not found: " + "; ".join(missing))
    values = {c: _integers(t[c].fillna(""), f"RCCI {c}").fillna(0).astype("int64") for c in needed}

    is031 = forms == FilingForm.FFIEC_031
    total_only = is031 & (t[RE_TOTAL_031].fillna("").str.strip() != "").to_numpy()
    out = pd.DataFrame(index=pd.Index(rssd.to_numpy(), name="rssd_id"))
    domestic_re = np.zeros(len(out), dtype="int64")
    for cat in LOAN_CATEGORIES:
        col = np.zeros(len(out), dtype="int64")
        for form, codes in cat.codes.items():
            rows = forms == form
            if form is FilingForm.FFIEC_031 and cat.codes_031_total_only is not None:
                alt = sum(
                    (values[c].to_numpy() for c in cat.codes_031_total_only),
                    np.zeros(len(out), dtype="int64"),
                )
                domestic_re += np.where(total_only, alt, 0)
                rows_sub = rows & ~total_only
                col[rows_sub] = sum(
                    (values[c].to_numpy() for c in codes), np.zeros(len(out), dtype="int64")
                )[rows_sub]
                col[total_only] = alt[total_only]
            else:
                col[rows] = sum(
                    (values[c].to_numpy() for c in codes), np.zeros(len(out), dtype="int64")
                )[rows]
        out[cat.identifier] = col
    out[RE_FOREIGN_OFFICES] = np.where(total_only, values[RE_TOTAL_031].to_numpy() - domestic_re, 0)

    unearned = np.zeros(len(out), dtype="int64")
    total = np.zeros(len(out), dtype="int64")
    for form in _FORMS.values():
        rows = forms == form
        unearned[rows] = values[LOAN_UNEARNED_INCOME[form]].to_numpy()[rows]
        total[rows] = values[LOAN_TOTAL[form]].to_numpy()[rows]
    gap = out.sum(axis=1).to_numpy() - unearned - total
    if (gap != 0).any() or (out.to_numpy() < 0).any():
        bad = list(out.index[(gap != 0) | (out.to_numpy() < 0).any(axis=1)][:10])
        raise ValueError(f"RC-C categories do not partition total loans for filers {bad}")
    return out
