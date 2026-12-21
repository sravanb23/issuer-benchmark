"""Panel schema and validator.

Two tables reach the pipeline:

``bank_quarters``
    One row per institution (RSSD ID) per quarter-end report date, carrying every
    Call Report and UBPR field declared in ``schema.fields``.
``tccp_products``
    One row per surveyed card product per TCCP report date, carrying every TCCP
    field declared in ``schema.fields``.

The validator checks structure, not economics: exact columns (so nothing else, such
as a generator's ground truth, can leak in), keys, dtypes, form scope, nullability,
sign and a few balance-sheet orderings that every real filing satisfies. Missingness
follows the dictionary: a field absent from a filer's form must be null; a
CONDITIONAL field may be null wherever its rule can apply; every other Call Report
field is required. UBPR ratios may be null: FFIEC leaves a ratio blank when it is
undefined (at 2025-12-31 one bank's efficiency ratio is blank beside a 0.0 margin).
Whether a CONDITIONAL null is *correct* is not judged here. That is disclosure logic,
owned by the compute layer.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from issuer_benchmark.schema.fields import (
    FIELDS,
    FilingForm,
    Source,
    SourceField,
)

__all__ = [
    "BANK_ID_COLUMNS",
    "BANK_QUARTER_COLUMNS",
    "BANK_QUARTER_FIELDS",
    "NEGATIVE_ALLOWED",
    "PanelValidationError",
    "TCCP_COLUMNS",
    "TCCP_FEE_TYPES",
    "YTD_FLOW_FIELDS",
    "row_failures",
    "validate_bank_quarters",
    "validate_tccp_products",
]

BANK_ID_COLUMNS: tuple[str, ...] = ("rssd_id", "report_date", "institution_name", "filing_form")

BANK_QUARTER_FIELDS: tuple[str, ...] = tuple(
    f.identifier for f in FIELDS.values() if f.source in (Source.CALL_REPORT, Source.UBPR)
)
BANK_QUARTER_COLUMNS: tuple[str, ...] = BANK_ID_COLUMNS + BANK_QUARTER_FIELDS
TCCP_COLUMNS: tuple[str, ...] = tuple(
    f.identifier for f in FIELDS.values() if f.source is Source.TCCP
)

# Income-statement items are calendar year-to-date (Schedules RI, RI-B, RI-E).
# The FTE count sits in the RI Memoranda but is a point-in-time headcount.
YTD_FLOW_FIELDS: frozenset[str] = frozenset(
    f.identifier
    for f in FIELDS.values()
    if f.source is Source.CALL_REPORT
    and f.schedule.startswith("Schedule RI")
    and f.identifier != "cr_fte_employees"
)

# Fields whose reported value can legitimately be negative. Everything else that is
# numeric must be >= 0.
NEGATIVE_ALLOWED: frozenset[str] = frozenset(
    {
        "cr_net_interest_income",
        "cr_net_income",
        "cr_provisions_for_credit_losses",
        "cr_other_noninterest_income",
        "cr_total_noninterest_income",
        "cr_interchange_fees",  # RI-E: net losses are reported with a minus sign
        # Observed in real filings at 2025-12-31 (one bank each), i.e. legitimately reported
        # negatives, e.g. reversals exceeding the year's accruals: a $1.0B savings bank with
        # -$17k card interest income and an $8M national bank with -$41k noninterest expense.
        "cr_interest_income_card_loans",
        "cr_total_noninterest_expense",
        "ubpr_net_interest_margin",
        "ubpr_efficiency_ratio",
    }
)

# TCCP "Periodic Fee Type" is a multiple selection, "; "-separated in the release file.
TCCP_FEE_TYPES: frozenset[str] = frozenset({"Annual", "Monthly", "Weekly", "Other"})

_FORM_VALUES = {f.value: f for f in FilingForm}


class PanelValidationError(ValueError):
    """Raised with every problem found, not just the first."""

    def __init__(self, table: str, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{table}: {len(problems)} problem(s):\n  - " + "\n  - ".join(problems))


def _column_problems(df: pd.DataFrame, expected: Iterable[str]) -> list[str]:
    expected = list(expected)
    problems = []
    missing = [c for c in expected if c not in df.columns]
    unexpected = [c for c in df.columns if c not in expected]
    if missing:
        problems.append(f"missing columns: {missing}")
    if unexpected:
        problems.append(f"unexpected columns (not declared in the schema): {unexpected}")
    if df.columns.duplicated().any():
        problems.append("duplicate column names")
    return problems


def _quarter_end_problems(dates: pd.Series, name: str, months: set[int]) -> list[str]:
    if not pd.api.types.is_datetime64_any_dtype(dates):
        return [f"{name} must be a datetime column, got {dates.dtype}"]
    problems = []
    if dates.isna().any():
        problems.append(f"{name} has nulls")
    ok = dates.dt.is_month_end & dates.dt.month.isin(sorted(months))
    if not ok[dates.notna()].all():
        bad = sorted({str(d.date()) for d in dates[dates.notna() & ~ok]})[:5]
        problems.append(f"{name} has dates that are not allowed report dates: {bad}")
    return problems


def _may_be_null(field: SourceField, form: FilingForm) -> bool:
    rule = field.availability_rule
    return rule is not None and form in rule.forms  # some condition applies on this form


def validate_bank_quarters(df: pd.DataFrame) -> None:
    """Raise PanelValidationError unless ``df`` is a valid bank-quarter panel."""
    problems = _column_problems(df, BANK_QUARTER_COLUMNS)
    if problems:
        raise PanelValidationError("bank_quarters", problems)

    if not pd.api.types.is_integer_dtype(df["rssd_id"]) or df["rssd_id"].isna().any():
        problems.append("rssd_id must be a non-null integer column")
    problems += _quarter_end_problems(df["report_date"], "report_date", {3, 6, 9, 12})
    if df[["rssd_id", "report_date"]].duplicated().any():
        problems.append("(rssd_id, report_date) is not unique")
    if df["institution_name"].isna().any():
        problems.append("institution_name has nulls")
    bad_forms = set(df["filing_form"].dropna().unique()) - set(_FORM_VALUES)
    if bad_forms or df["filing_form"].isna().any():
        problems.append(f"filing_form must be one of {sorted(_FORM_VALUES)}; got {bad_forms}")
        raise PanelValidationError("bank_quarters", problems)

    forms = df["filing_form"].map(_FORM_VALUES)
    for ident in BANK_QUARTER_FIELDS:
        field = FIELDS[ident]
        col = df[ident]
        if not pd.api.types.is_numeric_dtype(col):
            problems.append(f"{ident} must be numeric, got {col.dtype}")
            continue
        values = col.astype("float64")
        if not np.isfinite(values.dropna()).all():
            problems.append(f"{ident} has non-finite values")
        if field.source is Source.CALL_REPORT:
            on_form = forms.map(lambda f, fld=field: f in fld.forms)
            if col[~on_form].notna().any():
                problems.append(f"{ident} must be null on forms it does not exist on")
            nullable = forms.map(lambda f, fld=field: _may_be_null(fld, f))
            if col[on_form & ~nullable].isna().any():
                problems.append(f"{ident} has nulls where it is required")
            frac = values.dropna() % 1
            if (frac != 0).any():
                problems.append(f"{ident} must be whole USD thousands / whole counts")
        if ident not in NEGATIVE_ALLOWED and (values.dropna() < 0).any():
            problems.append(f"{ident} has negative values")

    a, ll, c = (
        df[k].astype("float64")
        for k in ("cr_total_assets", "cr_total_loans_and_leases", "cr_card_loans")
    )
    if (ll > a).any():
        problems.append("cr_total_loans_and_leases exceeds cr_total_assets")
    if (c > ll).any():
        problems.append("cr_card_loans exceeds cr_total_loans_and_leases")
    if problems:
        raise PanelValidationError("bank_quarters", problems)


def row_failures(df: pd.DataFrame) -> list[dict[str, object]]:
    """The bank-quarter rows that fail a value check in ``validate_bank_quarters``, one entry
    per (row, check): ``rssd_id``, ``check``, ``reason``, ``failed_values``.

    Covers the checks a single bad record can fail: a negative value where none is allowed,
    a null where the field is required, loans above assets, card loans above loans. The
    structural checks (columns, keys, dtypes, form consistency, whole thousands) are not
    here: they fail when the parser is wrong, and dropping rows would hide that. This
    function does not change what ``validate_bank_quarters`` accepts; it names the rows so
    the caller can drop them and still pass the unchanged validator."""
    out: list[dict[str, object]] = []
    forms = df["filing_form"].map(_FORM_VALUES)

    def add(mask: pd.Series, check: str, reason: str, cols: tuple[str, ...]) -> None:
        for i in np.flatnonzero(mask.to_numpy(dtype=bool)):
            vals = {}
            for c in cols:
                v = df[c].iloc[i]
                vals[c] = None if pd.isna(v) else float(v)
            out.append(
                {
                    "rssd_id": int(df["rssd_id"].iloc[i]),
                    "check": check,
                    "reason": reason,
                    "failed_values": vals,
                }
            )

    for ident in BANK_QUARTER_FIELDS:
        field = FIELDS[ident]
        values = df[ident].astype("float64")
        if ident not in NEGATIVE_ALLOWED:
            add(values < 0, "negative_value", f"{ident} is negative; it cannot be", (ident,))
        if field.source is Source.CALL_REPORT:
            on_form = forms.map(lambda f, fld=field: f in fld.forms).astype(bool)
            nullable = forms.map(lambda f, fld=field: _may_be_null(fld, f)).astype(bool)
            add(
                on_form & ~nullable & df[ident].isna(),
                "required_null",
                f"{ident} is blank where the form requires it",
                (ident,),
            )
    a, ll, c = (
        df[k].astype("float64")
        for k in ("cr_total_assets", "cr_total_loans_and_leases", "cr_card_loans")
    )
    add(
        ll > a,
        "loans_exceed_assets",
        "cr_total_loans_and_leases exceeds cr_total_assets",
        ("cr_total_loans_and_leases", "cr_total_assets"),
    )
    add(
        c > ll,
        "card_exceeds_loans",
        "cr_card_loans exceeds cr_total_loans_and_leases",
        ("cr_card_loans", "cr_total_loans_and_leases"),
    )
    return out


def validate_tccp_products(df: pd.DataFrame) -> None:
    """Raise PanelValidationError unless ``df`` is a valid TCCP product table."""
    problems = _column_problems(df, TCCP_COLUMNS)
    if problems:
        raise PanelValidationError("tccp_products", problems)
    problems += _quarter_end_problems(df["tccp_report_date"], "tccp_report_date", {6, 12})
    for name in ("tccp_institution_name", "tccp_product_name"):
        if df[name].isna().any():
            problems.append(f"{name} has nulls")
    # (institution, product name, report date) is NOT a key: the CFPB release lists
    # same-named product variants (different fees or APRs) as separate rows.
    for name in ("tccp_purchase_apr_median", "tccp_annual_fee"):
        if not pd.api.types.is_numeric_dtype(df[name]):
            problems.append(f"{name} must be numeric, got {df[name].dtype}")
        elif (df[name].dropna() < 0).any():
            problems.append(f"{name} has negative values")
    tokens = {t.strip() for v in df["tccp_periodic_fee_type"].dropna() for t in str(v).split(";")}
    if tokens - TCCP_FEE_TYPES:
        problems.append(
            f"tccp_periodic_fee_type has unknown values: {sorted(tokens - TCCP_FEE_TYPES)}"
        )
    if problems:
        raise PanelValidationError("tccp_products", problems)
