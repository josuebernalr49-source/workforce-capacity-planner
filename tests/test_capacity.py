from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from helpers import frame

from capacity_planner import fte
from capacity_planner.capacity import compute_fte, coverage_stats, peak, prepare_plan, summarize
from capacity_planner.issues import IssueLog

STUDIES = frame(
    [("ATLAS-301", "Backlog"), ("GLACIER-150", "Cancelled")],
    "study status",
)
MASTER = frame(
    [("ATLAS-301", "Visit 1", "Scheduled visit"), ("GLACIER-150", "Visit 1", "Scheduled visit")],
    "study activity activity_type",
)


def test_fte_formula_by_hand() -> None:
    # 20 visits x 45 min = 15 h = 1.875 person-days of 8 h, spread over 20 business days
    assert fte(20, 45, 8, 20) == pytest.approx(0.09375)
    assert fte(0, 45, 8, 20) == 0
    with pytest.raises(ValueError, match="positive"):
        fte(1, 45, 8, 0)


def test_compute_fte_by_hand(config) -> None:
    plan = frame(
        [
            (
                "Conservative",
                "2027-02",
                "ALB",
                "ATLAS-301",
                "Visit 1",
                "atlas-301/visit 1",
                "Scheduled visit",
                "Backlog",
                40.0,
            )
        ],
        "scenario month site study activity key activity_type study_status quantity",
    )
    standards = frame(
        [
            ("ALB", "atlas-301/visit 1", "Study Nurse", 30),
            ("ALB", "atlas-301/visit 1", "Principal Investigator", 15),
        ],
        "site key role minutes",
    )
    calendar = frame([("ALB", "2027-02", 20, 8.0)], "site month business_days workday_hours")
    detail = compute_fte(plan, standards, calendar, config).set_index("role")
    assert detail.loc["Study Nurse", "hours"] == 20  # 40 x 30 / 60
    assert detail.loc["Study Nurse", "fte"] == pytest.approx(20 / 8 / 20)
    assert detail.loc["Principal Investigator", "fte"] == pytest.approx(10 / 8 / 20)
    assert list(detail.index) == ["Principal Investigator", "Study Nurse"]  # role order


def test_month_without_business_days_is_flagged(config) -> None:
    plan = frame(
        [
            (
                "Conservative",
                "2027-02",
                "ALB",
                "ATLAS-301",
                "Visit 1",
                "atlas-301/visit 1",
                "Scheduled visit",
                "Backlog",
                10.0,
            )
        ],
        "scenario month site study activity key activity_type study_status quantity",
    )
    standards = frame([("ALB", "atlas-301/visit 1", "Study Nurse", 30)], "site key role minutes")
    calendar = frame([("ALB", "2027-02", 0, 8.0)], "site month business_days workday_hours")
    issues = IssueLog()
    detail = compute_fte(plan, standards, calendar, config, issues)
    assert math.isnan(detail.loc[0, "fte"])
    assert issues.count("No business days", severity="error") == 1


