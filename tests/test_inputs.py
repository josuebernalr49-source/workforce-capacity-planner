from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
import pytest

from capacity_planner import InputError, load_inputs
from capacity_planner.inputs import load_table, normalize_months, save_tables
from capacity_planner.issues import IssueLog


def test_all_tables_load(inputs) -> None:
    assert len(inputs.studies) == 12
    for name in ("plan", "time_standards", "headcount", "actuals", "manual_calendar"):
        assert len(getattr(inputs, name)) > 0
    assert inputs.plan["quantity"].dtype == "float64"
    assert inputs.plan["month"].str.fullmatch(r"\d{4}-\d{2}").all()


def test_unparsable_values_are_dropped_and_reported(inputs) -> None:
    problems = [p for p in inputs.problems if p["table"] == "time_standards"]
    assert len(problems) == 1
    assert problems[0]["column"] == "minutes"
    assert problems[0]["rows"] == 1
    assert "'n/a'" in str(problems[0]["examples"])
    issues = IssueLog()
    inputs.log_problems(issues)
    assert issues.count("Invalid input value", severity="warning") == len(inputs.problems)


def test_normalize_months() -> None:
    raw = pd.Series(["2027-03", "2027-03-15", " 2027-04 ", "", "garbage", None])
    out = normalize_months(raw)
    assert out.tolist()[:3] == ["2027-03", "2027-03", "2027-04"]
    assert out.iloc[3:].isna().all()


def test_missing_folder_file_or_column(tmp_path: Path, data_dir: Path) -> None:
    with pytest.raises(InputError, match="Input folder not found"):
        load_inputs(tmp_path / "nope")
    with pytest.raises(InputError, match="Missing input file"):
        load_table(tmp_path, "plan")
    with pytest.raises(InputError, match="Unknown table"):
        load_table(data_dir, "budget")
    (tmp_path / "studies.csv").write_text("study,status\nATLAS-301,Backlog\n", encoding="utf-8")
    with pytest.raises(InputError, match="missing column"):
        load_table(tmp_path, "studies")


def test_optional_tables_may_be_absent(tmp_path: Path, data_dir: Path) -> None:
    for name in ("studies", "master_activities", "plan", "time_standards"):
        shutil.copy(data_dir / f"{name}.csv", tmp_path / f"{name}.csv")
    partial = load_inputs(tmp_path)
    assert partial.headcount is None
    with pytest.raises(InputError, match=r"needs headcount\.csv"):
        partial.require("headcount")


def test_save_tables_writes_utf8_with_lf(tmp_path: Path) -> None:
    table = pd.DataFrame({"site": ["ALB", "CMB"], "name": ["Alba", "Cumbre Móvil"]})
    (path,) = save_tables({"sites": table}, tmp_path)
    raw = path.read_bytes()
    assert b"\r\n" not in raw
    assert "Cumbre Móvil" in raw.decode("utf-8")
