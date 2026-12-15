"""Required FTE versus current headcount: gaps, hiring needs and sensitivity.

* ``gap_fte = required - headcount`` (positive = deficit, negative = surplus)
* ``utilization = required / headcount``
* ``hiring_need = ceil(gap_fte)`` when the gap is positive, else 0
* status: *Deficit* (required > headcount), *At risk* (utilization >= at-risk band),
  *Surplus* (utilization < surplus band), *OK* otherwise, *No demand* (nothing
  required and nobody assigned)

Roles are never netted against each other: a nurse deficit is not covered by a
data-entry surplus.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .config import Config
from .issues import IssueLog
from .keys import clean_series
from .standards import suggest_name

GAP_COLUMNS = [
    "scenario",
    "site",
    "role",
    "month",
    "required_fte",
    "headcount_fte",
    "gap_fte",
    "utilization",
    "hiring_need",
    "status",
]
_EPS = 1e-9
ACTIONS = ("Hire", "Overtime or temporary staff", "Part-time or shared cover", "No action")


def hiring_need(gap_fte: float) -> int:
    """People to hire to close a gap: ``ceil(gap)`` when positive, otherwise 0.

    >>> hiring_need(1.2), hiring_need(2.0), hiring_need(-0.5)
    (2, 2, 0)
    """
    return math.ceil(gap_fte - _EPS) if gap_fte > _EPS else 0


def validate_headcount(headcount: pd.DataFrame, config: Config, issues: IssueLog) -> pd.DataFrame:
    """Map sites, check roles and sum the headcount per site and role.

    Rows with an unknown site or role (e.g. an HR job title with no capacity role) or a
    negative headcount are dropped and reported. Several rows for the same site and role
    (one per person, say) are added up.
    """
    df = headcount.assign(
        site=clean_series(headcount["site"]),
        role=clean_series(headcount["role"]),
        headcount_fte=pd.to_numeric(headcount["headcount_fte"], errors="coerce"),
    )
    codes = config.map_sites(df["site"])
    unknown_site = codes.isna()
    for site, group in df[unknown_site].groupby("site", sort=True):
        issues.add(
            "Unknown site in headcount",
            site=str(site),
            rows=len(group),
            quantity=float(group["headcount_fte"].sum()),
            detail="Not a configured site code, site name or location; rows ignored.",
            fix_in="headcount.csv",
        )
    df = df.assign(site=codes.where(~unknown_site, df["site"]))
    unknown_role = ~unknown_site & ~df["role"].isin(list(config.roles))
    for (site, role), group in df[unknown_role].groupby(["site", "role"], sort=True):
        hint = suggest_name(str(role), config.roles, config.rules.similarity_threshold)
        issues.add(
            "Unknown role in headcount",
            site=str(site),
            role=str(role),
            rows=len(group),
            quantity=float(group["headcount_fte"].sum()),
            detail="Job title without a capacity role; this headcount is not counted.",
            fix_in="headcount.csv (map the title to a role)",
            suggestion=hint[0] if hint else "",
            similarity=hint[1] if hint else None,
        )
    invalid = ~unknown_site & ~unknown_role & ~(df["headcount_fte"] >= 0)
    for row in df[invalid].itertuples(index=False):
        issues.add(
            "Invalid headcount",
            site=row.site,
            role=row.role,
            rows=1,
            detail="Headcount must be a number >= 0.",
            fix_in="headcount.csv",
        )
    valid = df[~(unknown_site | unknown_role | invalid)]
    return valid.groupby(["site", "role"], as_index=False)["headcount_fte"].sum()


def _status(required: pd.Series, headcount: pd.Series, config: Config) -> np.ndarray:
    utilization = required / headcount.where(headcount > 0)
    rules = config.rules
    return np.select(
        [
            (required <= _EPS) & (headcount <= _EPS),
            required > headcount + _EPS,
            utilization >= rules.utilization_at_risk,
            utilization < rules.utilization_surplus,
        ],
        ["No demand", "Deficit", "At risk", "Surplus"],
        default="OK",
    )


def gap_analysis(
    fte_by_role: pd.DataFrame,
    headcount: pd.DataFrame,
    config: Config,
    scenario: str,
) -> pd.DataFrame:
    """Monthly gap per site and role for one scenario.

    Args:
        fte_by_role: ``scenario, site, role, month, fte`` (see ``capacity.summarize``).
        headcount: ``site, role, headcount_fte``.
        config: role order and utilization bands.
        scenario: which plan scenario to compare against the headcount.
    """
    required = fte_by_role.loc[
        fte_by_role["scenario"] == scenario, ["site", "role", "month", "fte"]
    ]
    staff = headcount.assign(
        site=clean_series(headcount["site"]), role=clean_series(headcount["role"])
    )
    staff = staff.groupby(["site", "role"], as_index=False)["headcount_fte"].sum()
    months = pd.DataFrame({"month": sorted(required["month"].unique())})
    pairs = pd.concat([required[["site", "role"]], staff[["site", "role"]]]).drop_duplicates()
    pairs = pairs[pairs["site"].isin(list(config.sites))]
    grid = pairs.merge(months, how="cross")
    table = grid.merge(required, on=["site", "role", "month"], how="left").merge(
        staff, on=["site", "role"], how="left"
    )
    table = table.rename(columns={"fte": "required_fte"})
    table["required_fte"] = table["required_fte"].fillna(0.0).astype("float64")
    table["headcount_fte"] = table["headcount_fte"].fillna(0.0).astype("float64")
    table["gap_fte"] = table["required_fte"] - table["headcount_fte"]
    table["utilization"] = table["required_fte"] / table["headcount_fte"].where(
        table["headcount_fte"] > 0
    )
    table["hiring_need"] = np.ceil((table["gap_fte"] - _EPS).clip(lower=0)).astype("int64")
    table["status"] = _status(table["required_fte"], table["headcount_fte"], config)
    table["scenario"] = scenario
    role_rank = {r: i for i, r in enumerate(config.roles)}
    table = table.assign(_role=table["role"].map(role_rank)).sort_values(
        ["site", "_role", "month"], kind="stable"
    )
    return table[GAP_COLUMNS].reset_index(drop=True)


def staffing_action(
    peak_gap_fte: float,
    months_in_deficit: int,
    part_time_threshold: float,
    spike_max_months: int,
) -> str:
    """Advice for one site and role. ``ceil`` alone would turn a 0.1 FTE gap into a hire.

    >>> staffing_action(1.4, 10, 0.5, 3), staffing_action(1.4, 2, 0.5, 3)
    ('Hire', 'Overtime or temporary staff')
    >>> staffing_action(0.2, 10, 0.5, 3), staffing_action(0.0, 0, 0.5, 3)
    ('Part-time or shared cover', 'No action')
    """
    if months_in_deficit == 0 or peak_gap_fte <= _EPS:
        return "No action"
    if peak_gap_fte < part_time_threshold:
        return "Part-time or shared cover"
    if months_in_deficit <= spike_max_months:
        return "Overtime or temporary staff"
    return "Hire"


def hiring_plan(
    gap: pd.DataFrame, part_time_threshold: float = 0.5, spike_max_months: int = 3
) -> pd.DataFrame:
    """One row per site and role: peak requirement, when it happens and what to do.

    ``first_deficit_month`` tells *when* the hire must be on board; ``months_in_deficit``
    tells whether the need is a spike (overtime or temporary staff) or structural (hire);
    a small peak gap is better covered part-time or by sharing staff between sites. Rows
    are ordered by action (hires first), then by the size and length of the need.
    """
    rows = []
    for (scenario, site, role), group in gap.groupby(["scenario", "site", "role"], sort=False):
        top = group.sort_values(["required_fte", "month"], ascending=[False, True]).iloc[0]
        deficit = group[group["status"] == "Deficit"]
        peak_gap = float(top["required_fte"]) - float(top["headcount_fte"])
        rows.append(
            {
                "scenario": scenario,
                "site": site,
                "role": role,
                "headcount_fte": float(top["headcount_fte"]),
                "peak_required_fte": round(float(top["required_fte"]), 3),
                "peak_month": top["month"],
                "peak_gap_fte": round(peak_gap, 3),
                "hiring_need_at_peak": hiring_need(peak_gap),
                "first_deficit_month": deficit["month"].min() if not deficit.empty else "",
                "months_in_deficit": len(deficit),
                "avg_utilization": round(float(group["utilization"].mean()), 3)
                if group["utilization"].notna().any()
                else float("nan"),
                "action": staffing_action(
                    peak_gap, len(deficit), part_time_threshold, spike_max_months
                ),
            }
        )
    plan = pd.DataFrame(rows)
    if plan.empty:
        return plan
    rank = {action: i for i, action in enumerate(ACTIONS)}
    ordered = plan.assign(_rank=plan["action"].map(rank)).sort_values(
        ["_rank", "hiring_need_at_peak", "peak_gap_fte", "site"],
        ascending=[True, False, False, True],
        kind="stable",
    )
    return ordered.drop(columns="_rank").reset_index(drop=True)


def productivity_sensitivity(gap: pd.DataFrame, change: float) -> pd.DataFrame:
    """Peak FTE and hiring need if productivity is ``change`` better or worse.

    Better productivity means activities take ``minutes / (1 + change)``; worse means
    ``minutes / (1 - change)``. FTE scales linearly with minutes.
    """
    peaks = gap.groupby(["scenario", "site", "role"], as_index=False, sort=False).agg(
        headcount_fte=("headcount_fte", "first"), peak_fte=("required_fte", "max")
    )
    peaks["peak_fte_better"] = peaks["peak_fte"] / (1 + change)
    peaks["peak_fte_worse"] = peaks["peak_fte"] / (1 - change)
    for suffix, column in (
        ("base", "peak_fte"),
        ("better", "peak_fte_better"),
        ("worse", "peak_fte_worse"),
    ):
        short = (peaks[column] - peaks["headcount_fte"]).clip(lower=0)
        peaks[f"fte_short_{suffix}"] = short.round(3)
        peaks[f"hiring_need_{suffix}"] = [hiring_need(value) for value in short]
    for column in ("peak_fte", "peak_fte_better", "peak_fte_worse"):
        peaks[column] = peaks[column].round(3)
    return peaks
