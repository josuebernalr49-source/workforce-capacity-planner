"""Deterministic synthetic inputs for the fictional *Contoso Clinical Network*.

:func:`generate` builds every table the planner reads (``numpy`` seed 42 by default).
The model is deliberately simple and internally consistent, so actuals and plan line up:

* participants enroll at each site-study at a monthly rate, with a ramp-up for new
  studies and fewer enrollments in December and January;
* every enrolled participant follows the study's schedule: a *scheduled* activity happens
  ``offset`` months after enrollment, a *rate-based* activity (unscheduled visits, weekly
  remote contacts, data queries...) happens ``rate`` times per active participant-month;
* participants stay in the study month to month with probability ``RETENTION``.

History months (up to the 2026-11 cut-off) use realized enrollments and Poisson counts;
plan months use expected (fractional) values per scenario, built on top of the
participants already enrolled. Data-quality problems are injected on purpose (missing,
zero and duplicate time standards, misspelled names, an unknown role, an unparsable
number, an unknown location, an HR job title, a hand-typed calendar with mistakes) so the
validations have something to find.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .business_days import business_days_in_month, business_days_table, month_range
from .business_days import public_holidays as country_holidays
from .config import Config, load_config
from .inputs import save_tables

log = logging.getLogger(__name__)

SIMULATION_START = "2023-01"  # earlier cohorts still have visits in 2025
ACTUALS_START = "2025-01"
CUTOFF = "2026-11"
PLAN_START = "2026-12"
PLAN_END = "2031-12"
RETENTION = 0.985
WEEKS_PER_MONTH = 52 / 12
SCENARIO_RATE = {"Pessimistic": 0.75, "Conservative": 1.0, "Optimistic": 1.2}
PIPELINE_SHIFT = {"Pessimistic": 3, "Conservative": 0, "Optimistic": -1}
RUNNING_END_SHIFT = {"Pessimistic": -3, "Conservative": 0, "Optimistic": 3}
SEASONALITY = {12: 0.8, 1: 0.9}
RAMP_UP = (0.4, 0.7)

PI = "Principal Investigator"
SUB_I = "Sub-Investigator"
NURSE = "Study Nurse"
COORD = "Study Coordinator"
PHARM = "Pharmacist"
LAB = "Lab Technician"
DATA = "Data Entry Specialist"
CALL = "Call Center Agent"

SV, PC, UV = "Scheduled visit", "Phone contact", "Unscheduled visit"
AE, DQ, RF = "Adverse event (AE / SAE)", "Data query", "Remote follow-up"
FIRST, FOLLOW, LAST, EARLY = "First Activity", "Follow-up", "Last Activity", "Early Termination"

# Minutes per role for each kind of activity (before the site's own pace).
PROFILES: dict[str, dict[str, int]] = {
    "screening": {PI: 15, SUB_I: 40, NURSE: 45, COORD: 60, LAB: 20, DATA: 40},
    "dosing": {PI: 10, SUB_I: 25, NURSE: 45, COORD: 30, PHARM: 20, LAB: 15, DATA: 35},
    "follow_up": {SUB_I: 20, NURSE: 30, COORD: 25, LAB: 15, DATA: 30},
    "phone": {COORD: 5, DATA: 10, CALL: 15},
    "remote": {DATA: 4, CALL: 10},
    "unscheduled": {SUB_I: 25, NURSE: 30, COORD: 20, DATA: 25},
    "adverse_event": {PI: 15, SUB_I: 30, COORD: 20, DATA: 30},
    "delivery": {PI: 15, SUB_I: 30, NURSE: 50, COORD: 30, LAB: 20, DATA: 35},
    "infant": {SUB_I: 25, NURSE: 40, COORD: 25, LAB: 20, DATA: 30},
    "query": {COORD: 10, DATA: 15},
    "termination": {SUB_I: 20, NURSE: 20, COORD: 30, DATA: 30},
    "single": {SUB_I: 15, NURSE: 20, COORD: 15, DATA: 20},
}
SITE_PACE = {"ALB": 1.0, "BRS": 1.1, "CMB": 0.95, "DUN": 1.05, "EVA": 1.15}
# Current staff relative to today's workload (> 1 means some slack).
ROLE_STAFFING = {
    PI: 1.6,
    SUB_I: 1.15,
    NURSE: 1.05,
    COORD: 1.1,
    PHARM: 1.3,
    LAB: 1.15,
    DATA: 1.05,
    CALL: 1.3,
}
FIXED_TEAMS = {
    # DUN keeps the team of its finished study until the next one starts.
    "DUN": {PI: 1.0, SUB_I: 0.5, NURSE: 1.0, COORD: 1.0, LAB: 0.5, DATA: 0.5},
    # EVA is new: a small team hired ahead of its first study.
    "EVA": {PI: 0.5, SUB_I: 0.5, NURSE: 1.0, COORD: 1.0, DATA: 0.5},
}


@dataclass(frozen=True)
class Activity:
    """One activity of a study schedule."""

    name: str
    activity_type: str
    milestone: str
    profile: str
    offset: int | None = None  # scheduled: months after enrollment
    share: float = 1.0  # scheduled: share of participants who do it
    rate: float = 0.0  # rate-based: events per active participant-month
    window: tuple[int, int] = (0, 12)  # rate-based: months after enrollment


@dataclass(frozen=True)
class Study:
    """A study: design, status and schedule of activities."""

    design: str
    status: str
    activities: tuple[Activity, ...]


@dataclass(frozen=True)
class SiteStudy:
    """Enrollment of one study at one site."""

    site: str
    study: str
    rate: float  # participants per month at full speed
    start: str
    end: str
    kind: str  # running | pipeline | finished | paused | cancelled


def _visit(
    name: str,
    offset: int,
    profile: str = "follow_up",
    milestone: str = FOLLOW,
    share: float = 1.0,
    kind: str = SV,
) -> Activity:
    return Activity(name, kind, milestone, profile, offset=offset, share=share)


def _rated(
    name: str, kind: str, profile: str, rate: float, window: tuple[int, int] = (0, 12)
) -> Activity:
    milestone = EARLY if profile == "termination" else FOLLOW
    return Activity(name, kind, milestone, profile, rate=rate, window=window)


STUDIES: dict[str, Study] = {
    "ATLAS-301": Study(
        "Adult vaccine, Phase 3",
        "Backlog",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 1, "dosing"),
            _visit("Phone Call 1", 3, "phone", kind=PC),
            _visit("Visit 3", 6),
            _visit("Visit 4", 12, milestone=LAST),
            _rated("Unscheduled Visit", UV, "unscheduled", 0.05),
            _rated("AE Follow-up", AE, "adverse_event", 0.03),
            _rated("Data Query Resolution", DQ, "query", 0.35),
            _rated("Early Termination Visit", SV, "termination", 0.01),
        ),
    ),
    "BOREAL-102": Study(
        "Vaccine, Phase 1",
        "Finished",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 1, "dosing"),
            _visit("Final Visit", 6, milestone=LAST),
        ),
    ),
    "CORAL-205": Study(
        "Maternal immunization, Phase 3",
        "Backlog",
        (
            _visit("Maternal Screening", 0, "screening", FIRST),
            _visit("Maternal Visit 1", 0, "dosing"),
            _visit("Maternal Visit 2", 1),
            _visit("Delivery Visit", 3, "delivery"),
            _visit("Infant Visit 1 (Birth)", 3, "infant"),
            _visit("Infant Visit 2 (Month 2)", 5, "infant"),
            _visit("Infant Visit 3 (Month 6)", 9, "infant"),
            _visit("Infant Visit 4 (Month 12)", 15, "infant", LAST),
        ),
    ),
    "DUNE-110": Study(
        "Phase 2",
        "Finished",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 1),
            _visit("Visit 3", 3),
            _visit("Final Visit", 6, milestone=LAST),
        ),
    ),
    "EMBER-404": Study(
        "Observational surveillance (weekly remote contacts)",
        "Backlog",
        (
            _visit("Enrollment Visit", 0, "screening", FIRST),
            _rated("Weekly Remote Contact", RF, "remote", WEEKS_PER_MONTH, (1, 12)),
            _rated("Illness Visit", UV, "unscheduled", 0.08, (1, 12)),
            _visit("Month 6 Visit", 6),
            _visit("Final Visit", 12, milestone=LAST),
        ),
    ),
    "FJORD-220": Study(
        "Phase 3",
        "Pipeline",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 1, "dosing"),
            _visit("Visit 3", 3),
            _visit("Visit 4", 6),
            _visit("Phone Call 1", 9, "phone", kind=PC),
            _visit("End of Study Visit", 12, milestone=LAST),
        ),
    ),
    "GLACIER-150": Study(
        "Phase 2",
        "Cancelled",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 1),
            _visit("Visit 3", 3, milestone=LAST),
        ),
    ),
    "HARBOR-330": Study(
        "Phase 3 + open-label extension",
        "Backlog",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 2),
            _visit("Visit 3", 6),
            _visit("Extension Day 1", 12, "dosing", share=0.7),
            _visit("Extension Month 6", 18, share=0.7),
            _visit("Extension End", 24, milestone=LAST, share=0.7),
        ),
    ),
    "IRIS-012": Study(
        "Single-visit epidemiology study", "Finished", (_visit("Single Visit", 0, "single", FIRST),)
    ),
    "JUNIPER-500": Study(
        "Phase 3",
        "Pipeline",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 1),
            _visit("Visit 3", 4),
            _visit("Phone Call 1", 8, "phone", kind=PC),
            _visit("Final Visit", 12, milestone=LAST),
        ),
    ),
    "KESTREL-207": Study(
        "Phase 2",
        "Paused",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 1),
            _visit("Visit 3", 3),
            _visit("Final Visit", 6, milestone=LAST),
            _rated("Unscheduled Visit", UV, "unscheduled", 0.05, (0, 6)),
        ),
    ),
    "LUMEN-118": Study(
        "Phase 3",
        "Backlog",
        (
            _visit("Screening", 0, "screening", FIRST),
            _visit("Visit 1", 0, "dosing"),
            _visit("Visit 2", 1),
            _visit("Visit 3", 6),
            _visit("Final Visit", 12, milestone=LAST),
        ),
    ),
}

SITE_STUDIES: tuple[SiteStudy, ...] = (
    SiteStudy("ALB", "ATLAS-301", 80.0, "2024-03", "2028-06", "running"),
    SiteStudy("ALB", "CORAL-205", 24.0, "2025-01", "2028-06", "running"),
    SiteStudy("ALB", "FJORD-220", 40.0, "2027-02", "2030-06", "pipeline"),
    SiteStudy("ALB", "GLACIER-150", 20.0, "2027-03", "2028-02", "cancelled"),
    SiteStudy("ALB", "HARBOR-330", 20.0, "2024-01", "2026-12", "running"),
    SiteStudy("ALB", "LUMEN-118", 24.0, "2025-06", "2029-12", "running"),
    SiteStudy("BRS", "ATLAS-301", 30.0, "2024-06", "2028-06", "running"),
    SiteStudy("BRS", "EMBER-404", 5.0, "2024-09", "2030-12", "running"),
    SiteStudy("BRS", "FJORD-220", 18.0, "2027-04", "2030-06", "pipeline"),
    SiteStudy("BRS", "KESTREL-207", 14.0, "2025-03", "2026-03", "paused"),
    SiteStudy("CMB", "CORAL-205", 14.0, "2025-04", "2028-06", "running"),
    SiteStudy("CMB", "EMBER-404", 4.0, "2025-02", "2030-12", "running"),
    SiteStudy("CMB", "IRIS-012", 44.0, "2025-01", "2025-09", "finished"),
    SiteStudy("CMB", "JUNIPER-500", 24.0, "2027-06", "2031-06", "pipeline"),
    SiteStudy("DUN", "DUNE-110", 22.0, "2024-06", "2026-03", "finished"),
    SiteStudy("DUN", "JUNIPER-500", 16.0, "2027-06", "2031-06", "pipeline"),
    SiteStudy("EVA", "FJORD-220", 12.0, "2027-02", "2030-06", "pipeline"),
    SiteStudy("EVA", "JUNIPER-500", 10.0, "2027-08", "2031-06", "pipeline"),
)
# Studies that finished before the simulated history still list their sites.
EARLIER_SITES = {"BOREAL-102": ("ALB",)}
# A paused study resumes at a different time in each scenario (never, if pessimistic).
PAUSED_RESUME: dict[str, tuple[str, str] | None] = {
    "Pessimistic": None,
    "Conservative": ("2027-09", "2028-12"),
    "Optimistic": ("2027-06", "2028-12"),
}
# Locations recorded in the execution data, and the share of each site's activity.
LOCATION_SPLIT = {
    "ALB": ("ALB Centro", "ALB Norte", 0.3),
    "BRS": ("BRS Principal", None, 0.0),
    "CMB": ("CMB Central", "CMB Movil", 0.2),
    "DUN": ("DUN Central", None, 0.0),
}

TIMELINE: list[str] = month_range(SIMULATION_START, PLAN_END)
_INDEX = {m: i for i, m in enumerate(TIMELINE)}
_CALENDAR_MONTH = np.array([int(m[5:]) for m in TIMELINE])


def _shift(month: str, months: int) -> str:
    return str(pd.Period(month, freq="M") + months)


def _enrollment_curve(rate: float, ramp_start: str, start: str, end: str) -> np.ndarray:
    """Expected enrollments per timeline month inside ``start..end`` (inclusive)."""
    idx = np.arange(len(TIMELINE))
    since = idx - _INDEX.get(ramp_start, 0)
    ramp = np.where(since == 0, RAMP_UP[0], np.where(since == 1, RAMP_UP[1], 1.0))
    season = np.array([SEASONALITY.get(m, 1.0) for m in _CALENDAR_MONTH])
    first = _INDEX.get(start, 0 if start < TIMELINE[0] else len(TIMELINE))
    last = _INDEX.get(end, len(TIMELINE) - 1 if end > TIMELINE[-1] else -1)
    inside = (idx >= first) & (idx <= last)
    return np.where(inside, rate * ramp * season, 0.0)


def future_window(site_study: SiteStudy, scenario: str) -> tuple[str, str, str] | None:
    """``(ramp_start, start, end)`` of enrollment after the cut-off for one scenario."""
    kind = site_study.kind
    if kind == "running":
        end = _shift(site_study.end, RUNNING_END_SHIFT[scenario])
        return (site_study.start, PLAN_START, end) if end >= PLAN_START else None
    if kind == "pipeline":
        shift = PIPELINE_SHIFT[scenario]
        start = _shift(site_study.start, shift)
        return start, start, _shift(site_study.end, shift)
    if kind == "paused":
        window = PAUSED_RESUME[scenario]
        return None if window is None else (window[0], window[0], window[1])
    if kind == "cancelled" and scenario == "Optimistic":
        return site_study.start, site_study.start, site_study.end
    return None


def activity_counts(activity: Activity, enrollments: np.ndarray) -> np.ndarray:
    """Expected number of times ``activity`` happens per month, given monthly enrollments."""
    counts = np.zeros_like(enrollments)
    if activity.offset is not None:
        k = activity.offset
        counts[k:] = enrollments[: len(enrollments) - k] * RETENTION**k * activity.share
        return counts
    first, last = activity.window
    for j in range(first, last + 1):
        counts[j:] += enrollments[: len(enrollments) - j] * RETENTION**j
    return counts * activity.rate


def _simulate(rng: np.random.Generator, scenarios: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    cut = _INDEX[CUTOFF]
    plan_months = slice(_INDEX[PLAN_START], _INDEX[PLAN_END] + 1)
    history_rows = []
    plan_rows = []
    for ss in SITE_STUDIES:
        realized = np.zeros(len(TIMELINE))
        if ss.kind in {"running", "finished", "paused"}:
            expected = _enrollment_curve(ss.rate, ss.start, ss.start, min(ss.end, CUTOFF))
            realized[: cut + 1] = rng.poisson(expected[: cut + 1])
        activities = STUDIES[ss.study].activities
        for activity in activities:
            history = activity_counts(activity, realized)
            for i in range(_INDEX[ACTUALS_START], cut + 1):
                count = int(rng.poisson(history[i]))
                if count > 0:
                    history_rows.append((TIMELINE[i], ss.site, ss.study, activity.name, count))
        for scenario in scenarios:
            enrollments = realized.copy()
            window = future_window(ss, scenario)
            if window is not None:
                future = _enrollment_curve(ss.rate * SCENARIO_RATE[scenario], *window)
                enrollments[cut + 1 :] = future[cut + 1 :]
            for activity in activities:
                planned = activity_counts(activity, enrollments)[plan_months]
                for month, quantity in zip(TIMELINE[plan_months], planned, strict=True):
                    if quantity >= 0.005:
                        plan_rows.append(
                            (scenario, month, ss.site, ss.study, activity.name, round(quantity, 2))
                        )
    actuals = pd.DataFrame(history_rows, columns=["month", "site", "study", "activity", "quantity"])
    plan = pd.DataFrame(
        plan_rows, columns=["scenario", "month", "site", "study", "activity", "quantity"]
    )
    return actuals, plan


def _split_locations(actuals: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Record execution by location (as operations systems do) and add a stray location."""
    rows = []
    for row in actuals.itertuples(index=False):
        main, second, share = LOCATION_SPLIT[row.site]
        moved = int(rng.binomial(row.quantity, share)) if second else 0
        stray = 0
        if (row.site, row.study, row.activity) == (
            "CMB",
            "EMBER-404",
            "Weekly Remote Contact",
        ) and "2026-05" <= row.month <= "2026-07":
            stray = int(np.rint(row.quantity * 0.15))
        for location, quantity in (
            (main, row.quantity - moved - stray),
            (second, moved),
            ("CMB Temporal", stray),
        ):
            if location and quantity > 0:
                rows.append((row.month, location, row.study, row.activity, quantity))
    frame = pd.DataFrame(rows, columns=["month", "site", "study", "activity", "quantity"])
    return frame.sort_values(["month", "site", "study", "activity"], ignore_index=True)


