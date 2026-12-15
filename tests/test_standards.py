from __future__ import annotations

import pandas as pd
import pytest
from helpers import frame

from capacity_planner.issues import IssueLog
from capacity_planner.standards import (
    report_missing_standards,
    resolve_standards,
    suggest_name,
)

MASTER = frame(
    [
        ("ATLAS-301", "Visit 1", "Scheduled visit"),
        ("ATLAS-301", "Visit 2", "Scheduled visit"),
        ("CORAL-205", "Infant Visit 2 (Month 2)", "Scheduled visit"),
    ],
    "study activity activity_type",
)


@pytest.fixture(scope="module")
def resolved(inputs, config):
    issues = IssueLog()
    standards, unmatched = resolve_standards(
        inputs.time_standards, inputs.master_activities, config, issues
    )
    return standards, unmatched, issues.to_frame()


def test_suggest_name() -> None:
    roles = ["Lab Technician", "Study Nurse"]
    name, ratio = suggest_name("Lab Tech", roles, 0.6)
    assert name == "Lab Technician"
    assert 0.6 <= ratio < 1
    assert suggest_name("Driver", roles, 0.6) is None


def test_injected_problems_are_reported(resolved) -> None:
    _, unmatched, issues = resolved
    by_type = issues.groupby("issue_type").size().to_dict()
    assert by_type["Zero minutes"] == 2
    assert by_type["Duplicate standard"] == 1
    assert by_type["Unknown role in time standards"] == 1
    role = issues[issues["issue_type"] == "Unknown role in time standards"].iloc[0]
    assert (role["role"], role["suggestion"]) == ("Lab Tech", "Lab Technician")
    names = set(unmatched["activity"])
    assert names == {"Infant Visit 2 - Month 2", "Ext. End"}
    coral = unmatched[unmatched["activity"] == "Infant Visit 2 - Month 2"].iloc[0]
    assert coral["suggestion"] == "Infant Visit 2 (Month 2)"


def test_formatting_noise_is_absorbed(resolved) -> None:
    standards, _, issues = resolved
    brs_ember = standards[(standards["site"] == "BRS") & (standards["study"] == "EMBER-404")]
    assert not brs_ember.empty  # "[P-0107] EMBER-404" was cleaned
    assert "atlas-301/visit 3" in set(standards.loc[standards["site"] == "ALB", "key"])
    assert "juniper-500/screening" in set(standards.loc[standards["site"] == "DUN", "key"])
    reported = set(issues["activity"])
    assert not {"Visit 3", "SCREENING", "Visit  3"} & reported


def test_duplicate_keeps_the_configured_policy(resolved) -> None:
    standards, _, _ = resolved
    nurse = standards[
        (standards["site"] == "ALB")
        & (standards["key"] == "lumen-118/visit 2")
        & (standards["role"] == "Study Nurse")
    ]
    assert nurse["minutes"].tolist() == [35]  # "max": never under-staff


def test_unknown_site_and_invalid_minutes(config) -> None:
    standards = frame(
        [
            ("Nowhere", "ATLAS-301", "Visit 1", "Study Nurse", 30),
            ("ALB", "ATLAS-301", "Visit 1", "Study Nurse", -5),
            ("ALB Norte", "ATLAS-301", "Visit 1", "Pharmacist", 10),
        ],
        "site study activity role minutes",
    )
    issues = IssueLog()
    resolved_std, unmatched = resolve_standards(standards, MASTER, config, issues)
    assert issues.count("Unknown site in time standards") == 1
    assert issues.count("Invalid minutes") == 1
    assert resolved_std[["site", "role", "minutes"]].values.tolist() == [["ALB", "Pharmacist", 10]]
    assert unmatched.empty


def test_missing_standards_point_at_the_misspelled_name(config) -> None:
    standards = frame(
        [
            ("ALB", "ATLAS-301", "Visit 1", "Study Nurse", 30),
            ("ALB", "CORAL-205", "Infant Visit 2 - Month 2", "Study Nurse", 25),
        ],
        "site study activity role minutes",
    )
    issues = IssueLog()
    resolved_std, unmatched = resolve_standards(standards, MASTER, config, issues)
    plan = frame(
        [
            ("Conservative", "2027-01", "ALB", "ATLAS-301", "Visit 1", "atlas-301/visit 1", 10.0),
            ("Conservative", "2027-01", "ALB", "ATLAS-301", "Visit 2", "atlas-301/visit 2", 4.0),
            ("Optimistic", "2027-01", "ALB", "ATLAS-301", "Visit 2", "atlas-301/visit 2", 6.0),
            (
                "Conservative",
                "2027-01",
                "ALB",
                "CORAL-205",
                "Infant Visit 2 (Month 2)",
                "coral-205/infant visit 2 (month 2)",
                3.0,
            ),
        ],
        "scenario month site study activity key quantity",
    )
    missing = report_missing_standards(plan, resolved_std, unmatched, "Conservative", issues)
    assert missing.set_index("activity")["quantity"].to_dict() == {
        "Infant Visit 2 (Month 2)": 3.0,
        "Visit 2": 4.0,  # base scenario quantity only
    }
    assert missing.set_index("activity")["rows"].to_dict()["Visit 2"] == 2
    errors = issues.to_frame().query("issue_type == 'Missing time standard'")
    assert set(errors["severity"]) == {"error"}
    coral = errors[errors["activity"] == "Infant Visit 2 (Month 2)"].iloc[0]
    assert coral["suggestion"] == "Rename 'Infant Visit 2 - Month 2' to 'Infant Visit 2 (Month 2)'"


def test_no_missing_standards_returns_empty_frame(config) -> None:
    issues = IssueLog()
    empty = report_missing_standards(
        pd.DataFrame(columns=["scenario", "site", "study", "activity", "key", "quantity"]),
        pd.DataFrame(columns=["site", "key"]),
        pd.DataFrame(columns=["site", "study", "activity", "suggestion", "similarity"]),
        "Conservative",
        issues,
    )
    assert empty.empty
    assert len(issues) == 0


def test_full_run_reports_five_missing_standards(plan_run) -> None:
    missing = plan_run.missing_standards
    found = set(zip(missing["site"], missing["activity"], strict=True))
    assert found == {
        ("EVA", "Visit 3"),
        ("EVA", "Visit 4"),
        ("BRS", "Unscheduled Visit"),
        ("CMB", "Infant Visit 2 (Month 2)"),
        ("ALB", "Extension End"),
    }
