"""Business-day calendars per site, computed in code from public holidays.

For every site and month::

    business_days = weekdays (Mon-Fri)
                    - public holidays that fall on a weekday
                    - site closures that fall on a weekday
                    (+ holidays the site works anyway are simply not subtracted)

Public holidays come from the ``holidays`` package for the site's country, so a
moved holiday (Easter, "first Monday of February"...) is never forgotten - the
classic failure of a hand-maintained business-day sheet.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import date

import holidays
import numpy as np
import pandas as pd

from .config import Config

log = logging.getLogger(__name__)

CALENDAR_COLUMNS = [
    "site",
    "country",
    "month",
    "weekdays",
    "public_holidays",
    "site_closures",
    "holidays_worked",
    "business_days",
    "workday_hours",
    "non_working_days",
]
CHECK_COLUMNS = [
    "site",
    "month",
    "business_days",
    "manual_business_days",
    "difference",
    "status",
    "non_working_days",
]


def month_range(start: str, end: str) -> list[str]:
    """Inclusive list of months between ``start`` and ``end`` ("YYYY-MM")."""
    if start > end:
        return []
    return [str(p) for p in pd.period_range(start=start, end=end, freq="M")]


def month_bounds(month: str) -> tuple[date, date]:
    """First day of ``month`` and first day of the following month."""
    period = pd.Period(month, freq="M")
    return period.start_time.date(), (period + 1).start_time.date()


def public_holidays(country: str, years: Iterable[int]) -> dict[date, str]:
    """Public holidays of ``country`` (ISO-2) for ``years``, English names when available."""
    year_list = sorted(set(years))
    try:
        calendar = holidays.country_holidays(country, years=year_list, language="en_US")
    except NotImplementedError as exc:
        raise ValueError(f"No public-holiday calendar available for {country!r}") from exc
    except (KeyError, LookupError, ValueError):
        calendar = holidays.country_holidays(country, years=year_list)
    return dict(sorted(calendar.items()))


def business_days_in_month(month: str, closed: Iterable[date] = ()) -> int:
    """Weekdays in ``month`` minus the ``closed`` dates that fall on weekdays."""
    start, end = month_bounds(month)
    closed_days = np.array(sorted(set(closed)), dtype="datetime64[D]")
    return int(
        np.busday_count(np.datetime64(start, "D"), np.datetime64(end, "D"), holidays=closed_days)
    )


def _weekday_in(day: date, start: date, end: date) -> bool:
    return start <= day < end and day.weekday() < 5


def business_days_table(
    config: Config,
    start: str,
    end: str,
    sites: Iterable[str] | None = None,
) -> pd.DataFrame:
    """One row per site and month with the components of its business-day count.

    Args:
        config: sites (country, workday hours, closures, removed holidays).
        start: first month ("YYYY-MM").
        end: last month ("YYYY-MM"), inclusive.
        sites: site codes to include; all configured sites by default.
    """
    months = month_range(start, end)
    years = {int(m[:4]) for m in months}
    rows: list[dict[str, object]] = []
    for code in sites if sites is not None else config.sites:
        site = config.site(code)
        public = public_holidays(site.country, years) if years else {}
        removed = {date.fromisoformat(d) for d in site.removed_holidays}
        closures = {date.fromisoformat(d): reason for d, reason in site.extra_closures.items()}
        for month in months:
            m_start, m_end = month_bounds(month)
            holiday_days = [
                d for d in public if _weekday_in(d, m_start, m_end) and d not in removed
            ]
            worked = [d for d in removed if _weekday_in(d, m_start, m_end) and d in public]
            closure_days = [
                d for d in closures if _weekday_in(d, m_start, m_end) and d not in holiday_days
            ]
            labels = [f"{d:%m-%d} {public[d]}" for d in sorted(holiday_days)]
            labels += [f"{d:%m-%d} Site closure: {closures[d]}" for d in sorted(closure_days)]
            labels += [
                f"{d:%m-%d} Worked holiday: {site.removed_holidays[d.isoformat()]}"
                for d in sorted(worked)
            ]
            weekdays = business_days_in_month(month)
            rows.append(
                {
                    "site": site.code,
                    "country": site.country,
                    "month": month,
                    "weekdays": weekdays,
                    "public_holidays": len(holiday_days),
                    "site_closures": len(closure_days),
                    "holidays_worked": len(worked),
                    "business_days": weekdays - len(holiday_days) - len(closure_days),
                    "workday_hours": site.workday_hours,
                    "non_working_days": "; ".join(labels),
                }
            )
    table = pd.DataFrame(rows, columns=CALENDAR_COLUMNS)
    log.info("Calendar built: %d site-months from %s to %s", len(table), start, end)
    return table


def compare_calendars(computed: pd.DataFrame, manual: pd.DataFrame) -> pd.DataFrame:
    """Site-months where a manual business-day sheet disagrees with the computed calendar.

    Only months inside the computed calendar's range are compared. ``difference`` is
    manual minus computed: a positive value means the sheet assumed more working days
    than there really are (the plan would under-staff). Site-months present on only one
    side are listed too (``Missing in manual sheet`` / ``Only in manual sheet``).
    """
    left = computed[["site", "month", "business_days", "non_working_days"]]
    right = manual[["site", "month", "business_days"]].rename(
        columns={"business_days": "manual_business_days"}
    )
    right = right[right["month"].between(left["month"].min(), left["month"].max())]
    merged = left.merge(right, on=["site", "month"], how="outer", indicator=True)
    merged["difference"] = merged["manual_business_days"] - merged["business_days"]
    side = merged["_merge"].astype("object")
    merged["status"] = np.select(
        [
            (side == "left_only").to_numpy(),
            (side == "right_only").to_numpy(),
            (merged["difference"].fillna(0) != 0).to_numpy(),
        ],
        ["Missing in manual sheet", "Only in manual sheet", "Different"],
        default="Same",
    )
    diff = merged.loc[merged["status"] != "Same", CHECK_COLUMNS]
    log.info("Calendar check: %d of %d site-months differ", len(diff), len(merged))
    return diff.sort_values(["site", "month"], ignore_index=True)