def _clean_standards(rng: np.random.Generator, plan: pd.DataFrame) -> pd.DataFrame:
    pairs = plan[["site", "study"]].drop_duplicates().sort_values(["site", "study"])
    rows = []
    for site, study in pairs.itertuples(index=False):
        for activity in STUDIES[study].activities:
            for role, minutes in PROFILES[activity.profile].items():
                value = minutes * SITE_PACE[site] * rng.uniform(0.9, 1.1)
                rows.append((site, study, activity.name, role, max(5, int(5 * round(value / 5)))))
    return pd.DataFrame(rows, columns=["site", "study", "activity", "role", "minutes"])


def _inject_standard_issues(clean: pd.DataFrame) -> pd.DataFrame:
    """Turn clean time standards into a realistic, imperfect site time sheet."""
    std = clean.astype({"minutes": "object"})

    def where(site: str, study: str, activity: str, role: str | None = None) -> pd.Series:
        mask = (std["site"] == site) & (std["study"] == study) & (std["activity"] == activity)
        return mask & (std["role"] == role) if role else mask

    missing = (
        where("EVA", "FJORD-220", "Visit 3")
        | where("EVA", "FJORD-220", "Visit 4")
        | where("BRS", "KESTREL-207", "Unscheduled Visit")
    )
    std = std[~missing].copy()
    std.loc[where("BRS", "ATLAS-301", "Visit 1", PHARM), "minutes"] = 0
    std.loc[where("CMB", "EMBER-404", "Weekly Remote Contact", DATA), "minutes"] = 0
    std.loc[where("ALB", "LUMEN-118", "Visit 2", NURSE), "minutes"] = 30
    duplicate = pd.DataFrame([("ALB", "LUMEN-118", "Visit 2", NURSE, 35)], columns=std.columns)
    std.loc[where("DUN", "JUNIPER-500", "Visit 2", LAB), "minutes"] = "n/a"
    std.loc[where("CMB", "JUNIPER-500", "Screening", LAB), "role"] = "Lab Tech"
    std.loc[where("CMB", "CORAL-205", "Infant Visit 2 (Month 2)"), "activity"] = (
        "Infant Visit 2 - Month 2"
    )
    std.loc[where("ALB", "HARBOR-330", "Extension End"), "activity"] = "Ext. End"
    # Formatting noise that the join key must absorb without reporting anything.
    std.loc[(std["site"] == "BRS") & (std["study"] == "EMBER-404"), "study"] = "[P-0107] EMBER-404"
    std.loc[where("ALB", "ATLAS-301", "Visit 3"), "activity"] = "Visit  3 "
    std.loc[where("DUN", "JUNIPER-500", "Screening"), "activity"] = "SCREENING"
    return pd.concat([std, duplicate], ignore_index=True)


