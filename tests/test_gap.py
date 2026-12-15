from __future__ import annotations

import pytest
from helpers import frame

from capacity_planner import hiring_need
from capacity_planner.gap import (
    ACTIONS,
    gap_analysis,
    hiring_plan,
    productivity_sensitivity,
    staffing_action,
    validate_headcount,
)
from capacity_planner.issues import IssueLog


@pytest.mark.parametrize(
    ("gap", "hires"),
    [(1.2, 2), (2.0, 2), (2.0000000001, 2), (0.01, 1), (0.0, 0), (1e-12, 0), (-0.5, 0)],
)
def test_hiring_need_is_ceil_of_positive_gaps(gap: float, hires: int) -> None:
    assert hiring_need(gap) == hires


@pytest.mark.parametrize(
    ("peak_gap", "months", "action"),
    [
        (1.4, 10, "Hire"),
        (1.4, 3, "Overtime or temporary staff"),
        (0.3, 10, "Part-time or shared cover"),
        (0.0, 0, "No action"),
        (-1.0, 0, "No action"),
    ],
)
def test_staffing_action(peak_gap: float, months: int, action: str) -> None:
    assert staffing_action(peak_gap, months, 0.5, 3) == action


FTE = frame(
    [
        ("Conservative", "ALB", "Study Nurse", "2027-01", 3.2),
        ("Conservative", "ALB", "Study Nurse", "2027-02", 1.9),
        ("Conservative", "ALB", "Pharmacist", "2027-01", 0.5),
        ("Conservative", "ALB", "Pharmacist", "2027-02", 1.5),
        ("Conservative", "BRS", "Lab Technician", "2027-01", 0.4),
        ("Optimistic", "ALB", "Study Nurse", "2027-01", 9.9),
    ],
    "scenario site role month fte",
)
HEADCOUNT = frame(
    [
        ("ALB", "Study Nurse", 2.0),
        ("ALB", "Pharmacist", 2.0),
        ("ALB", "Data Entry Specialist", 1.0),  # staff without demand
    ],
    "site role headcount_fte",
)


@pytest.fixture(scope="module")
def gap(config):
    return gap_analysis(FTE, HEADCOUNT, config, "Conservative").set_index(["site", "role", "month"])


def test_gap_status_and_hiring(gap) -> None:
    nurse_jan = gap.loc[("ALB", "Study Nurse", "2027-01")]
    assert nurse_jan["gap_fte"] == pytest.approx(1.2)
    assert nurse_jan["hiring_need"] == 2
    assert nurse_jan["status"] == "Deficit"
    assert gap.loc[("ALB", "Study Nurse", "2027-02"), "status"] == "At risk"  # 95% utilization
    assert gap.loc[("ALB", "Pharmacist", "2027-01"), "status"] == "Surplus"  # 25%
    assert gap.loc[("ALB", "Pharmacist", "2027-02"), "status"] == "OK"  # 75%
    assert gap.loc[("BRS", "Lab Technician", "2027-01"), "status"] == "Deficit"  # no staff
    assert gap.loc[("BRS", "Lab Technician", "2027-02"), "status"] == "No demand"
    idle = gap.loc[("ALB", "Data Entry Specialist", "2027-01")]
    assert (idle["required_fte"], idle["status"]) == (0.0, "Surplus")
    assert len(gap) == 4 * 2  # every site-role on every month, other scenarios ignored


def test_hiring_plan_and_sensitivity(gap) -> None:
    table = gap.reset_index()
    plan = hiring_plan(table, part_time_threshold=0.5, spike_max_months=3).set_index(
        ["site", "role"]
    )
    nurse = plan.loc[("ALB", "Study Nurse")]
    assert nurse["peak_required_fte"] == 3.2
    assert nurse["hiring_need_at_peak"] == 2
    assert nurse["first_deficit_month"] == "2027-01"
    assert nurse["action"] == "Overtime or temporary staff"  # one month in deficit
    assert plan.loc[("BRS", "Lab Technician"), "action"] == "Part-time or shared cover"
    assert plan.loc[("ALB", "Pharmacist"), "action"] == "No action"
    assert plan.index[0] == ("ALB", "Study Nurse")  # biggest need first

    sens = productivity_sensitivity(table, 0.10).set_index(["site", "role"])
    nurse = sens.loc[("ALB", "Study Nurse")]
    assert nurse["peak_fte_better"] == pytest.approx(3.2 / 1.1, abs=1e-3)
    assert nurse["peak_fte_worse"] == pytest.approx(3.2 / 0.9, abs=1e-3)
    assert nurse["fte_short_worse"] > nurse["fte_short_base"] > nurse["fte_short_better"]
    assert nurse["hiring_need_worse"] >= nurse["hiring_need_base"] >= nurse["hiring_need_better"]
    assert hiring_plan(table.iloc[0:0]).empty


def test_validate_headcount(config) -> None:
    raw = frame(
        [
            ("ALB", "Study Nurse", 1.0),
            ("ALB Norte", "Study Nurse", 1.5),  # second location, same site and role
            ("ALB", "Research Assistant", 2.0),  # HR title without a capacity role
            ("ALB", "Study Nurses", 1.0),  # typo: a suggestion is offered
            ("XYZ", "Study Nurse", 1.0),
            ("BRS", "Pharmacist", -1.0),
        ],
        "site role headcount_fte",
    )
    issues = IssueLog()
    staff = validate_headcount(raw, config, issues)
    assert staff.values.tolist() == [["ALB", "Study Nurse", 2.5]]
    assert issues.count("Unknown role in headcount") == 2
    assert issues.count("Unknown site in headcount") == 1
    assert issues.count("Invalid headcount") == 1
    typo = issues.to_frame().query("role == 'Study Nurses'").iloc[0]
    assert typo["suggestion"] == "Study Nurse"


def test_full_gap_run(gap_run, config) -> None:
    gap = gap_run.gap
    pairs = gap[["site", "role"]].drop_duplicates()
    assert len(gap) == len(pairs) * gap["month"].nunique()
    assert set(gap["status"]) <= {"No demand", "Deficit", "At risk", "Surplus", "OK"}
    assert gap_run.scenario == config.rules.base_scenario
    actions = set(gap_run.hiring["action"])
    assert {"Hire", "Part-time or shared cover"} <= actions
    hires = gap_run.hiring[gap_run.hiring["action"] == "Hire"]
    assert (hires["months_in_deficit"] > config.rules.spike_max_months).all()
    rank = gap_run.hiring["action"].map({action: i for i, action in enumerate(ACTIONS)})
    assert rank.notna().all()
    assert rank.is_monotonic_increasing  # hires first, "No action" last
    research = gap_run.plan_run.issues.to_frame().query("role == 'Research Assistant'")
    assert len(research) == 1  # reported, not counted
