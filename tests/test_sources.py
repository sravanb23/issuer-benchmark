"""M4: real loaders. Every test runs on small committed real samples (tests/fixtures/real,
see PROVENANCE.json there) or synthetic inputs. None touches the network (tests/conftest.py
makes any attempt fail)."""

from __future__ import annotations

import dataclasses
import socket
import urllib.request
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from issuer_benchmark.metrics import METRICS
from issuer_benchmark.metrics.compute import compute_metrics
from issuer_benchmark.metrics.disclosure import NullReason
from issuer_benchmark.schema.fields import FIELDS, FilingForm, Source
from issuer_benchmark.schema.keys import (
    HcMatch,
    attach_holding_company,
    cdr_date_token,
    holding_company_lookup,
    nic_date_token,
    parse_report_date,
    parse_rssd,
)
from issuer_benchmark.schema.panel import (
    BANK_QUARTER_COLUMNS,
    PanelValidationError,
    validate_bank_quarters,
    validate_tccp_products,
)
from issuer_benchmark.sources import (
    ExcludedRecordsError,
    assemble_bank_quarters,
    assemble_panel,
    check_consolidation,
    load_quarter,
)
from issuer_benchmark.sources.base import (
    Cache,
    CacheMissError,
    FetchResult,
    RefreshPolicy,
    RunManifest,
    StaleVintageError,
)
from issuer_benchmark.sources.call_report import (
    PUBLISHED_COUNTS,
    CallReportLoad,
    MissingFieldError,
    check_institution_count,
    code_for,
    parse_call_report,
)
from issuer_benchmark.sources.exclusions import MAX_EXCLUSIONS_PER_QUARTER, ExclusionLimitError
from issuer_benchmark.sources.tccp import (
    MAPPED_BASES,
    confirmed_mapping,
    crosswalk_coverage,
    load_crosswalk,
    parse_tccp,
)
from issuer_benchmark.sources.ubpr import parse_ubpr
from issuer_benchmark.sources.y9c import parse_relationships, parse_y9c
from tests.synthetic import generate

REAL = Path(__file__).parent / "fixtures" / "real"
CALL, UBPR, TCCP = (
    REAL / "call_report_sample.zip",
    REAL / "ubpr_sample.zip",
    REAL / "tccp_sample.xlsx",
)
Y9C, RELS = REAL / "y9c_sample.zip", REAL / "nic_relationships_sample.zip"
DATE = pd.Timestamp("2025-12-31")

SYNCHRONY, AMEX, CAPONE, JPM, CITI = 1216022, 1394676, 112837, 852218, 476810
MECHANICS, TERRABANK, FINEMARK, FIRST_HORIZON = 936462, 238737, 3547131, 485559
GRAND_SAVINGS = 732178

# Acceptance 5. Published by the FDIC (BankFind Suite financials API, REPDTE 20251231,
# fields ASSET and LNCRCD, USD thousands, retrieved 2026-12-14): FDIC's own publication of
# the same Call Reports, independent of the CDR bulk file parsed here.
FDIC_PUBLISHED = {
    SYNCHRONY: (112_115_000, 92_579_000),
    AMEX: (211_275_193, 114_111_899),
    CAPONE: (658_464_240, 256_015_215),
    JPM: (3_752_662_000, 215_892_000),
    CITI: (1_836_436_000, 173_188_000),
}


@pytest.fixture(scope="module")
def call():  # noqa: ANN201
    return parse_call_report(CALL)


@pytest.fixture(scope="module")
def bank(call) -> pd.DataFrame:  # noqa: ANN001
    return assemble_bank_quarters(call, parse_ubpr(UBPR, DATE))


def _rewrite_zip(src: Path, dst: Path, member_part: str, edit) -> None:  # noqa: ANN001
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dst, "w") as out:
        for n in z.namelist():
            data = z.read(n)
            if member_part in n:
                data = edit(data.decode("latin-1")).encode("latin-1")
            out.writestr(n, data)


def _drop_column(text: str, code: str) -> str:
    recs = text.split("\r\n")
    i = [c.strip().strip('"') for c in recs[0].split("\t")].index(code)
    return "\r\n".join("\t".join(c for j, c in enumerate(r.split("\t")) if j != i) for r in recs)


