from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
from helpers import frame

from capacity_planner import business_days_table, compare_calendars, public_holidays
from capacity_planner.business_days import business_days_in_month, month_bounds, month_range
from capacity_planner.pipeline import run_calendar

COUNTRIES = ["MX", "CR", "PE", "CL", "UY"]


@pytest.mark.parametrize("country", COUNTRIES)
def test_well_known_fixed_holidays(country: str) -> None:
    days = public_holidays(country, [2027, 2028])
    for day in (date(2027, 1, 1), date(2027, 5, 1), date(2027, 12, 25), date(2028, 1, 1)):
        assert day in days, f"{day} missing for {country}"


def test_unknown_country_is_an_error() -> None:
    with pytest.raises(ValueError, match="No public-holiday calendar"):
        public_holidays("XX", [2027])


def test_month_helpers() -> None:
    assert month_range("2026-11", "2027-02") == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert month_range("2027-02", "2027-01") == []
    assert month_bounds("2027-12") == (date(2027, 12, 1), date(2028, 1, 1))


def test_business_days_in_month() -> None:
    assert business_days_in_month("2027-02") == 20  # starts on a Monday, 28 days
    assert business_days_in_month("2027-02", [date(2027, 2, 1)]) == 19
    assert business_days_in_month("2027-02", [date(2027, 2, 6)]) == 20  # a Saturday
    assert business_days_in_month("2027-02", [date(2027, 3, 1)]) == 20  # another month


def test_calendar_components_add_up(config) -> None:
    table = business_days_table(config, "2027-01", "2027-12")
    assert len(table) == 5 * 12
    expected = table["weekdays"] - table["public_holidays"] - table["site_closures"]
    assert (table["business_days"] == expected).all()
    assert table["business_days"].between(15, 23).all()
    new_year = table[table["month"] == "2027-01"]  # 1 Jan 2027 is a Friday
    assert (new_year["public_holidays"] >= 1).all()


def test_site_closure_and_worked_holiday_overrides(config) -> None:
    table = business_days_table(config, "2027-04", "2027-06", sites=["ALB", "CMB"]).set_index(
        ["site", "month"]
    )
    audit = table.loc[("ALB", "2027-04")]  # Friday 30 April: site closed for an audit
    assert audit["site_closures"] == 1
    assert "Site closure: Annual quality audit" in audit["non_working_days"]
    campaign = table.loc[("CMB", "2027-06")]  # 29 June is a public holiday in Peru
    assert campaign["holidays_worked"] == 1
    assert "Worked holiday" in campaign["non_working_days"]
    holidays_pe = public_holidays("PE", [2027])
    june = [d for d in holidays_pe if d.month == 6 and d.weekday() < 5 and d != date(2027, 6, 29)]
    assert campaign["business_days"] == campaign["weekdays"] - len(june)
    assert table.loc[("ALB", "2027-05"), "site_closures"] == 0


def test_compare_calendars_statuses() -> None:
    computed = frame(
        [
            ("ALB", "2027-01", 20, ""),
            ("ALB", "2027-02", 20, ""),
            ("BRS", "2027-01", 21, ""),
        ],
        "site month business_days non_working_days",
    )
    manual = frame(
        [
            ("ALB", "2027-01", 20),  # same
            ("ALB", "2027-02", 19),  # different
            ("CMB", "2027-02", 20),  # site-month the computed calendar does not have
            ("ALB", "2030-01", 20),  # outside the computed range: ignored
        ],
        "site month business_days",
    )
    diff = compare_calendars(computed, manual).set_index(["site", "month"])
    assert diff.loc[("ALB", "2027-02"), "status"] == "Different"
    assert diff.loc[("ALB", "2027-02"), "difference"] == -1
    assert diff.loc[("BRS", "2027-01"), "status"] == "Missing in manual sheet"
    assert diff.loc[("CMB", "2027-02"), "status"] == "Only in manual sheet"
    assert ("ALB", "2027-01") not in diff.index
    assert ("ALB", "2030-01") not in diff.index


def test_synthetic_manual_sheet_disagrees_with_code(config, inputs) -> None:
    run = run_calendar(config, "2026-12", "2031-12", inputs.manual_calendar)
    assert run.differences is not None
    assert len(run.differences) > 6  # more than the six typos: Easter, moved holidays...
    assert set(run.differences["status"]) == {"Different"}
    assert run.unknown_manual_sites == []


def test_unknown_site_in_manual_sheet_is_reported(config, caplog) -> None:
    manual = frame(
        [("ALB", "2027-01", 19), ("Old site", "2027-01", 20)], "site month business_days"
    )
    with caplog.at_level("WARNING"):
        run = run_calendar(config, "2027-01", "2027-01", manual)
    assert run.unknown_manual_sites == ["Old site"]
    assert "not compared" in caplog.text
    assert isinstance(run.differences, pd.DataFrame)
