from __future__ import annotations

import runpy
import shutil
import sys
from pathlib import Path

import pytest

from capacity_planner import __version__
from capacity_planner.cli import build_parser, main

RUN_DATE = ["--run-date", "2026-12-15"]


def test_version(capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_python_dash_m(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["capacity_planner", "--version"])
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("capacity_planner", run_name="__main__", alter_sys=True)
    assert stop.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_parser_lists_every_command() -> None:
    help_text = build_parser().format_help()
    for command in ("generate-data", "calendar", "plan", "gap", "actual-vs-plan", "demo"):
        assert command in help_text


def test_generate_data(tmp_path: Path, capsys) -> None:
    out = tmp_path / "data"
    assert main(["generate-data", "--out", str(out), "--seed", "7"]) == 0
    assert (out / "plan.csv").exists()
    assert "seed 7" in capsys.readouterr().out


def test_calendar_compare_one_year(tmp_path: Path, data_dir: Path, capsys) -> None:
    code = main(
        [
            "calendar",
            "--year",
            "2027",
            "--compare",
            "--data",
            str(data_dir),
            "--out",
            str(tmp_path),
            *RUN_DATE,
        ]
    )
    assert code == 0
    printed = capsys.readouterr().out
    assert "Business days per site and month (2027-01 .. 2027-12)" in printed
    assert "site-month(s) differ" in printed
    assert (tmp_path / "2026-12-15 Business Days.xlsx").exists()


def test_calendar_whole_horizon_by_year(capsys) -> None:
    assert main(["calendar", "--site", "ALB", "CMB"]) == 0
    printed = capsys.readouterr().out
    assert "per site and year" in printed
    assert "BRS" not in printed


def test_plan_gap_and_actual_vs_plan(tmp_path: Path, data_dir: Path, capsys) -> None:
    data = ["--data", str(data_dir), "--out", str(tmp_path), *RUN_DATE]
    assert main(["plan", "--scenario", "Conservative", "--engine", "xlsxwriter", *data]) == 0
    printed = capsys.readouterr().out
    assert "Network FTE by scenario" in printed
    assert "Missing time standard" in printed
    assert (tmp_path / "2026-12-15 Capacity Plan - Conservative - Detail.xlsx").exists()
    assert (tmp_path / "2026-12-15 Capacity Plan - Conservative - Summary.xlsx").exists()

    assert main(["plan", "--scenario", "all", "--no-detail", *data]) == 0
    assert not (tmp_path / "2026-12-15 Capacity Plan - All scenarios - Detail.xlsx").exists()

    assert main(["gap", *data]) == 0
    printed = capsys.readouterr().out
    assert "hire(s) recommended" in printed
    assert (tmp_path / "2026-12-15 Staffing Gap - Conservative.xlsx").exists()

    assert main(["actual-vs-plan", "--cutoff", "2026-11", *data]) == 0
    printed = capsys.readouterr().out
    assert "cut-off 2026-11" in printed
    assert "Seam check" in printed
    assert (tmp_path / "2026-12-15 Actual vs Plan - All scenarios.xlsx").exists()


def test_demo_end_to_end(tmp_path: Path, capsys) -> None:
    assert main(["demo", "--out", str(tmp_path), "--engine", "xlsxwriter", *RUN_DATE]) == 0
    printed = capsys.readouterr().out
    assert "[5/5] Actual vs plan" in printed
    books = sorted(p.name for p in tmp_path.glob("*.xlsx"))
    assert books == [
        "2026-12-15 Actual vs Plan - All scenarios.xlsx",
        "2026-12-15 Business Days.xlsx",
        "2026-12-15 Capacity Plan - All scenarios - Detail.xlsx",
        "2026-12-15 Capacity Plan - All scenarios - Summary.xlsx",
        "2026-12-15 Staffing Gap - Conservative.xlsx",
    ]


def test_errors_exit_with_code_2(tmp_path: Path, data_dir: Path, capsys) -> None:
    assert main(["plan", "--data", str(tmp_path / "missing")]) == 2
    assert "error: Input folder not found" in capsys.readouterr().err

    assert main(["plan", "--data", str(data_dir), "--scenario", "Base", "--out", ""]) == 2
    assert "Unknown scenario" in capsys.readouterr().err

    bad = tmp_path / "bad.toml"
    bad.write_text("[planning]\n", encoding="utf-8")
    assert main(["calendar", "--config", str(bad)]) == 2
    assert "Missing" in capsys.readouterr().err

    partial = tmp_path / "partial"
    partial.mkdir()
    for name in ("studies", "master_activities", "plan", "time_standards"):
        shutil.copy(data_dir / f"{name}.csv", partial / f"{name}.csv")
    assert main(["gap", "--data", str(partial), "--out", ""]) == 2
    assert "needs headcount.csv" in capsys.readouterr().err