# ---- the network ban itself ----------------------------------------------------------------
def test_tests_cannot_reach_the_network() -> None:
    with pytest.raises(RuntimeError, match="network"):
        socket.create_connection(("cdr.ffiec.gov", 443), timeout=1)
    with pytest.raises(RuntimeError, match="network"):
        urllib.request.urlopen("https://www.ffiec.gov/", timeout=1)


# ---- acceptance 1 and 7: real data through the unchanged M3 pipeline -------------------------
def test_real_sample_flows_through_the_m3_pipeline(bank: pd.DataFrame) -> None:
    tccp = parse_tccp(TCCP).frame
    validate_tccp_products(tccp)
    results = compute_metrics(bank, tccp, tccp_rssd=confirmed_mapping(load_crosswalk())).frame
    assert set(results["metric"]) == set(METRICS) and len(METRICS) == 22
    assert (results.groupby("metric").size() == len(bank)).all()


def test_synthetic_and_real_panels_pass_the_same_validation(bank: pd.DataFrame) -> None:
    synthetic, _ = generate(1)
    for frame in (bank, synthetic.bank_quarters):
        validate_bank_quarters(frame)
    for frame in (parse_tccp(TCCP).frame, synthetic.tccp_products):
        validate_tccp_products(frame)
    assert list(bank.columns) == list(synthetic.bank_quarters.columns)
    assert dict(bank.dtypes) == dict(synthetic.bank_quarters.dtypes) | {
        f: bank[f].dtype for f in ("ubpr_net_interest_margin", "ubpr_efficiency_ratio")
    }


# ---- acceptance 4: every declared field is located, or the loader fails naming it -----------
def test_every_declared_call_report_field_is_located_on_every_form(call) -> None:  # noqa: ANN001
    for ident, f in FIELDS.items():
        if f.source is Source.CALL_REPORT:
            assert set(call.located[ident]) == {form.value for form in f.forms}, ident


@pytest.mark.parametrize(
    ("schedule", "code", "field"),
    [
        ("Schedule RIE", "RIADF555", "cr_interchange_fees"),
        ("Schedule RCK", "RCONB561", "cr_avg_card_loans"),
        ("Schedule RC ", "RCFD2170", "cr_total_assets"),
    ],
)
def test_a_missing_call_report_column_fails_loudly_naming_the_field(
    tmp_path: Path, schedule: str, code: str, field: str
) -> None:
    bad = tmp_path / "call.zip"
    _rewrite_zip(CALL, bad, schedule, lambda t: _drop_column(t, code))
    with pytest.raises(MissingFieldError, match=field):
        parse_call_report(bad)


def test_a_missing_ubpr_column_fails_loudly_naming_the_field(tmp_path: Path) -> None:
    bad = tmp_path / "ubpr.zip"
    _rewrite_zip(UBPR, bad, "Noninterest Income", lambda t: _drop_column(t, "UBPRE088"))
    with pytest.raises(MissingFieldError, match="ubpr_efficiency_ratio"):
        parse_ubpr(bad, DATE)


def test_a_missing_tccp_column_fails_loudly_naming_it(tmp_path: Path) -> None:
    wb = openpyxl.load_workbook(TCCP)
    ws = wb.active
    for row in ws.iter_rows():
        for cell in row:
            if cell.value == "Purchase APR median":
                cell.value = "Purchase APR mid"
    bad = tmp_path / "t.xlsx"
    wb.save(bad)
    with pytest.raises(MissingFieldError, match="Purchase APR median"):
        parse_tccp(bad)


# ---- parsing rules found in the real files ---------------------------------------------------
def test_each_filer_reads_its_own_forms_code(call) -> None:  # noqa: ANN001
    f = FIELDS["cr_total_assets"]
    assert code_for(f, FilingForm.FFIEC_031) == "RCFD2170"
    assert code_for(f, FilingForm.FFIEC_041) == code_for(f, FilingForm.FFIEC_051) == "RCON2170"
    assert code_for(FIELDS["cr_deposits_foreign"], FilingForm.FFIEC_051) is None
    forms = call.frame.set_index("rssd_id")["filing_form"]
    assert forms[SYNCHRONY] == "FFIEC 031" and forms[TERRABANK] == "FFIEC 051"
    assert call.filers_by_form == {"031": 7, "041": 6, "051": 5}


