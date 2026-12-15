"""Excel and CSV outputs with date-prefixed names.

* The large detail sheet is written by DuckDB's xlsx writer (seconds for hundreds of
  thousands of rows). If that extension is not available, xlsxwriter in constant-memory
  mode takes over - and the log says which engine was used.
* Summary workbooks are written with xlsxwriter as real Excel tables (filters, frozen
  header, sensible widths) so they are ready for pivot tables.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import xlsxwriter

log = logging.getLogger(__name__)

EXCEL_MAX_ROWS = 1_048_575  # data rows per sheet (one row is the header)


def scenario_label(selected: Sequence[str], available: Sequence[str]) -> str:
    """Human label for a scenario selection, used in file names.

    >>> scenario_label(["Pessimistic", "Conservative", "Optimistic"],
    ...                ["Pessimistic", "Conservative", "Optimistic"])
    'All scenarios'
    >>> scenario_label(["Pessimistic", "Optimistic"], ["Pessimistic", "Conservative", "Optimistic"])
    'Pessimistic and Optimistic'
    """
    chosen = [s for s in available if s in selected]
    if chosen == list(available):
        return "All scenarios"
    if len(chosen) == 1:
        return chosen[0]
    return ", ".join(chosen[:-1]) + " and " + chosen[-1]


def dated_name(title: str, run_date: date | None = None, suffix: str = ".xlsx") -> str:
    """``2026-12-15 <title>.xlsx`` - the date first, so files sort chronologically."""
    day = run_date or date.today()
    return f"{day:%Y-%m-%d} {title}{suffix}"


def _table_name(sheet: str, used: set[str]) -> str:
    base = re.sub(r"\W", "_", sheet).strip("_") or "Table"
    if base[0].isdigit():
        base = f"T_{base}"
    name, n = base, 2
    while name.lower() in used:
        name, n = f"{base}_{n}", n + 1
    used.add(name.lower())
    return name


def _column_width(frame: pd.DataFrame, column: str) -> int:
    sample = frame[column].head(500).astype("string").fillna("")
    longest = max([len(str(column)), *(len(v) for v in sample)])
    return min(max(longest + 2, 8), 60)


def write_excel_tables(path: str | Path, sheets: Mapping[str, pd.DataFrame]) -> Path:
    """Write each DataFrame as an Excel table on its own sheet (xlsxwriter)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    used: set[str] = set()
    with pd.ExcelWriter(target, engine="xlsxwriter") as writer:
        workbook = writer.book
        decimal = workbook.add_format({"num_format": "#,##0.00"})
        integer = workbook.add_format({"num_format": "#,##0"})
        for sheet, frame in sheets.items():
            name = sheet[:31]
            if len(frame) > EXCEL_MAX_ROWS:
                raise ValueError(f"Sheet {name!r} has {len(frame):,} rows (Excel max)")
            frame.to_excel(writer, sheet_name=name, index=False, startrow=1, header=False)
            worksheet = writer.sheets[name]
            columns = [{"header": str(c)} for c in frame.columns]
            if len(frame):
                worksheet.add_table(
                    0,
                    0,
                    len(frame),
                    len(frame.columns) - 1,
                    {
                        "name": _table_name(name, used),
                        "columns": columns,
                        "style": "Table Style Medium 2",
                    },
                )
            else:
                for j, column in enumerate(frame.columns):
                    worksheet.write(0, j, str(column))
            worksheet.freeze_panes(1, 0)
            for j, column in enumerate(frame.columns):
                kind = frame[column].dtype.kind
                fmt = decimal if kind == "f" else integer if kind in "iu" else None
                worksheet.set_column(j, j, _column_width(frame, column), fmt)
    log.info("Excel written: %s (%d sheets)", target.name, len(sheets))
    return target


def _write_detail_duckdb(detail: pd.DataFrame, target: Path, sheet: str) -> None:
    con = duckdb.connect()
    try:
        con.execute("INSTALL excel")  # cached after the first run
        con.execute("LOAD excel")
        con.register("detail_frame", detail)
        quoted = str(target).replace("'", "''")
        con.execute(
            f"COPY detail_frame TO '{quoted}' WITH (FORMAT xlsx, HEADER true, SHEET '{sheet}')"
        )
    finally:
        con.close()


def _write_detail_xlsxwriter(detail: pd.DataFrame, target: Path, sheet: str) -> None:
    """Row by row in constant-memory mode: memory stays flat however long the table is.

    (``DataFrame.to_excel`` writes column by column, which constant-memory mode - it flushes
    a row as soon as a later row is written - would silently truncate.)
    """
    values = detail.astype("object").where(detail.notna(), None)  # NaN -> empty cell
    workbook = xlsxwriter.Workbook(str(target), {"constant_memory": True})
    try:
        worksheet = workbook.add_worksheet(sheet)
        worksheet.write_row(0, 0, [str(c) for c in detail.columns])
        for i, row in enumerate(values.itertuples(index=False, name=None), start=1):
            worksheet.write_row(i, 0, row)
        worksheet.freeze_panes(1, 0)
    finally:
        workbook.close()


def write_detail_excel(
    detail: pd.DataFrame, path: str | Path, engine: str = "auto", sheet: str = "Detail"
) -> str:
    """Write the (large) detail table to one sheet and return the engine used.

    Args:
        engine: ``"auto"`` (DuckDB, falling back to xlsxwriter), ``"duckdb"`` or
            ``"xlsxwriter"``.
    """
    if engine not in {"auto", "duckdb", "xlsxwriter"}:
        raise ValueError("engine must be 'auto', 'duckdb' or 'xlsxwriter'")
    if len(detail) > EXCEL_MAX_ROWS:
        raise ValueError(f"Detail has {len(detail):,} rows; split it before writing to Excel")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    if engine in {"auto", "duckdb"}:
        try:
            _write_detail_duckdb(detail, target, sheet)
            log.info("Detail written with DuckDB: %s (%d rows)", target.name, len(detail))
            return "duckdb"
        except (duckdb.Error, OSError) as exc:
            if engine == "duckdb":
                raise
            log.warning("DuckDB xlsx writer unavailable (%s); using xlsxwriter", exc)
            target.unlink(missing_ok=True)
    _write_detail_xlsxwriter(detail, target, sheet)
    log.info("Detail written with xlsxwriter: %s (%d rows)", target.name, len(detail))
    return "xlsxwriter"


def write_csv(frame: pd.DataFrame, path: str | Path) -> Path:
    """UTF-8 CSV with LF line endings (identical bytes on every OS)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(target, index=False, encoding="utf-8", lineterminator="\n")
    return target
