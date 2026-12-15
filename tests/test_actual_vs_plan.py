from __future__ import annotations

import math
from datetime import date

import pytest
from helpers import frame

from capacity_planner.actual_vs_plan import (
    ACTUAL,
    NETWORK,
    UnifiedSeries,
    cutoff_month,
    prepare_actuals,
    seam_check,
    summary_by_site,
    unify_actual_and_plan,
)
from capacity_planner.issues import IssueLog

ACTUALS = frame(
    [
        ("2026-09", "ALB", "ATLAS-301", "Visit 1", 10.0),
        ("2026-11", "ALB", "ATLAS-301", "Visit 1", 12.0),
        ("2026-12", "ALB", "ATLAS-301", "Visit 1", 99.0),  # after the cut-off: not used
    ],
    "month site study activity quantity",
)
PLAN = frame(
    [
        ("Conservative", "2026-11", "ALB", "ATLAS-301", "Visit 1", 50.0),  # before: not used
        ("Conservative", "2026-12", "ALB", "ATLAS-301", "Visit 1", 13.0),
        ("Conservative", "2027-01", "ALB", "ATLAS-301", "Visit 1", 14.0),
        ("Optimistic", "2026-12", "ALB", "ATLAS-301", "Visit 1", 15.0),
        ("Pessimistic", "2027-01", "ALB", "ATLAS-301", "Visit 1", 5.0),
    ],
    "scenario month site study activity quantity",
)


@pytest.mark.parametrize("value", ["2026-11-30", "2026-11", date(2026, 11, 30)])
def test_cutoff_month(value: object) -> None:
    assert cutoff_month(value) == "2026-11"


def test_actuals_once_then_each_scenario() -> None:
    unified = unify_actual_and_plan(ACTUALS, PLAN, "2026-11-30", ["Conservative", "Optimistic"])
    data = unified.data
    actual = data[data["series"] == ACTUAL]
    assert actual["month"].tolist() == ["2026-09", "2026-11"]
    assert actual["quantity"].sum() == 22  # the December actual is not counted
    planned = data[data["series"] != ACTUAL]
    assert (planned["month"] > "2026-11").all()
    assert set(planned["series"]) == {"Conservative", "Optimistic"}  # Pessimistic not chosen
    assert planned["quantity"].sum() == 13 + 14 + 15
    missing = unified.missing_months.values.tolist()
    assert ["Actual", "2026-10"] in missing
    assert ["Optimistic", "2027-01"] in missing

    table = summary_by_site(unified)
    assert list(table.columns) == ["site", "month", ACTUAL, "Plan Conservative", "Plan Optimistic"]
    plan_cols = ["Plan Conservative", "Plan Optimistic"]
    both = table[ACTUAL].notna() & table[plan_cols].notna().any(axis=1)
    assert not both.any()  # a month is either actual or plan, never both
    assert table["site"].iloc[-1] == NETWORK


def test_prepare_actuals_maps_locations(config) -> None:
    raw = frame(
        [
            ("2026-10", "ALB Norte", "ATLAS-301", "Visit 1", 3.0),
            ("2026-10", "CMB Temporal", "EMBER-404", "Weekly Remote Contact", 2.0),
            ("2026-10", "BRS", "ATLAS-301", "Visit 1", 0.0),
        ],
        "month site study activity quantity",
    )
    issues = IssueLog()
    kept = prepare_actuals(raw, config, issues)
    assert kept[["site", "quantity"]].values.tolist() == [["ALB", 3.0]]
    assert issues.count("Unknown site in actuals") == 1
    assert issues.count("Non-positive actual quantity", severity="info") == 1


def test_seam_check_flags() -> None:
    data = frame(
        [
            (ACTUAL, "Actual", "2026-11", "ALB", "S", "A", 30.0),
            ("Conservative", "Plan", "2026-12", "ALB", "S", "A", 31.0),
            (ACTUAL, "Actual", "2026-11", "BRS", "S", "A", 30.0),
            ("Conservative", "Plan", "2026-12", "BRS", "S", "A", 60.0),
            ("Conservative", "Plan", "2026-12", "EVA", "S", "A", 9.0),
            (ACTUAL, "Actual", "2026-11", "DUN", "S", "A", 0.0),
        ],
        "series source month site study activity quantity",
    )
    unified = UnifiedSeries(
        data=data, cutoff="2026-11", scenarios=["Conservative"], missing_months=data.iloc[0:0]
    )
    seam = seam_check(unified, months=1, tolerance=0.25).set_index("site")
    assert seam.loc["ALB", "flag"] == "OK"
    assert seam.loc["BRS", "flag"] == "Check plan"
    assert seam.loc["BRS", "change"] == pytest.approx(1.0)
    assert seam.loc["EVA", "flag"] == "No actuals"  # a new site: no infinite change
    assert seam.loc["DUN", "flag"] == "No activity"
    assert math.isnan(seam.loc["EVA", "change"])
    assert NETWORK in seam.index


def test_full_run_has_no_double_counting(avp_run) -> None:
    data = avp_run.unified.data
    assert avp_run.unified.cutoff == "2026-11"
    assert (data.loc[data["series"] == ACTUAL, "month"] <= "2026-11").all()
    assert (data.loc[data["series"] != ACTUAL, "month"] > "2026-11").all()
    summary = avp_run.summary
    plan_cols = [c for c in summary.columns if c.startswith("Plan ")]
    assert len(plan_cols) == 3
    assert not (summary[ACTUAL].notna() & summary[plan_cols].notna().any(axis=1)).any()
    network = summary[summary["site"] == NETWORK].set_index("month")[ACTUAL].dropna()
    sites = summary[summary["site"] != NETWORK].groupby("month")[ACTUAL].sum(min_count=1)
    assert network.to_dict() == pytest.approx(sites.dropna().to_dict())
    assert "EVA" not in set(data.loc[data["series"] == ACTUAL, "site"])  # plan-only site
    issues = avp_run.issues.to_frame()
    stray = issues[issues["issue_type"] == "Unknown site in actuals"]
    assert stray["site"].tolist() == ["CMB Temporal"]
    seam = avp_run.seam.set_index(["site", "scenario"])
    assert seam.loc[("EVA", "Conservative"), "flag"] == "No actuals"