def test_spot_check_against_fdic_published_figures(call) -> None:  # noqa: ANN001
    """Acceptance 5: total assets and credit card loans for five large card issuers."""
    f = call.frame.set_index("rssd_id")
    for rssd, (assets, cards) in FDIC_PUBLISHED.items():
        assert int(f.at[rssd, "cr_total_assets"]) == assets, rssd
        assert int(f.at[rssd, "cr_card_loans"]) == cards, rssd


def test_free_text_with_bare_line_feeds_does_not_split_records(call) -> None:  # noqa: ANN001
    with zipfile.ZipFile(CALL) as z:
        rie = next(n for n in z.namelist() if "Schedule RIE" in n)
        text = z.read(rie).decode("latin-1")
    assert any("\n" in rec for rec in text.split("\r\n")), "sample must carry an embedded LF"
    assert len(call.frame) == 18


def test_blank_foreign_office_items_on_the_031_become_zero_only_with_evidence(
    call,
    tmp_path: Path,  # noqa: ANN001
) -> None:
    f = call.frame.set_index("rssd_id")
    assert f.at[SYNCHRONY, "cr_deposits_foreign"] == 0  # blank in the file
    assert f.at[AMEX, "cr_avg_ib_deposits_foreign"] == 0  # blank in the file
    assert f.at[JPM, "cr_deposits_foreign"] > 0  # has foreign offices
    assert call.structural_zeros == {"cr_deposits_foreign": 2, "cr_avg_ib_deposits_foreign": 3}
    assert f.loc[f["filing_form"] != "FFIEC 031", "cr_deposits_foreign"].isna().all()

    def foreign_loans(text: str) -> str:  # Synchrony now shows foreign-office loans
        recs = text.split("\r\n")
        head = [c.strip().strip('"') for c in recs[0].split("\t")]
        i = head.index("RCFD2122")
        for k, r in enumerate(recs):
            cells = r.split("\t")
            if cells[0].strip('"') == str(SYNCHRONY):
                cells[i] = str(int(cells[i]) + 1000)
                recs[k] = "\t".join(cells)
        return "\r\n".join(recs)

    bad = tmp_path / "call.zip"
    _rewrite_zip(CALL, bad, "Schedule RCCI", foreign_loans)
    # The blank cannot be read as 0, so the record is excluded, never guessed at.
    load = parse_call_report(bad)
    assert SYNCHRONY not in set(load.frame["rssd_id"])
    assert {e.rssd_id for e in load.exclusions} == {SYNCHRONY}
    e = load.exclusions[0]
    assert e.check == "foreign_office_blank" and e.report_date == "2025-12-31"
    assert e.failed_values["RCFD2122"] == e.failed_values["RCON2122"] + 1000
    # The panel keeps the quarter without Synchrony, and hands the exclusion on.
    panel = assemble_panel(load, parse_ubpr(UBPR, DATE))
    assert SYNCHRONY not in set(panel.frame["rssd_id"])
    assert panel.exclusions == load.exclusions  # one row per failing field, both fields here
    assert {x.reason.split()[0] for x in panel.exclusions} == {
        "cr_deposits_foreign",
        "cr_avg_ib_deposits_foreign",
    }
    # The old entry point refuses to drop a bank silently.
    with pytest.raises(ExcludedRecordsError, match=str(SYNCHRONY)):
        assemble_bank_quarters(load, parse_ubpr(UBPR, DATE))


def test_a_value_check_failure_excludes_that_bank_quarter_and_keeps_the_quarter(
    call: CallReportLoad,
) -> None:
    ub = parse_ubpr(UBPR, DATE)
    f = call.frame.copy()
    f["cr_allowance_loans_leases"] = f["cr_allowance_loans_leases"].astype("Int64")
    f.loc[f["rssd_id"] == MECHANICS, "cr_allowance_loans_leases"] = -7427
    broken = dataclasses.replace(call, frame=f)
    with pytest.raises(PanelValidationError, match="negative values"):
        validate_bank_quarters(  # the validator itself is unchanged and still refuses it
            broken.frame.merge(ub.frame, on=["rssd_id", "report_date"])[list(BANK_QUARTER_COLUMNS)]
        )
    panel = assemble_panel(broken, ub)
    assert len(panel.frame) == len(call.frame) - 1
    assert MECHANICS not in set(panel.frame["rssd_id"])
    (e,) = panel.exclusions
    assert (e.rssd_id, e.check) == (MECHANICS, "negative_value")
    assert e.failed_values == {"cr_allowance_loans_leases": -7427.0}