def _headcount(
    rng: np.random.Generator, plan: pd.DataFrame, standards: pd.DataFrame, config: Config
) -> pd.DataFrame:
    """Current staff: sized on today's workload (first plan months), with role slack."""
    current = month_range(PLAN_START, _shift(PLAN_START, 2))
    base = plan[(plan["scenario"] == "Conservative") & plan["month"].isin(current)]
    calendar = business_days_table(config, current[0], current[-1])
    work = base.merge(standards, on=["site", "study", "activity"]).merge(
        calendar[["site", "month", "business_days", "workday_hours"]], on=["site", "month"]
    )
    work["fte"] = (
        work["quantity"] * work["minutes"] / 60 / work["workday_hours"] / work["business_days"]
    )
    load = work.groupby(["site", "role", "month"])["fte"].sum().groupby(["site", "role"]).mean()
    rows = []
    for site in config.sites:
        if site in FIXED_TEAMS:
            rows += [(site, role, fte) for role, fte in FIXED_TEAMS[site].items()]
            continue
        for role in config.roles:
            need = float(load.get((site, role), 0.0))
            if need <= 0:
                continue
            staffed = need * ROLE_STAFFING[role] * rng.uniform(0.92, 1.08)
            rows.append((site, role, max(0.5, round(staffed * 2) / 2)))
    rows.append(("ALB", "Research Assistant", 2.0))  # HR title with no capacity role
    return pd.DataFrame(rows, columns=["site", "role", "headcount_fte"])


