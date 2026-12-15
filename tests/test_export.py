from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import pytest
from openpyxl import load_workbook

from capacity_planner import export
from capacity_planner.export import (
    dated_name,
    scenario_label,
    write_csv,
    write_detail_excel,
    write_excel_tables,
)
from capacity_planner.reports import (
    export_actual_vs_plan,
    export_calendar,
    export_gap,
    export_plan,
)

RUN_DATE = date(2026, 12, 15)
ALL = ["Pessimistic", "Conservative", "Optimistic"]


def sheets(path: Path) -> list[str]:
    workbook = load_workbook(path, read_only=True)
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def test_labels_and_names() -> None:
    assert scenario_label(ALL, ALL) == "All scenarios"
    assert scenario_label(["Optimistic"], ALL) == "Optimistic"
    assert scenario_label(["Optimistic", "Pessimistic"], ALL) == "Pessimistic and Optimistic"
    assert dated_name("Staffing Gap - Conservative", RUN_DATE) == (
        "2026-12-15 Staffing Gap - Conservative.xlsx"
    )
    assert dated_name("x", suffix=".csv").endswith(" x.csv")


def test_excel_tables(tmp_path: Path) -> None:
    long_name = "A sheet name that is far too long for Excel"
    path = write_excel_tables(
        tmp_path / "book.xlsx",
        {
            "Numbers": pd.DataFrame({"site": ["ALB", "BRS"], "fte": [1.5, 2.25], "n": [1, 2]}),
            "Empty": pd.DataFrame(columns=["site", "fte"]),
            long_name: pd.DataFrame({"a": [1]}),
            "2027 view": pd.DataFrame({"a": [1]}),
        },
    )
    assert sheets(path) == ["Numbers", "Empty", long_name[:31], "2027 view"]
    workbook = load_workbook(path)
    numbers = workbook["Numbers"]
    assert [c.value for c in numbers[1]] == ["site", "fte", "n"]
    assert numbers["B3"].value == 2.25
    assert list(numbers.tables) == ["Numbers"]
    assert [c.value for c in workbook["Empty"][1]] == ["site", "fte"]
    workbook.close()


def test_detail_with_xlsxwriter(tmp_path: Path) -> None:
    detail = pd.DataFrame({"site": ["ALB"] * 3, "fte": [0.1, 0.2, 0.3]})
    path = tmp_path / "detail.xlsx"
    assert write_detail_excel(detail, path, engine="xlsxwriter") == "xlsxwriter"
    back = pd.read_excel(path, sheet_name="Detail", engine="openpyxl")
    pd.testing.assert_frame_equal(back, detail)


def test_detail_with_duckdb(tmp_path: Path) -> None:
    detail = pd.DataFrame({"site": ["ALB", "BRS"], "fte": [0.5, 1.25]})
    path = tmp_path / "detail.xlsx"
    try:
        engine = write_detail_excel(detail, path, engine="duckdb")
    except duckdb.Error as exc:  # the excel extension needs a download the first time
        pytest.skip(f"DuckDB excel extension unavailable: {exc}")
    assert engine == "duckdb"
    back = pd.read_excel(path, sheet_name="Detail", engine="openpyxl")
    assert back["fte"].tolist() == [0.5, 1.25]


def test_auto_falls_back_to_xlsxwriter(tmp_path: Path, monkeypatch, caplog) -> None:
    def broken(*_args: object) -> None:
        raise duckdb.IOException("no excel extension")

    monkeypatch.setattr(export, "_write_detail_duckdb", broken)
    with caplog.at_level("WARNING"):
        engine = write_detail_excel(pd.DataFrame({"a": [1]}), tmp_path / "d.xlsx")
    assert engine == "xlsxwriter"
    assert "using xlsxwriter" in caplog.text
    with pytest.raises(duckdb.Error):
        write_detail_excel(pd.DataFrame({"a": [1]}), tmp_path / "e.xlsx", engine="duckdb")


def test_writer_guards(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(ValueError, match="engine"):
        write_detail_excel(pd.DataFrame({"a": [1]}), tmp_path / "x.xlsx", engine="csv")
    monkeypatch.setattr(export, "EXCEL_MAX_ROWS", 2)
    big = pd.DataFrame({"a": [1, 2, 3]})
    with pytest.raises(ValueError, match="rows"):
        write_detail_excel(big, tmp_path / "x.xlsx")
    with pytest.raises(ValueError, match="Excel max"):
        write_excel_tables(tmp_path / "y.xlsx", {"Big": big})


def test_csv_is_utf8_with_lf(tmp_path: Path) -> None:
    path = write_csv(pd.DataFrame({"site": ["CMB Móvil"]}), tmp_path / "out" / "a.csv")
    assert path.read_bytes() == "site\nCMB Móvil\n".encode()


def test_report_workbooks(tmp_path: Path, plan_run, gap_run, avp_run, config, inputs) -> None:
    from capacity_planner.pipeline import run_calendar

    paths, facts = export_plan(plan_run, tmp_path, RUN_DATE, ALL, engine="xlsxwriter")
    names = [p.name for p in paths]
    assert names == [
        "2026-12-15 Capacity Plan - All scenarios - Detail.xlsx",
        "2026-12-15 Capacity Plan - All scenarios - Summary.xlsx",
    ]
    assert facts["detail_engine"] == "xlsxwriter"
    assert sheets(paths[1]) == [
        "FTE by site-role-month",
        "FTE by site-month",
        "FTE by scenario-month",
        "Peak by site-role",
        "Pending issues",
        "Missing standards",
        "Business days",
        "Run info",
    ]
    summary_only, facts = export_plan(plan_run, tmp_path / "s", RUN_DATE, ALL, with_detail=False)
    assert len(summary_only) == 1
    assert facts == {}

    gap = export_gap(gap_run, tmp_path, RUN_DATE)
    assert gap.name == "2026-12-15 Staffing Gap - Conservative.xlsx"
    assert sheets(gap) == [
        "Hiring plan",
        "Gap by month",
        "Sensitivity",
        "Headcount",
        "Pending issues",
    ]

    avp = export_actual_vs_plan(avp_run, tmp_path, RUN_DATE, ALL)
    assert avp.name == "2026-12-15 Actual vs Plan - All scenarios.xlsx"
    assert sheets(avp) == [
        "Summary by site",
        "Series detail",
        "Seam check",
        "Missing months",
        "Pending issues",
        "Run info",
    ]

    calendar = run_calendar(config, "2027-01", "2027-12", inputs.manual_calendar)
    cal = export_calendar(calendar, tmp_path, RUN_DATE)
    assert sheets(cal) == ["Business days", "Differences vs manual"]