def test_too_many_exclusions_fail_the_quarter(call: CallReportLoad) -> None:
    ub = parse_ubpr(UBPR, DATE)
    f = call.frame.copy()
    victims = list(f["rssd_id"][: MAX_EXCLUSIONS_PER_QUARTER + 1])
    f["cr_allowance_loans_leases"] = f["cr_allowance_loans_leases"].astype("Int64")
    f.loc[f["rssd_id"].isin(victims), "cr_allowance_loans_leases"] = -1
    with pytest.raises(ExclusionLimitError, match="parser or a field"):
        assemble_panel(dataclasses.replace(call, frame=f), ub)


def test_a_stored_zero_interchange_is_never_a_disclosed_amount(bank: pd.DataFrame) -> None:
    raw = bank.set_index("rssd_id")
    r = compute_metrics(bank).for_metric("interchange_yield").set_index("rssd_id")
    # JPMorgan Chase Bank stores 0 in F555 on a $216 billion card book: eligible, so the 0 is
    # read as 'not itemized' (THRESHOLD_GATED), never as a 0% yield.
    assert raw.at[JPM, "cr_interchange_fees"] == 0
    assert pd.isna(r.at[JPM, "value"])
    assert r.at[JPM, "null_reason"] == NullReason.THRESHOLD_GATED.name
    # TerraBank's 0 is the CDR's 051 zero-fill; its token card book is below the floor.
    assert raw.at[TERRABANK, "cr_interchange_fees"] == 0
    assert r.at[TERRABANK, "null_reason"] == NullReason.NOT_APPLICABLE.name
    assert r.at[FINEMARK, "null_reason"] == NullReason.NOT_APPLICABLE.name  # no card loans
    # First Horizon discloses interchange, but its card book is 0.1% of loans: below floor.
    assert pd.notna(raw.at[FIRST_HORIZON, "cr_interchange_fees"])
    assert r.at[FIRST_HORIZON, "null_reason"] == NullReason.NOT_APPLICABLE.name
    assert pd.notna(r.at[CAPONE, "value"]) and pd.notna(r.at[SYNCHRONY, "value"])
    # Negative values stay in: Citibank's is a real reported net loss.
    assert r.at[CITI, "value"] < 0


def test_ubpr_selects_the_quarter_and_keeps_blank_ratios_null() -> None:
    u = parse_ubpr(UBPR, DATE)
    assert len(u.frame) == 18 and (u.frame["report_date"] == DATE).all()
    with zipfile.ZipFile(UBPR) as z:
        periods = {
            r.split("\t")[0]
            for n in z.namelist()
            if n.endswith(".txt") and "Ratios" in n
            for r in z.read(n).decode("latin-1").split("\r\n")[3:]
            if r
        }
    assert len(periods) == 4  # the file carries four quarters; one is selected
    eff = u.frame.set_index("rssd_id")["ubpr_efficiency_ratio"]
    assert eff.isna().sum() == 1 and pd.isna(eff[643340])


# ---- TCCP: undocumented encodings are checked, not assumed ------------------------------------
def test_tccp_sample_keeps_every_row_and_scrubs_nothing_at_load() -> None:
    t = parse_tccp(TCCP)
    assert t.products == 15
    assert t.duplicate_keys == 5 and t.exact_duplicates == 1  # same-named variants kept
    assert t.sentinel_counts["Purchase APR median"] == 2
    assert (t.frame["tccp_purchase_apr_median"] == 9.99).sum() == 2  # scrubbed later, not here
    assert t.blank_fee_type == 7 and t.frame["tccp_periodic_fee_type"].isna().sum() == 7