def test_prepare_plan_drops_and_reports(config) -> None:
    plan = frame(
        [
            ("Conservative", "2027-01", "ALB Norte", "ATLAS-301", "Visit 1", 5.0),  # kept
            ("Conservative", "2027-01", "ALB", "ATLAS-301", "Visit 9", 2.0),  # not in master
            ("Base", "2027-01", "ALB", "ATLAS-301", "Visit 1", 1.0),  # unknown scenario
            ("Conservative", "2027-01", "Mars", "ATLAS-301", "Visit 1", 1.0),  # unknown site
            ("Conservative", "2027-01", "ALB", "ATLAS-301", "Visit 1", 0.0),  # nothing to do
            ("Conservative", "2040-01", "ALB", "ATLAS-301", "Visit 1", 3.0),  # outside horizon
            ("Optimistic", "2027-01", "ALB", "GLACIER-150", "Visit 1", 4.0),  # cancelled study
            ("Conservative", "2027-01", "ALB", "NEW-001", "Visit 1", 1.0),  # unknown study
        ],
        "scenario month site study activity quantity",
    )
    issues = IssueLog()
    clean, stats = prepare_plan(plan, STUDIES, MASTER, config, issues)
    assert stats["plan_rows_in"] == 8
    assert stats["plan_rows_used"] == 3
    assert clean.loc[0, "site"] == "ALB"  # location mapped to its site
    expected = {
        "Unknown scenario in plan": 1,
        "Unknown site in plan": 1,
        "Non-positive planned quantity": 1,
        "Month outside planning horizon": 1,
        "Excluded study status": 1,
        "Study not in study list": 1,
        "Planned activity not in master data": 2,  # Visit 9 and the unknown study's visit
    }
    assert issues.to_frame().groupby("issue_type").size().to_dict() == expected
    assert set(clean["activity_type"]) == {"Scheduled visit", "Unknown"}
    only_base, stats = prepare_plan(plan, STUDIES, MASTER, config, IssueLog(), ["Optimistic"])
    assert only_base.empty
    assert stats["scenario_not_selected"] == 6


def test_cancelled_study_never_reaches_the_detail(plan_run) -> None:
    assert "GLACIER-150" not in set(plan_run.plan["study"])
    assert "GLACIER-150" not in set(plan_run.detail["study"])
    excluded = plan_run.issues.to_frame().query("issue_type == 'Excluded study status'")
    assert excluded["study"].tolist() == ["GLACIER-150"]


def test_aggregations_add_up(plan_run) -> None:
    detail = plan_run.detail
    total = detail.groupby("scenario")["fte"].sum()
    for table in (plan_run.fte_by_site_role(), plan_run.fte_by_site(), plan_run.fte_by_scenario()):
        sums = table.groupby("scenario")["fte"].sum()
        pd.testing.assert_series_equal(sums, total, check_names=False)
    by_month = plan_run.fte_by_scenario().set_index(["scenario", "month"])["fte"]
    by_site = plan_run.fte_by_site().groupby(["scenario", "month"])["fte"].sum()
    np.testing.assert_allclose(by_month.sort_index(), by_site.sort_index())


def test_detail_fte_matches_formula(plan_run) -> None:
    d = plan_run.detail.head(500)
    expected = d["quantity"] * d["minutes"] / 60 / d["workday_hours"] / d["business_days"]
    np.testing.assert_allclose(d["fte"], expected)
    assert plan_run.stats["detail_rows"] == len(plan_run.detail)
    assert 0.9 < plan_run.stats["staffed_share"] < 1


def test_scenarios_are_ordered(plan_run) -> None:
    totals = plan_run.fte_by_scenario().groupby("scenario")["fte"].sum()
    assert totals["Pessimistic"] < totals["Conservative"] < totals["Optimistic"]


def test_summarize_peak_and_coverage() -> None:
    detail = frame(
        [("ALB", "2027-01", 1.0, 0.1), ("ALB", "2027-02", 3.0, 0.3), ("ALB", "2027-03", 3.0, 0.3)],
        "site month hours fte",
    )
    assert summarize(detail, ["site"])["fte"].tolist() == pytest.approx([0.7])
    top = peak(detail, ["site"])
    assert top[["peak_month", "peak_fte"]].values.tolist() == [["2027-02", 0.3]]  # first month
    plan = frame([("ALB", "k1", 6.0), ("ALB", "k2", 2.0)], "site key quantity")
    stats = coverage_stats(plan, frame([("ALB", "k1")], "site key"))
    assert stats == {
        "planned_quantity": 8.0,
        "staffed_quantity": 6.0,
        "unstaffed_quantity": 2.0,
        "staffed_share": 0.75,
    }
    assert coverage_stats(plan.iloc[0:0], frame([], "site key"))["staffed_share"] == 1.0
