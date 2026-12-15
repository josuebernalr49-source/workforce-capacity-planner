"""End-to-end runs shared by the CLI and the notebook.

Each ``run_*`` function takes validated inputs and the configuration and returns a small
result object with every table it produced plus the pending-issues log, so callers can
print, chart or export the results without re-computing anything.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

import pandas as pd

from .actual_vs_plan import (
    UnifiedSeries,
    prepare_actuals,
    seam_check,
    summary_by_site,
    unify_actual_and_plan,
)
from .business_days import business_days_table, compare_calendars
from .capacity import compute_fte, coverage_stats, prepare_plan, summarize
from .config import Config
from .gap import gap_analysis, hiring_plan, productivity_sensitivity, validate_headcount
from .inputs import Inputs
from .issues import IssueLog
from .standards import report_missing_standards, resolve_standards

log = logging.getLogger(__name__)


@dataclass
class PlanRun:
    """Result of :func:`run_plan`."""

    scenarios: list[str]
    calendar: pd.DataFrame
    plan: pd.DataFrame
    standards: pd.DataFrame
    missing_standards: pd.DataFrame
    detail: pd.DataFrame
    issues: IssueLog
    stats: dict[str, float] = field(default_factory=dict)
    seconds: float = 0.0

    def fte_by_site_role(self) -> pd.DataFrame:
        """Monthly FTE per scenario, site and role."""
        return summarize(self.detail, ["scenario", "site", "role", "month"])

    def fte_by_site(self) -> pd.DataFrame:
        """Monthly FTE per scenario and site (all roles)."""
        return summarize(self.detail, ["scenario", "site", "month"])

    def fte_by_scenario(self) -> pd.DataFrame:
        """Monthly FTE per scenario for the whole network."""
        return summarize(self.detail, ["scenario", "month"])


@dataclass
class GapRun:
    """Result of :func:`run_gap`."""

    scenario: str
    plan_run: PlanRun
    headcount: pd.DataFrame
    gap: pd.DataFrame
    hiring: pd.DataFrame
    sensitivity: pd.DataFrame


@dataclass
class ActualVsPlanRun:
    """Result of :func:`run_actual_vs_plan`."""

    unified: UnifiedSeries
    summary: pd.DataFrame
    seam: pd.DataFrame
    issues: IssueLog


@dataclass
class CalendarRun:
    """Result of :func:`run_calendar`."""

    calendar: pd.DataFrame
    differences: pd.DataFrame | None = None
    unknown_manual_sites: list[str] = field(default_factory=list)


def run_plan(inputs: Inputs, config: Config, scenarios: Sequence[str] | None = None) -> PlanRun:
    """Validate the plan and the time standards, build the calendar and compute FTE."""
    started = time.perf_counter()
    issues = IssueLog()
    inputs.log_problems(issues)
    chosen = config.resolve_scenarios(list(scenarios) if scenarios is not None else None)
    plan, stats = prepare_plan(
        inputs.plan, inputs.studies, inputs.master_activities, config, issues, chosen
    )
    standards, unmatched = resolve_standards(
        inputs.time_standards, inputs.master_activities, config, issues
    )
    missing = report_missing_standards(
        plan, standards, unmatched, config.rules.base_scenario, issues
    )
    calendar = business_days_table(config, config.rules.horizon_start, config.rules.horizon_end)
    detail = compute_fte(plan, standards, calendar, config, issues)
    stats.update(coverage_stats(plan, standards))
    stats["detail_rows"] = len(detail)
    seconds = time.perf_counter() - started
    log.info("Plan computed in %.2f s: %d detail rows", seconds, len(detail))
    return PlanRun(
        scenarios=chosen,
        calendar=calendar,
        plan=plan,
        standards=standards,
        missing_standards=missing,
        detail=detail,
        issues=issues,
        stats=stats,
        seconds=seconds,
    )


def run_gap(inputs: Inputs, config: Config, scenario: str | None = None) -> GapRun:
    """Compare one scenario's FTE with the current headcount (base scenario by default)."""
    chosen = config.resolve_scenarios(scenario or config.rules.base_scenario)[0]
    plan_run = run_plan(inputs, config, [chosen])
    headcount = validate_headcount(inputs.require("headcount"), config, plan_run.issues)
    gap = gap_analysis(plan_run.fte_by_site_role(), headcount, config, chosen)
    rules = config.rules
    return GapRun(
        scenario=chosen,
        plan_run=plan_run,
        headcount=headcount,
        gap=gap,
        hiring=hiring_plan(gap, rules.part_time_threshold, rules.spike_max_months),
        sensitivity=productivity_sensitivity(gap, rules.productivity_sensitivity),
    )


def run_actual_vs_plan(
    inputs: Inputs, config: Config, cutoff: str, scenarios: Sequence[str] | None = None
) -> ActualVsPlanRun:
    """Unified monthly series: actuals up to ``cutoff``, then each chosen scenario."""
    issues = IssueLog()
    inputs.log_problems(issues)
    chosen = config.resolve_scenarios(list(scenarios) if scenarios is not None else None)
    plan, _ = prepare_plan(
        inputs.plan, inputs.studies, inputs.master_activities, config, issues, chosen
    )
    actuals = prepare_actuals(inputs.require("actuals"), config, issues)
    unified = unify_actual_and_plan(actuals, plan, cutoff, chosen)
    for series, group in unified.missing_months.groupby("series", sort=False):
        months = group["month"].tolist()
        shown = ", ".join(months[:6]) + (" ..." if len(months) > 6 else "")
        issues.add(
            "Month without data",
            severity="info",
            rows=len(months),
            detail=f"{series}: no rows for {len(months)} month(s): {shown}",
            fix_in="actuals.csv" if series == "Actual" else "plan.csv",
        )
    rules = config.rules
    return ActualVsPlanRun(
        unified=unified,
        summary=summary_by_site(unified),
        seam=seam_check(unified, rules.seam_months, rules.seam_tolerance),
        issues=issues,
    )


def run_calendar(
    config: Config, start: str, end: str, manual: pd.DataFrame | None = None
) -> CalendarRun:
    """Business days per site and month, optionally compared with a manual sheet."""
    calendar = business_days_table(config, start, end)
    if manual is None:
        return CalendarRun(calendar=calendar)
    codes = config.map_sites(manual["site"])
    unknown = sorted(set(manual.loc[codes.isna(), "site"].astype(str)))
    if unknown:
        log.warning("Manual calendar: unknown site(s) %s are not compared", ", ".join(unknown))
    mapped = manual.loc[codes.notna()].assign(site=codes[codes.notna()])
    return CalendarRun(
        calendar=calendar,
        differences=compare_calendars(calendar, mapped),
        unknown_manual_sites=unknown,
    )