def _edit_tccp(tmp_path: Path, column: str, row_pred, value: object) -> Path:  # noqa: ANN001
    wb = openpyxl.load_workbook(TCCP)
    ws = wb.active
    rows = list(ws.iter_rows())
    h = next(i for i, r in enumerate(rows) if any(c.value == "Institution Name" for c in r))
    col = next(c.column - 1 for c in rows[h] if c.value == column)
    names = {c.value: c.column - 1 for c in rows[h] if c.value}
    for r in rows[h + 1 :]:
        if row_pred({k: r[i].value for k, i in names.items()}):
            r[col].value = value
            break
    out = tmp_path / "t.xlsx"
    wb.save(out)
    return out


def test_a_blank_fee_type_beside_a_fee_amount_fails(tmp_path: Path) -> None:
    bad = _edit_tccp(tmp_path, "Monthly Fee", lambda r: r["Periodic Fee Type"] is None, 5)
    with pytest.raises(ValueError, match="blank Periodic Fee Type"):
        parse_tccp(bad)


def test_an_undeclared_apr_sentinel_fails(tmp_path: Path) -> None:
    bad = _edit_tccp(tmp_path, "Purchase APR max", lambda r: r["Purchase APR max"], 99.99)
    with pytest.raises(ValueError, match="not a declared sentinel"):
        parse_tccp(bad)


# ---- acceptance 3: the RSSD join ---------------------------------------------------------------
@pytest.fixture(scope="module")
def lookup(bank: pd.DataFrame) -> pd.DataFrame:
    y = parse_y9c(Y9C)
    return holding_company_lookup(
        bank["rssd_id"], parse_relationships(RELS), set(y.frame["rssd_id"]), DATE
    )


def test_y9c_filers_are_the_rows_reporting_y9c_total_assets() -> None:
    y = parse_y9c(Y9C)
    assert y.rows_in_file > y.y9c_filers  # the file also carries FR Y-9SP filers
    assert y.frame["total_assets"].notna().all()


def test_lookup_outcomes_on_real_relationships(lookup: pd.DataFrame) -> None:
    lk = lookup.set_index("rssd_id")
    assert lk.at[SYNCHRONY, "hc_rssd_id"] == 4504654  # Synchrony Financial
    assert lk.at[CAPONE, "hc_rssd_id"] == 2277860  # Capital One Financial Corp
    # Mechanics Bancorp is controlled jointly by two Y-9C filers (investment vehicles);
    # the bank is assigned its nearest filer, not either vehicle.
    assert lk.at[MECHANICS, "hc_rssd_id"] == 3843507 and lk.at[MECHANICS, "hc_top_tier_filers"] == 2
    assert lk.at[TERRABANK, "hc_match"] == HcMatch.NO_CONTROLLING_PARENT.name
    assert lk.at[GRAND_SAVINGS, "hc_match"] == HcMatch.PARENT_FILES_NO_Y9C.name
    assert (lk.index != lk["hc_rssd_id"]).all()  # a bank is never its own holding company


def test_no_bank_gains_a_holding_company_figure_it_did_not_earn(
    bank: pd.DataFrame, lookup: pd.DataFrame
) -> None:
    hcs = parse_y9c(Y9C).frame.drop(columns="report_date")
    joined = attach_holding_company(bank, lookup, hcs)
    assert len(joined) == len(bank)
    matched = joined["hc_match"] == HcMatch.MATCHED.name
    assert joined.loc[~matched, ["hc_rssd_id", "hc_name", "hc_total_assets"]].isna().all().all()
    assert joined.loc[matched, "hc_total_assets"].notna().all()
    # A name or equality join would be wrong: bank and holding company RSSDs never coincide.
    assert not (joined["rssd_id"] == joined["hc_rssd_id"]).fillna(False).any()
    # Forged lookup rows that point an unmatched bank at a filer are rejected.
    forged = lookup.copy()
    forged.loc[forged["rssd_id"] == TERRABANK, "hc_rssd_id"] = 4504654
    with pytest.raises(AssertionError, match="unmatched bank gained"):
        attach_holding_company(bank, forged, hcs)


