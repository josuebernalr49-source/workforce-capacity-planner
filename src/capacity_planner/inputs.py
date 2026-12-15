"""Read and validate the input tables: one CSV file per table, all in one folder.

| File                    | Required | One row per                                   |
|-------------------------|----------|-----------------------------------------------|
| studies.csv             | yes      | study (design, status)                        |
| master_activities.csv   | yes      | study x activity (the activity master data)   |
| plan.csv                | yes      | scenario x month x site x study x activity    |
| time_standards.csv      | yes      | site x study x activity x role (minutes)      |
| headcount.csv           | no       | site x role (current FTE)                     |
| actuals.csv             | no       | month x site x study x activity (executed)    |
| manual_calendar.csv     | no       | site x month (business days typed by hand)    |

Text is cleaned (bracketed codes, extra spaces), months become ``YYYY-MM`` and numbers
are coerced. Rows with an unusable month or number are removed **and recorded** in
``Inputs.problems`` so they reach the pending-issues table.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .issues import IssueLog
from .keys import clean_series, clean_text

log = logging.getLogger(__name__)

REQUIRED_TABLES: dict[str, tuple[str, ...]] = {
    "studies": ("study", "design", "status"),
    "master_activities": ("study", "activity", "activity_type"),
    "plan": ("scenario", "month", "site", "study", "activity", "quantity"),
    "time_standards": ("site", "study", "activity", "role", "minutes"),
}
OPTIONAL_TABLES: dict[str, tuple[str, ...]] = {
    "headcount": ("site", "role", "headcount_fte"),
    "actuals": ("month", "site", "study", "activity", "quantity"),
    "manual_calendar": ("site", "month", "business_days"),
}
ALL_TABLES: dict[str, tuple[str, ...]] = {**REQUIRED_TABLES, **OPTIONAL_TABLES}
NUMERIC_COLUMNS: dict[str, tuple[str, ...]] = {
    "plan": ("quantity",),
    "time_standards": ("minutes",),
    "headcount": ("headcount_fte",),
    "actuals": ("quantity",),
    "manual_calendar": ("business_days",),
}
MONTH_COLUMNS: dict[str, tuple[str, ...]] = {
    "plan": ("month",),
    "actuals": ("month",),
    "manual_calendar": ("month",),
}
_MONTH = re.compile(r"^\d{4}-\d{2}$")


class InputError(ValueError):
    """Raised when an input file or a required column is missing."""


@dataclass
class Inputs:
    """The validated input tables."""

    studies: pd.DataFrame
    master_activities: pd.DataFrame
    plan: pd.DataFrame
    time_standards: pd.DataFrame
    headcount: pd.DataFrame | None = None
    actuals: pd.DataFrame | None = None
    manual_calendar: pd.DataFrame | None = None
    problems: list[dict[str, object]] = field(default_factory=list)

    def require(self, name: str) -> pd.DataFrame:
        """Return an optional table or explain which file is needed."""
        table = getattr(self, name)
        if table is None:
            raise InputError(f"This command needs {name}.csv in the input folder")
        return table

    def log_problems(self, issues: IssueLog) -> None:
        """Copy the reading problems into the pending-issues log."""
        for problem in self.problems:
            issues.add(
                "Invalid input value",
                severity="warning",
                rows=int(problem["rows"]),
                detail=(
                    f"{problem['table']}.csv, column '{problem['column']}': "
                    f"{problem['rows']} row(s) dropped; examples: {problem['examples']}"
                ),
                fix_in=f"{problem['table']}.csv",
            )


def normalize_months(values: pd.Series) -> pd.Series:
    """Return ``YYYY-MM`` strings; full dates are cut to their month, the rest is <NA>."""
    text = values.astype("string").str.strip().fillna("")
    is_month = text.str.match(_MONTH.pattern).astype(bool)
    out = text.where(is_month)
    other = text[~is_month & text.ne("").astype(bool)]
    if not other.empty:
        parsed = pd.to_datetime(other, errors="coerce", format="mixed")
        out.loc[other.index] = parsed.dt.strftime("%Y-%m").astype("string")
    return out


def _examples(frame: pd.DataFrame, column: str, identity: list[str], limit: int = 3) -> str:
    """``"ALB / ATLAS-301 / Visit 1 = 'n/a'"`` for the first ``limit`` bad rows."""
    shown = []
    for _, row in frame.head(limit).iterrows():
        who = " / ".join(clean_text(row[c]) for c in identity if clean_text(row[c]))
        value = "" if pd.isna(row[column]) else str(row[column])
        shown.append(f"{who} = {value!r}" if who else repr(value))
    return "; ".join(shown)


def _coerce(name: str, frame: pd.DataFrame, problems: list[dict[str, object]]) -> pd.DataFrame:
    numeric = NUMERIC_COLUMNS.get(name, ())
    months = MONTH_COLUMNS.get(name, ())
    identity = [c for c in frame.columns if c not in numeric][:5]
    data: dict[str, pd.Series] = {}
    bad = pd.Series(False, index=frame.index)
    for column in frame.columns:
        raw = frame[column]
        if column in numeric:
            text = raw.astype("string").str.strip()
            values = pd.to_numeric(text.where(text != ""), errors="coerce").astype("float64")
            invalid = values.isna()
        elif column in months:
            values = normalize_months(raw)
            invalid = values.isna()
        else:
            data[column] = clean_series(raw)
            continue
        if invalid.any():
            problems.append(
                {
                    "table": name,
                    "column": column,
                    "rows": int(invalid.sum()),
                    "examples": _examples(frame[invalid], column, identity),
                }
            )
            log.info("%s.csv: %d invalid value(s) in '%s'", name, int(invalid.sum()), column)
        data[column] = values
        bad = bad | invalid
    cleaned = pd.DataFrame(data, index=frame.index)
    return cleaned.loc[~bad].reset_index(drop=True)


def load_table(
    folder: str | Path, name: str, problems: list[dict[str, object]] | None = None
) -> pd.DataFrame:
    """Load one input table: check its columns, clean text, parse months and numbers.

    Rows with an unusable month or number are dropped and appended to ``problems``.

    Raises:
        InputError: if the table is unknown, its file is missing or a column is missing.
    """
    columns = ALL_TABLES.get(name)
    if columns is None:
        raise InputError(f"Unknown table {name!r}; expected one of {', '.join(ALL_TABLES)}")
    root = Path(folder)
    path = root / f"{name}.csv"
    if not path.exists():
        raise InputError(f"Missing input file {path.name} in '{root.name}'")
    raw = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in columns if c not in raw.columns]
    if missing:
        raise InputError(f"{path.name} is missing column(s): {', '.join(missing)}")
    table = _coerce(name, raw, problems if problems is not None else [])
    log.info("Loaded %s.csv: %d rows", name, len(table))
    return table


def load_inputs(folder: str | Path) -> Inputs:
    """Load every input CSV from ``folder`` (optional tables may be absent).

    Raises:
        InputError: if the folder, a required file or a required column is missing.
    """
    root = Path(folder)
    if not root.is_dir():
        raise InputError(f"Input folder not found: {root}")
    tables: dict[str, pd.DataFrame | None] = {}
    problems: list[dict[str, object]] = []
    for name in ALL_TABLES:
        if name in OPTIONAL_TABLES and not (root / f"{name}.csv").exists():
            tables[name] = None
            continue
        tables[name] = load_table(root, name, problems)
    return Inputs(
        studies=tables["studies"],
        master_activities=tables["master_activities"],
        plan=tables["plan"],
        time_standards=tables["time_standards"],
        headcount=tables["headcount"],
        actuals=tables["actuals"],
        manual_calendar=tables["manual_calendar"],
        problems=problems,
    )


def save_tables(tables: Mapping[str, pd.DataFrame], folder: str | Path) -> list[Path]:
    """Write tables as UTF-8 CSV files (LF line endings) and return their paths."""
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, frame in tables.items():
        path = root / f"{name}.csv"
        frame.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")
        paths.append(path)
    return paths