def manual_calendar(
    config: Config, rng: np.random.Generator, start: str = PLAN_START, end: str = PLAN_END
) -> pd.DataFrame:
    """A hand-maintained business-day sheet, with the classic mistakes.

    It subtracts only holidays that fall on the same date every year (it misses Easter
    and holidays moved to a Monday), ignores site closures and site exceptions, and has
    a few typos.
    """
    months = month_range(start, end)
    years = sorted({int(m[:4]) for m in months})
    rows = []
    for code, site in config.sites.items():
        by_day: dict[tuple[int, int], set[int]] = defaultdict(set)
        for day in country_holidays(site.country, years):
            by_day[(day.month, day.day)].add(day.year)
        fixed = {md for md, seen in by_day.items() if len(seen) == len(years)}
        for month in months:
            year, number = int(month[:4]), int(month[5:])
            closed = [pd.Timestamp(year, number, day).date() for (m, day) in fixed if m == number]
            rows.append((code, month, business_days_in_month(month, closed)))
    sheet = pd.DataFrame(rows, columns=["site", "month", "business_days"])
    typos = rng.choice(len(sheet), size=6, replace=False)
    sheet.loc[typos, "business_days"] += rng.choice([-1, 1], size=6)
    return sheet


def generate(config: Config | None = None, seed: int = 42) -> dict[str, pd.DataFrame]:
    """Every input table of the planner, generated deterministically from ``seed``."""
    cfg = config or load_config()
    rng = np.random.default_rng(seed)
    scenarios = [s for s in cfg.rules.scenarios if s in SCENARIO_RATE]
    actuals, plan = _simulate(rng, scenarios)
    clean = _clean_standards(rng, plan)
    tables = {
        "studies": pd.DataFrame(
            [
                (
                    code,
                    study.design,
                    study.status,
                    "; ".join(
                        sorted(
                            {s.site for s in SITE_STUDIES if s.study == code}
                            | set(EARLIER_SITES.get(code, ()))
                        )
                    ),
                )
                for code, study in STUDIES.items()
            ],
            columns=["study", "design", "status", "sites"],
        ),
        "master_activities": pd.DataFrame(
            [
                (code, a.name, a.activity_type, a.milestone)
                for code, study in STUDIES.items()
                for a in study.activities
            ],
            columns=["study", "activity", "activity_type", "milestone"],
        ),
        "plan": plan,
        "time_standards": _inject_standard_issues(clean),
        "headcount": _headcount(rng, plan, clean, cfg),
        "actuals": _split_locations(actuals, rng),
        "manual_calendar": manual_calendar(cfg, rng),
    }
    log.info("Synthetic data: %s", {k: len(v) for k, v in tables.items()})
    return tables


def write_dataset(folder: str | Path, config: Config | None = None, seed: int = 42) -> list[Path]:
    """Generate the synthetic inputs and write them as CSV files into ``folder``."""
    return save_tables(generate(config, seed), folder)