def test_a_holding_company_too_small_to_consolidate_its_bank_is_rejected(
    bank: pd.DataFrame, lookup: pd.DataFrame
) -> None:
    hcs = parse_y9c(Y9C).frame.drop(columns="report_date")
    joined = attach_holding_company(bank, lookup, hcs)
    check_consolidation(joined, bank)  # the real sample is consistent
    shrunk = hcs.copy()
    shrunk.loc[shrunk["rssd_id"] == 4504654, "total_assets"] = 2_000_000  # Synchrony Fin.
    with pytest.raises(ValueError, match="too small to consolidate"):
        check_consolidation(attach_holding_company(bank, lookup, shrunk), bank)


def _rel(parent: int, child: int, start: int, end: int = 99991231) -> dict[str, object]:
    return {
        "ID_RSSD_PARENT": parent,
        "ID_RSSD_OFFSPRING": child,
        "CTRL_IND": 1,
        "DT_START": start,
        "DT_END": end,
    }


def test_lookup_uses_only_relationships_in_force_on_the_date() -> None:
    rel = pd.DataFrame([_rel(10, 1, 20200101, 20241231), _rel(20, 1, 20250101)])
    early = holding_company_lookup([1], rel, {10, 20}, pd.Timestamp("2024-06-30"))
    late = holding_company_lookup([1], rel, {10, 20}, DATE)
    assert early.at[0, "hc_rssd_id"] == 10 and late.at[0, "hc_rssd_id"] == 20


def test_a_bank_is_assigned_its_nearest_filer_not_a_higher_tier_one() -> None:
    """A higher-tier filer need not consolidate the bank (Lauritzen Corporation's Y-9C is
    smaller than First National of Nebraska's), so the nearest filer is used."""
    rel = pd.DataFrame([_rel(10, 1, 20200101), _rel(30, 10, 20200101)])
    lk = holding_company_lookup([1], rel, {10, 30}, DATE)
    assert lk.at[0, "hc_rssd_id"] == 10 and lk.at[0, "hc_chain_y9c_filers"] == 2


def test_two_equally_near_filers_refuse_to_choose() -> None:
    rel = pd.DataFrame([_rel(10, 1, 20200101), _rel(20, 1, 20200101)])
    with pytest.raises(ValueError, match="refusing to choose"):
        holding_company_lookup([1], rel, {10, 20}, DATE)


# ---- acceptance 2: counts reconcile with the agency's published figure ------------------------
def test_institution_count_reconciles_with_the_published_count() -> None:
    pub = PUBLISHED_COUNTS["2025-12-31"]
    assert pub.total == 4411 and len(pub.not_call_report_filers) == 17
    loaded = [i for i in range(1, 10_000) if i not in pub.not_call_report_filers][:4394]
    check = check_institution_count(loaded, DATE)
    assert check.ok and check.unexplained == 0
    assert "4411" in str(check) and "17 file no Call Report" in str(check)
    assert check_institution_count(loaded[:-1], DATE).unexplained == 1
    with pytest.raises(ValueError, match="non-Call-Report"):
        check_institution_count([*loaded[:-1], 3403], DATE)


# ---- keys -------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["12312025", "20251231", "12/31/2025 11:59:59 PM", "2025-12-31"])
def test_every_agency_date_encoding_parses_to_the_same_quarter_end(text: str) -> None:
    assert parse_report_date(text) == DATE
    assert cdr_date_token(DATE) == "12312025" and nic_date_token(DATE) == "20251231"


@pytest.mark.parametrize("text", ["20251130", "11302025", "2025-12-30", "Q4 2025"])
def test_non_quarter_end_dates_are_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        parse_report_date(text)


def test_rssd_ids_must_be_positive_integers() -> None:
    assert parse_rssd(['"37"', " 242 "]).tolist() == [37, 242]
    for bad in (["abc"], [""], ["0"], [None]):
        with pytest.raises(ValueError):
            parse_rssd(bad)


# ---- the cache: vintages, explicit staleness ----------------------------------------------
NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)


def _fetcher(payload: bytes, calls: list[int]):  # noqa: ANN202
    def fetch() -> FetchResult:
        calls.append(1)
        return FetchResult(payload, "f.zip", "https://example.invalid/f.zip")

    return fetch


