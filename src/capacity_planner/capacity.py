"""From planned activities to full-time equivalents (FTE).

For every planned activity, role and month::

    hours        = quantity x minutes / 60
    person_days  = hours / workday_hours            (workday length of the site's country)
    FTE          = person_days / business_days      (business days of that site-month)

FTE is therefore the number of people who would be busy every business day of the
month doing only that work. Summing FTE over activities is valid because, within a
site and month, every row shares the same denominator.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import pandas as pd

from .config import Config
from .issues import IssueLog
from .keys import activity_keys, clean_series

log = logging.getLogger(__name__)

PLAN_COLUMNS = [
    "scenario",
    "month",
    "site",
    "study",
    "activity",
    "key",
    "activity_type",
    "study_status",
    "quantity",
]
DETAIL_COLUMNS = [
    "scenario",
    "month",
    "site",
    "study",
    "activity",
    "activity_type",
    "role",
    "quantity",
    "minutes",
    "hours",
    "workday_hours",
    "business_days",
    "fte",
]


def fte(quantity: float, minutes: float, workday_hours: float, business_days: float) -> float:
    """FTE needed for ``quantity`` activities of ``minutes`` each in one site-month.

    >>> round(fte(20, 45, 8, 20), 5)   # 15 h -> 1.875 person-days -> / 20 days
    0.09375
    """
    if business_days <= 0 or workday_hours <= 0:
        raise ValueError("business_days and workday_hours must be positive")
    return quantity * minutes / 60 / workday_hours / business_days


def prepare_plan(
    plan: pd.DataFrame,
    studies: pd.DataFrame,
    master: pd.DataFrame,
    config: Config,
    issues: IssueLog,
    scenarios: Sequence[str] | None = None,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Clean the plan and keep only the rows that can consume staff.

    Rows are removed - and reported - when the scenario or site is unknown, the
    quantity is not positive, the month is outside the planning horizon or the study's
    status is excluded (e.g. *Cancelled*). Planned activities missing from the master
    data are kept but reported.

    Returns:
        ``(clean_plan, stats)`` where ``stats`` counts the rows by outcome.
    """
    wanted = config.resolve_scenarios(list(scenarios) if scenarios is not None else None)
    rules = config.rules
    df = plan.copy()
    for column in ("scenario", "site", "study", "activity"):
        df[column] = clean_series(df[column])
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    df["key"] = activity_keys(df["study"], df["activity"])
    stats: dict[str, int] = {"plan_rows_in": len(df)}

    unknown_scenario = ~df["scenario"].isin(list(rules.scenarios))
    for scenario, group in df[unknown_scenario].groupby("scenario", sort=True):
        issues.add(
            "Unknown scenario in plan",
            rows=len(group),
            quantity=float(group["quantity"].sum()),
            detail=f"Scenario '{scenario}' is not configured; its rows are ignored.",
            fix_in="plan.csv",
        )
    not_selected = ~unknown_scenario & ~df["scenario"].isin(wanted)
    codes = config.map_sites(df["site"])
    unknown_site = ~unknown_scenario & ~not_selected & codes.isna()
    for site, group in df[unknown_site].groupby("site", sort=True):
        issues.add(
            "Unknown site in plan",
            site=str(site),
            rows=len(group),
            quantity=float(group["quantity"].sum()),
            detail="Not a configured site code, site name or location; rows ignored.",
            fix_in="plan.csv / configuration",
        )
    df["site"] = codes.where(codes.notna(), df["site"])
    base = ~(unknown_scenario | not_selected | unknown_site)
    non_positive = base & ~(df["quantity"] > 0)
    if non_positive.any():
        issues.add(
            "Non-positive planned quantity",
            severity="info",
            rows=int(non_positive.sum()),
            detail="Rows with quantity <= 0 or empty carry no workload and are skipped.",
            fix_in="plan.csv",
        )
    outside = base & ~non_positive & ~df["month"].between(rules.horizon_start, rules.horizon_end)
    if outside.any():
        issues.add(
            "Month outside planning horizon",
            severity="info",
            rows=int(outside.sum()),
            quantity=float(df.loc[outside, "quantity"].sum()),
            detail=f"Only {rules.horizon_start}..{rules.horizon_end} is planned.",
            fix_in="configuration ([planning] horizon)",
        )

    status = studies.assign(study=clean_series(studies["study"]))[["study", "status"]]
    status = status.drop_duplicates("study").rename(columns={"status": "study_status"})
    df = df.merge(status, on="study", how="left")
    kept = base & ~non_positive & ~outside
    excluded = kept & df["study_status"].isin(list(rules.excluded_study_statuses))
    for (study, scenario), group in df[excluded].groupby(["study", "scenario"], sort=True):
        issues.add(
            "Excluded study status",
            study=str(study),
            rows=len(group),
            quantity=float(group["quantity"].sum()),
            detail=(
                f"Study is '{group['study_status'].iloc[0]}' but still has {scenario} plan "
                "rows; they are not staffed."
            ),
            fix_in="plan.csv (scenario sheet)",
        )
    unknown_study = kept & ~excluded & df["study_status"].isna()
    for study, group in df[unknown_study].groupby("study", sort=True):
        issues.add(
            "Study not in study list",
            study=str(study),
            rows=len(group),
            quantity=float(group["quantity"].sum()),
            detail="Status unknown, so the rows are kept; add the study to studies.csv.",
            fix_in="studies.csv",
        )

    master_types = master.assign(key=activity_keys(master["study"], master["activity"]))
    master_types = master_types.drop_duplicates("key")[["key", "activity_type"]]
    df = df.merge(master_types, on="key", how="left")
    clean = df[kept & ~excluded].copy()
    not_in_master = clean["activity_type"].isna()
    for (study, activity), group in clean[not_in_master].groupby(["study", "activity"]):
        issues.add(
            "Planned activity not in master data",
            study=str(study),
            activity=str(activity),
            rows=len(group),
            quantity=float(group["quantity"].sum()),
            detail="Kept, but add it to the master data so it is validated and typed.",
            fix_in="master_activities.csv",
        )
    clean["activity_type"] = clean["activity_type"].fillna("Unknown")
    clean["study_status"] = clean["study_status"].fillna("Unknown")

    stats.update(
        {
            "unknown_scenario": int(unknown_scenario.sum()),
            "scenario_not_selected": int(not_selected.sum()),
            "unknown_site": int(unknown_site.sum()),
            "non_positive_quantity": int(non_positive.sum()),
            "outside_horizon": int(outside.sum()),
            "excluded_status": int(excluded.sum()),
            "plan_rows_used": len(clean),
        }
    )
    log.info("Plan: %d of %d rows usable", len(clean), len(df))
    return clean[PLAN_COLUMNS].reset_index(drop=True), stats


