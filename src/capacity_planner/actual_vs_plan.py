"""One continuous monthly series: actuals up to a cut-off, then the plan.

* Actuals (executed activities) are taken up to the cut-off month **once**, labelled
  ``Actual`` - never repeated per scenario, so summing a scenario's series does not
  double count history.
* Each chosen scenario contributes its plan **after** the cut-off month.
* Months inside the window with no data on either side are listed, not hidden.

The *seam check* compares the last months of actuals with the first planned months:
a plan that starts far above or below the recent run-rate deserves a second look.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import pandas as pd

from .business_days import month_range
from .config import Config
from .issues import IssueLog
from .keys import clean_series

log = logging.getLogger(__name__)

ACTUAL = "Actual"
SERIES_COLUMNS = ["series", "source", "month", "site", "study", "activity", "quantity"]
NETWORK = "All sites"


@dataclass
class UnifiedSeries:
    """Result of :func:`unify_actual_and_plan`."""

    data: pd.DataFrame
    cutoff: str
    scenarios: list[str]
    missing_months: pd.DataFrame


def prepare_actuals(actuals: pd.DataFrame, config: Config, issues: IssueLog) -> pd.DataFrame:
    """Clean executed-activity counts and map locations (e.g. ``ALB Norte``) to site codes.

    Rows whose site is not a configured code, site name or location are dropped and
    reported; rows with a quantity <= 0 carry nothing and are skipped (counted).
    """
    df = actuals.assign(
        site=clean_series(actuals["site"]),
        study=clean_series(actuals["study"]),
        activity=clean_series(actuals["activity"]),
        quantity=pd.to_numeric(actuals["quantity"], errors="coerce"),
    )
    codes = config.map_sites(df["site"])
    unknown = codes.isna()
    for site, group in df[unknown].groupby("site", sort=True):
        issues.add(
            "Unknown site in actuals",
            site=str(site),
            rows=len(group),
            quantity=float(group["quantity"].sum()),
            detail="Not a configured site code, site name or location; left out of the "
            "actual series.",
            fix_in="actuals.csv / configuration (locations)",
        )
    df = df.assign(site=codes.where(~unknown, df["site"]))
    empty = ~unknown & ~(df["quantity"] > 0)
    if empty.any():
        issues.add(
            "Non-positive actual quantity",
            severity="info",
            rows=int(empty.sum()),
            detail="Rows with quantity <= 0 or empty are skipped.",
            fix_in="actuals.csv",
        )
    kept = df[~(unknown | empty)]
    log.info("Actuals: %d of %d rows usable", len(kept), len(df))
    return kept.reset_index(drop=True)


def cutoff_month(cutoff: str | date | pd.Timestamp) -> str:
    """``"2026-11-30"``, ``"2026-11"`` or a date -> ``"2026-11"``."""
    if isinstance(cutoff, str) and len(cutoff) == 7:
        return str(pd.Period(cutoff, freq="M"))
    return str(pd.Timestamp(cutoff).to_period("M"))


def unify_actual_and_plan(
    actuals: pd.DataFrame,
    plan: pd.DataFrame,
    cutoff: str | date,
    scenarios: Sequence[str],
    start: str | None = None,
    end: str | None = None,
) -> UnifiedSeries:
    """Stack actuals (<= cut-off month) and each scenario's plan (> cut-off month).

    Args:
        actuals: ``month, site, study, activity, quantity`` (executed activities).
        plan: the *prepared* plan (``scenario, month, site, study, activity, quantity``).
        cutoff: last month of actuals, as a date or ``YYYY-MM``.
        scenarios: scenarios to include after the cut-off.
        start: first month of the window (default: first actual month).
        end: last month of the window (default: last planned month).
    """
    cut = cutoff_month(cutoff)
    act = actuals.assign(
        site=clean_series(actuals["site"]),
        study=clean_series(actuals["study"]),
        activity=clean_series(actuals["activity"]),
    )
    first = start or (act["month"].min() if not act.empty else cut)
    act = act[(act["month"] <= cut) & (act["month"] >= first)]
    act = act.groupby(["month", "site", "study", "activity"], as_index=False)["quantity"].sum()
    act = act.assign(series=ACTUAL, source="Actual")

    chosen = plan[plan["scenario"].isin(list(scenarios)) & (plan["month"] > cut)]
    last = end or (chosen["month"].max() if not chosen.empty else cut)
    chosen = chosen[chosen["month"] <= last]
    planned = chosen.groupby(["scenario", "month", "site", "study", "activity"], as_index=False)[
        "quantity"
    ].sum()
    planned = planned.rename(columns={"scenario": "series"}).assign(source="Plan")

    data = pd.concat([act[SERIES_COLUMNS], planned[SERIES_COLUMNS]], ignore_index=True)
    missing = _missing_months(data, first, cut, last, list(scenarios))
    if not missing.empty:
        log.info("Actual vs plan: %d series-months without data", len(missing))
    return UnifiedSeries(data=data, cutoff=cut, scenarios=list(scenarios), missing_months=missing)


def _missing_months(
    data: pd.DataFrame, first: str, cut: str, last: str, scenarios: list[str]
) -> pd.DataFrame:
    rows = []
    seen = {str(name): set(months) for name, months in data.groupby("series")["month"]}
    for month in month_range(first, cut):
        if month not in seen.get(ACTUAL, set()):
            rows.append({"series": ACTUAL, "month": month})
    after = month_range(str(pd.Period(cut, freq="M") + 1), last)
    for scenario in scenarios:
        for month in after:
            if month not in seen.get(scenario, set()):
                rows.append({"series": scenario, "month": month})
    return pd.DataFrame(rows, columns=["series", "month"])


def summary_by_site(unified: UnifiedSeries) -> pd.DataFrame:
    """Site x month table with one column for actuals and one per scenario plan.

    Adds the network total as site ``"All sites"``. A month has either an ``Actual``
    value (up to the cut-off) or plan values (after it), never both.
    """
    data = unified.data
    totals = data.groupby(["series", "month"], as_index=False)["quantity"].sum()
    totals["site"] = NETWORK
    by_site = data.groupby(["series", "site", "month"], as_index=False)["quantity"].sum()
    both = pd.concat([by_site, totals], ignore_index=True)
    table = both.pivot_table(
        index=["site", "month"], columns="series", values="quantity", aggfunc="sum"
    )
    ordered = [ACTUAL, *unified.scenarios]
    table = table.reindex(columns=ordered)
    table.columns = [ACTUAL if c == ACTUAL else f"Plan {c}" for c in table.columns]
    table = table.reset_index()
    site_rank = {s: i for i, s in enumerate(sorted(data["site"].unique()))}
    site_rank[NETWORK] = len(site_rank)
    table = table.assign(_site=table["site"].map(site_rank)).sort_values(["_site", "month"])
    return table.drop(columns="_site").round(2).reset_index(drop=True)


def seam_check(unified: UnifiedSeries, months: int = 3, tolerance: float = 0.25) -> pd.DataFrame:
    """Compare the average of the last ``months`` actual months with the first planned ones.

    ``change`` is ``plan_avg / actual_avg - 1``. A site without recent actuals (a new
    site) is marked *No actuals* instead of producing an infinite change.
    """
    cut = pd.Period(unified.cutoff, freq="M")
    actual_window = [str(cut - k) for k in range(months)]
    plan_window = [str(cut + k + 1) for k in range(months)]
    data = unified.data
    sites = sorted(data["site"].unique())
    rows = []
    for site in [*sites, NETWORK]:
        scope = data if site == NETWORK else data[data["site"] == site]
        act = scope[(scope["series"] == ACTUAL) & scope["month"].isin(actual_window)]
        actual_avg = float(act["quantity"].sum()) / months
        for scenario in unified.scenarios:
            plan = scope[(scope["series"] == scenario) & scope["month"].isin(plan_window)]
            plan_avg = float(plan["quantity"].sum()) / months
            if actual_avg > 0:
                change = plan_avg / actual_avg - 1
                flag = "Check plan" if abs(change) > tolerance else "OK"
            else:
                change = float("nan")
                flag = "No actuals" if plan_avg > 0 else "No activity"
            rows.append(
                {
                    "site": site,
                    "scenario": scenario,
                    "actual_avg": round(actual_avg, 1),
                    "plan_avg": round(plan_avg, 1),
                    "change": round(change, 3),
                    "flag": flag,
                }
            )
    return pd.DataFrame(rows)