def test_a_fresh_vintage_is_reused_and_recorded(tmp_path: Path) -> None:
    cache, calls, m = Cache(tmp_path), [], RunManifest()
    first = cache.get("call_report", DATE, _fetcher(b"v1", calls), RefreshPolicy(), m, now=NOW)
    again = cache.get(
        "call_report", DATE, _fetcher(b"v2", calls), RefreshPolicy(), m, now=NOW + timedelta(days=3)
    )
    assert calls == [1] and again == first and Path(first.path).read_bytes() == b"v1"
    assert [e["stale_when_used"] for e in m.entries] == [False, False]
    assert '"sha256"' in m.to_json() and first.retrieved_at.startswith("2026-12-14T12:00:00")


def test_a_stale_vintage_is_refetched_as_a_new_vintage(tmp_path: Path) -> None:
    cache, calls = Cache(tmp_path), []
    cache.get("ubpr", DATE, _fetcher(b"old", calls), RefreshPolicy(), now=NOW)
    later = NOW + timedelta(days=45)
    new = cache.get("ubpr", DATE, _fetcher(b"amended", calls), RefreshPolicy(), now=later)
    assert calls == [1, 1] and Path(new.path).read_bytes() == b"amended"
    versions = cache.vintages("ubpr", DATE)
    assert len(versions) == 2 and versions[0].sha256 != versions[1].sha256  # both kept


def test_staleness_offline_is_explicit(tmp_path: Path) -> None:
    cache = Cache(tmp_path)
    with pytest.raises(CacheMissError):
        cache.get("tccp", DATE, None, RefreshPolicy.offline(), now=NOW)
    cache.get("tccp", DATE, _fetcher(b"x", []), RefreshPolicy(), now=NOW)
    later = NOW + timedelta(days=31)
    with pytest.raises(StaleVintageError, match="31 days old"):
        cache.get("tccp", DATE, None, RefreshPolicy.offline(), now=later)
    m = RunManifest()
    v = cache.get("tccp", DATE, None, RefreshPolicy.offline(accept_stale=True), m, now=later)
    assert v.is_stale(RefreshPolicy(), later) and m.entries[0]["stale_when_used"] is True


def test_manual_imports_record_origin_and_download_time(tmp_path: Path) -> None:
    cache = Cache(tmp_path / "raw")
    when = datetime(2026, 12, 14, 16, 56, tzinfo=UTC)
    v = cache.import_manual("y9c", DATE, Y9C, retrieved_at=when, origin="NIC, browser")
    assert v.origin == "manual:NIC, browser" and v.retrieved == when
    with pytest.raises(FileExistsError):  # a vintage is never overwritten
        cache.import_manual("y9c", DATE, Y9C, retrieved_at=when, origin="again")


# ---- acceptance 1 on the full quarter, where the raw files are cached locally ---------------
RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
_HAVE_QUARTER = all(
    Cache(RAW).latest(s, DATE) for s in ("call_report", "ubpr", "tccp", "y9c", "nic_relationships")
)


@pytest.mark.skipif(not _HAVE_QUARTER, reason="full 2025-12-31 quarter not cached in data/raw")
def test_full_real_quarter_end_to_end() -> None:
    q = load_quarter(DATE, Cache(RAW), RefreshPolicy.offline(accept_stale=True))
    assert check_institution_count(q.bank_quarters["rssd_id"], DATE).ok
    results = compute_metrics(
        q.bank_quarters, q.tccp_products, tccp_rssd=confirmed_mapping(load_crosswalk())
    ).frame
    assert set(results["metric"]) == set(METRICS)
    matched = q.holding_companies["hc_match"] == HcMatch.MATCHED.name
    assert 300 <= q.y9c.y9c_filers <= 500  # Y-9C filers, not the 1,000-1,500 once expected
    assert matched.sum() < len(q.bank_quarters) / 2  # most banks have no Y-9C parent


# ---- M4.1: validator relaxations, each pinned to the real filing that forced it ----------
# If the validator is ever tightened again, these fail and name the real bank it would
# reject, instead of real filings being silently refused.
EASTERN_MICHIGAN, GRAND_SAVINGS_BANK, BMO_HARRIS_CENTRAL = 643340, 732178, 3353154


