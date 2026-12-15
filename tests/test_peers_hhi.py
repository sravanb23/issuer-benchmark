"""M5.1: verified RC-C Part I loan categories and the loan-mix Herfindahl feature."""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest

from issuer_benchmark.peers.features import build_features
from issuer_benchmark.schema.fields import (
    LOAN_CATEGORIES,
    RE_FOREIGN_OFFICES,
    FilingForm,
)
from issuer_benchmark.sources import assemble_bank_quarters
from issuer_benchmark.sources.call_report import (
    MissingFieldError,
    parse_call_report,
    parse_loan_mix,
)
from issuer_benchmark.sources.ubpr import parse_ubpr

CALL = Path(__file__).parent / "fixtures" / "real" / "call_report_sample.zip"
UBPR = Path(__file__).parent / "fixtures" / "real" / "ubpr_sample.zip"
FIRST_FINANCIAL_USA = 526452  # FFIEC 031 filer reporting only the RC-C real-estate total
JPM, SYNCHRONY, BMO_HARRIS_CENTRAL = 852218, 1216022, 3353154


def _rewrite(dst: Path, edit) -> None:  # noqa: ANN001
    with zipfile.ZipFile(CALL) as z, zipfile.ZipFile(dst, "w") as out:
        for n in z.namelist():
            data = z.read(n)
            if "Schedule RCCI " in n:
                data = edit(data.decode("latin-1")).encode("latin-1")
            out.writestr(n, data)


def test_categories_are_declared_for_every_form_with_their_source() -> None:
    ids = [c.identifier for c in LOAN_CATEGORIES]
    assert len(ids) == len(set(ids)) == 16
    for c in LOAN_CATEGORIES:
        assert c.verified_url.startswith("https://") and c.line_item.strip()
        for form in FilingForm:
            codes = c.codes[form]
            if c.identifier == "foreign_governments" and form is not FilingForm.FFIEC_031:
                assert codes == ()  # item 7 exists on the FFIEC 031 only
                continue
            prefix = "RCFD" if form is FilingForm.FFIEC_031 else "RCON"
            assert codes and all(code.startswith(prefix) for code in codes), (c.identifier, form)
        if c.identifier.startswith("re_"):
            assert c.codes_031_total_only and all(
                code.startswith("RCON") for code in c.codes_031_total_only
            )


def test_categories_partition_total_loans_for_every_sample_filer() -> None:
    mix = parse_loan_mix(CALL)
    call = parse_call_report(CALL).frame.set_index("rssd_id")
    assert list(mix.columns) == [c.identifier for c in LOAN_CATEGORIES] + [RE_FOREIGN_OFFICES]
    assert (mix >= 0).all().all()
    # parse_loan_mix enforces sum(categories) - unearned income (RC-C 11) == total loans for
    # every filer (it raises otherwise; see the next test). Gross need not exceed net: RC-C 11
    # is negative where deferred costs exceed unearned fees (Citibank NA at 2025-12-31).
    assert mix.loc[SYNCHRONY, "credit_card"] == call.at[SYNCHRONY, "cr_card_loans"]
    assert mix.loc[JPM, "credit_card"] == call.at[JPM, "cr_card_loans"]  # 031 consolidated
    # The total-only 031 filer: real estate is split with its domestic sub-items.
    assert mix.loc[FIRST_FINANCIAL_USA, "credit_card"] > 0


def test_a_missing_category_code_fails_loudly_naming_the_category(tmp_path: Path) -> None:
    def drop(text: str) -> str:
        recs = text.split("\r\n")
        i = [c.strip().strip('"') for c in recs[0].split("\t")].index("RCON1766")
        return "\r\n".join(
            "\t".join(c for j, c in enumerate(r.split("\t")) if j != i) for r in recs
        )

    bad = tmp_path / "call.zip"
    _rewrite(bad, drop)
    with pytest.raises(MissingFieldError, match="commercial_industrial"):
        parse_loan_mix(bad)


def test_a_filer_that_breaks_the_partition_is_rejected(tmp_path: Path) -> None:
    def inflate(text: str) -> str:
        recs = text.split("\r\n")
        head = [c.strip().strip('"') for c in recs[0].split("\t")]
        i = head.index("RCONB538")
        for k, r in enumerate(recs):
            cells = r.split("\t")
            if cells[0].strip('"') == str(BMO_HARRIS_CENTRAL):  # an FFIEC 041 filer
                cells[i] = str(int(cells[i] or 0) + 5)
                recs[k] = "\t".join(cells)
        return "\r\n".join(recs)

    bad = tmp_path / "call.zip"
    _rewrite(bad, inflate)
    with pytest.raises(ValueError, match="do not partition total loans"):
        parse_loan_mix(bad)


def test_loan_mix_hhi_feature() -> None:
    bank = assemble_bank_quarters(parse_call_report(CALL), parse_ubpr(UBPR, "2025-12-31"))
    mix = parse_loan_mix(CALL)
    four = build_features(bank)
    five = build_features(bank, loan_mix=mix)
    assert list(five.features.columns) == [*four.features.columns, "loan_mix_hhi"]
    assert five.features.index.equals(four.features.index)  # same banks in both
    hhi = five.features["loan_mix_hhi"]
    assert ((hhi > 1 / 17 - 1e-12) & (hhi <= 1 + 1e-12)).all()
    shares = mix.loc[SYNCHRONY] / mix.loc[SYNCHRONY].sum()
    assert hhi[SYNCHRONY] == pytest.approx(float((shares**2).sum()))
    assert hhi[SYNCHRONY] > hhi[JPM]  # a card monoline is more concentrated than JPMorgan


def test_a_bank_without_loans_is_excluded_not_given_an_hhi() -> None:
    bank = assemble_bank_quarters(parse_call_report(CALL), parse_ubpr(UBPR, "2025-12-31"))
    mix = parse_loan_mix(CALL).astype("float64")
    victim = int(bank["rssd_id"].iloc[0])
    mix.loc[victim] = 0.0
    fs = build_features(bank, loan_mix=mix)
    assert victim in set(fs.excluded["rssd_id"])
    assert "loan_mix_hhi" in fs.excluded.set_index("rssd_id").at[victim, "missing_features"]
    assert not np.isnan(fs.features.to_numpy()).any()