def compute_fte(
    plan: pd.DataFrame,
    standards: pd.DataFrame,
    calendar: pd.DataFrame,
    config: Config,
    issues: IssueLog | None = None,
) -> pd.DataFrame:
    """Detail table: one row per scenario, month, site, activity and role, with its FTE.

    Plan rows without a standard simply do not appear here (they are reported by
    :func:`capacity_planner.standards.report_missing_standards`). Site-months without
    business days get ``fte = NaN`` and an issue.
    """
    detail = plan.merge(standards[["site", "key", "role", "minutes"]], on=["site", "key"])
    detail = detail.merge(
        calendar[["site", "month", "business_days", "workday_hours"]],
        on=["site", "month"],
        how="left",
    )
    no_days = detail["business_days"].isna() | (detail["business_days"] <= 0)
    if no_days.any() and issues is not None:
        for (site, month), group in detail[no_days].groupby(["site", "month"], sort=True):
            issues.add(
                "No business days",
                severity="error",
                site=str(site),
                rows=len(group),
                detail=f"{month} has no business days in the calendar; FTE left empty.",
                fix_in="configuration (closures) / calendar",
            )
    detail["hours"] = detail["quantity"] * detail["minutes"] / 60.0
    days = detail["business_days"].where(~no_days)
    detail["fte"] = detail["hours"] / detail["workday_hours"] / days
    detail = _ordered(detail, config)
    return detail[DETAIL_COLUMNS].reset_index(drop=True)


def _ordered(frame: pd.DataFrame, config: Config) -> pd.DataFrame:
    scenario_rank = {s: i for i, s in enumerate(config.rules.scenarios)}
    role_rank = {r: i for i, r in enumerate(config.roles)}
    ranked = frame.assign(
        _scenario=frame["scenario"].map(scenario_rank),
        _role=frame["role"].map(role_rank),
    )
    ranked = ranked.sort_values(
        ["_scenario", "month", "site", "study", "activity", "_role"], kind="stable"
    )
    return ranked.drop(columns=["_scenario", "_role"])


def summarize(detail: pd.DataFrame, by: Sequence[str]) -> pd.DataFrame:
    """Sum hours and FTE by the given columns (never sums quantities across roles)."""
    grouped = detail.groupby(list(by), as_index=False, sort=True)[["hours", "fte"]].sum()
    grouped["fte"] = grouped["fte"].astype("float64")
    return grouped


def peak(frame: pd.DataFrame, by: Sequence[str], value: str = "fte") -> pd.DataFrame:
    """Highest ``value`` per group and the first month it is reached."""
    ordered = frame.sort_values([*by, value, "month"], ascending=[True] * len(by) + [False, True])
    top = ordered.groupby(list(by), as_index=False, sort=True).head(1)
    return top[[*by, "month", value]].rename(
        columns={"month": "peak_month", value: f"peak_{value}"}
    )


def coverage_stats(plan: pd.DataFrame, standards: pd.DataFrame) -> dict[str, float]:
    """Planned quantity with and without a time standard at its site (all scenarios)."""
    covered = standards[["site", "key"]].drop_duplicates()
    staffed = float(plan.merge(covered, on=["site", "key"])["quantity"].sum())
    total = float(plan["quantity"].sum())
    return {
        "planned_quantity": round(total, 2),
        "staffed_quantity": round(staffed, 2),
        "unstaffed_quantity": round(total - staffed, 2),
        "staffed_share": round(staffed / total, 4) if total else 1.0,
    }