def test_validator_accepts_a_blank_ubpr_ratio_as_ffiec_publishes_it(bank: pd.DataFrame) -> None:
    """Eastern Michigan Bank: FFIEC leaves its 2025-12-31 efficiency ratio blank (beside a 0.0
    net interest margin). A required-UBPR rule would reject the real panel."""
    row = bank.set_index("rssd_id").loc[EASTERN_MICHIGAN]
    assert pd.isna(row["ubpr_efficiency_ratio"])
    validate_bank_quarters(bank)


def test_validator_accepts_same_named_tccp_products() -> None:
    """CFPB lists same-named product variants as separate rows (First National Bank of
    Omaha's three 'JAL USA Mastercard' rows) and one exact duplicate (Barclays' 'Wyndham
    Rewards Earner Card'). A uniqueness rule on (institution, product, date) would reject
    the real release."""
    t = parse_tccp(TCCP).frame
    key = ["tccp_institution_name", "tccp_product_name", "tccp_report_date"]
    dupes = t[t.duplicated(key, keep=False)]
    assert set(dupes["tccp_institution_name"]) >= {
        "First National Bank Of Omaha",
        "Barclays Bank Delaware",
    }
    validate_tccp_products(t)


@pytest.mark.parametrize(
    ("rssd", "field"),
    [
        (GRAND_SAVINGS_BANK, "cr_interest_income_card_loans"),  # -17 thousand
        (BMO_HARRIS_CENTRAL, "cr_total_noninterest_expense"),  # -41 thousand
    ],
)
def test_validator_accepts_real_negative_amounts(bank: pd.DataFrame, rssd: int, field: str) -> None:
    """Each was filed negative at 2025-12-31 by one bank (reversals exceeding the year's
    accruals). A non-negativity rule on these fields would reject a real filing."""
    assert bank.set_index("rssd_id").at[rssd, field] < 0
    validate_bank_quarters(bank)


# ---- M4.1: TCCP crosswalk ----------------------------------------------------------------
def test_committed_crosswalk_is_valid_and_covers_every_tccp_institution() -> None:
    cw = load_crosswalk()
    assert len(cw) == 195
    assert set(parse_tccp(TCCP).frame["tccp_institution_name"]) <= set(cw["tccp_institution_name"])
    counts = cw.groupby(["match_basis", "status"]).size().to_dict()
    assert counts[("unmatched_credit_union", "confirmed")] == 152
    assert sum(n for (b, s), n in counts.items() if b in MAPPED_BASES and s == "confirmed") == 42
    assert counts[("name_and_location", "proposed")] == 1  # Century Bank: low confidence


def test_only_confirmed_rows_map_and_unmatched_rows_stay_unmatched() -> None:
    cw = load_crosswalk()
    mapping = confirmed_mapping(cw)
    assert mapping["Synchrony Financial"] == SYNCHRONY  # holding company -> its card bank
    assert mapping["Citizens Bank, National Association"] == 3303298
    assert "Century Bank" not in mapping  # proposed, not confirmed
    assert "Navy Federal Credit Union" not in mapping  # credit union: outside the Call Report
    assert all(cw.set_index("tccp_institution_name").loc[list(mapping), "status"] == "confirmed")


def test_crosswalk_rows_must_carry_evidence_and_confirmation(tmp_path: Path) -> None:
    cw = load_crosswalk()
    for column, value, message in (
        ("evidence", "", "without evidence"),
        ("confirmed_by", "", "without confirmed_by"),
        ("rssd_id", "", "without a numeric rssd_id"),
    ):
        bad = cw.copy()
        bad.loc[bad["tccp_institution_name"] == "Synchrony Financial", column] = value
        path = tmp_path / f"{column}.csv"
        bad.to_csv(path, index=False)
        with pytest.raises(ValueError, match=message):
            load_crosswalk(path)


def test_crosswalk_coverage_is_reported_on_card_loans(bank: pd.DataFrame) -> None:
    cw = load_crosswalk()
    names = parse_tccp(TCCP).frame["tccp_institution_name"]
    cov = crosswalk_coverage(cw, names, bank)
    assert cov.tccp_institutions == names.nunique()
    assert 0 < cov.card_loan_share_confirmed <= 1
    with pytest.raises(KeyError, match="absent from the crosswalk"):
        crosswalk_coverage(cw, ["Not A Surveyed Bank"], bank)
