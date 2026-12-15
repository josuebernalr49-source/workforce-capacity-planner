"""Turn run results into the Excel workbooks planners open (date-prefixed names)."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from datetime import date
from pathlib import Path

import pandas as pd

from .capacity import peak
from .export import dated_name, scenario_label, write_detail_excel, write_excel_tables
from .pipeline import ActualVsPlanRun, CalendarRun, GapRun, PlanRun

log = logging.getLogger(__name__)


def run_info(items: Mapping[str, object]) -> pd.DataFrame:
    """Two-column ``item / value`` table (values as text, so the sheet stays uniform)."""
    return pd.DataFrame({"item": list(items), "value": [str(v) for v in items.values()]})


def _rounded(frame: pd.DataFrame, digits: int = 3) -> pd.DataFrame:
    floats = frame.select_dtypes("float").columns
    return frame.assign(**{c: frame[c].round(digits) for c in floats})


def export_calendar(run: CalendarRun, out_dir: str | Path, run_date: date) -> Path:
    """``<date> Business Days.xlsx``: the calendar and, if compared, the differences."""
    sheets = {"Business days": run.calendar}
    if run.differences is not None:
        sheets["Differences vs manual"] = run.differences
    return write_excel_tables(Path(out_dir) / dated_name("Business Days", run_date), sheets)


def export_plan(
    run: PlanRun,
    out_dir: str | Path,
    run_date: date,
    available: list[str],
    engine: str = "auto",
    with_detail: bool = True,
) -> tuple[list[Path], dict[str, object]]:
    """Summary workbook (+ the detail workbook) for a plan run.

    Returns the paths written and timing facts (engine used, seconds to write).
    """
    label = scenario_label(run.scenarios, available)
    out = Path(out_dir)
    paths: list[Path] = []
    facts: dict[str, object] = {}
    if with_detail:
        started = time.perf_counter()
        detail_path = out / dated_name(f"Capacity Plan - {label} - Detail", run_date)
        facts["detail_engine"] = write_detail_excel(_rounded(run.detail, 4), detail_path, engine)
        facts["detail_seconds"] = round(time.perf_counter() - started, 2)
        paths.append(detail_path)
    by_role = run.fte_by_site_role()
    info = {
        "Run date": run_date.isoformat(),
        "Scenarios": ", ".join(run.scenarios),
        "Plan seconds": round(run.seconds, 2),
        **{key.replace("_", " ").capitalize(): value for key, value in run.stats.items()},
        **facts,
    }
    summary = {
        "FTE by site-role-month": _rounded(by_role),
        "FTE by site-month": _rounded(run.fte_by_site()),
        "FTE by scenario-month": _rounded(run.fte_by_scenario()),
        "Peak by site-role": _rounded(peak(by_role, ["scenario", "site", "role"])),
        "Pending issues": run.issues.to_frame(),
        "Missing standards": run.missing_standards,
        "Business days": run.calendar,
        "Run info": run_info(info),
    }
    summary_path = out / dated_name(f"Capacity Plan - {label} - Summary", run_date)
    paths.append(write_excel_tables(summary_path, summary))
    return paths, facts


def export_gap(run: GapRun, out_dir: str | Path, run_date: date) -> Path:
    """``<date> Staffing Gap - <scenario>.xlsx``."""
    sheets = {
        "Hiring plan": run.hiring,
        "Gap by month": _rounded(run.gap),
        "Sensitivity": run.sensitivity,
        "Headcount": run.headcount,
        "Pending issues": run.plan_run.issues.to_frame(),
    }
    path = Path(out_dir) / dated_name(f"Staffing Gap - {run.scenario}", run_date)
    return write_excel_tables(path, sheets)


def export_actual_vs_plan(
    run: ActualVsPlanRun, out_dir: str | Path, run_date: date, available: list[str]
) -> Path:
    """``<date> Actual vs Plan - <scenarios>.xlsx``."""
    label = scenario_label(run.unified.scenarios, available)
    sheets = {
        "Summary by site": run.summary,
        "Series detail": _rounded(run.unified.data, 2),
        "Seam check": run.seam,
        "Missing months": run.unified.missing_months,
        "Pending issues": run.issues.to_frame(),
        "Run info": run_info(
            {"Cut-off month": run.unified.cutoff, "Scenarios": ", ".join(run.unified.scenarios)}
        ),
    }
    path = Path(out_dir) / dated_name(f"Actual vs Plan - {label}", run_date)
    return write_excel_tables(path, sheets)
