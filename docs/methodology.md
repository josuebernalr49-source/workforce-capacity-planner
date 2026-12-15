# Methodology

How the planner turns an activity forecast into required FTE, and the assumptions behind
each number. Every rule below is implemented in one place and covered by a test.

## 1. Business days

For each site and month:

```
business_days = weekdays (Mon-Fri)
              - public holidays of the site's country that fall on a weekday
              - site closures that fall on a weekday (and are not already holidays)
```

* **Public holidays** come from the [`holidays`](https://pypi.org/project/holidays/) package,
  per country (MX, CR, PE, CL, UY in the synthetic network), with English names. Movable
  holidays (Easter week, holidays moved to a Monday) are therefore always right, which is
  exactly where hand-maintained sheets fail.
* **Site overrides** live in the configuration:
  * `extra_closures`: days a site is closed although it is not a public holiday (an audit, a
    year-end closure). They reduce the business days.
  * `removed_holidays`: public holidays the site works (a vaccination campaign). They are
    reported as *holidays worked* and do **not** reduce the business days.
* The table keeps the components (`weekdays`, `public_holidays`, `site_closures`,
  `holidays_worked`) and the names of the non-working days, so any number can be explained.
* Counting uses `numpy.busday_count`, which excludes weekends and the given holiday dates.

### Comparison with a manual sheet

`compare_calendars` aligns a manual business-day sheet with the computed calendar (same
site-months, within the computed range) and reports:

| status | meaning |
|---|---|
| `Different` | both have the site-month but the counts differ; `difference = manual - computed` |
| `Missing in manual sheet` | the computed calendar has the site-month, the sheet does not |
| `Only in manual sheet` | the sheet has a site-month the configuration does not know |

A positive difference means the sheet assumed more working days than there are, so the plan
built on it would **under-staff** that month.

## 2. Required FTE

For a scenario *s*, site *i*, month *m*, activity *a* and role *r*:

```
FTE(s,i,m,a,r) = quantity(s,i,m,a) x minutes(i,a,r) / 60 / workday_hours(country of i) / business_days(i,m)
```

* `quantity` is the planned number of activities (fractional values are fine: a forecast is
  an expectation).
* `minutes` is the time standard: hands-on minutes that role *r* spends on one activity *a*
  at site *i*.
* `workday_hours` is set per country in the configuration (8 h by default; a 42-hour week
  would be 8.4).
* `business_days` comes from section 1.

**Worked example.** 20 scheduled visits x 45 minutes = 900 minutes = 15 hours = 1.875 days of
8 hours. Spread over a month with 20 business days, that is **0.094 FTE** (`fte(20, 45, 8, 20)`).

### Aggregation

FTE is additive inside a month: the FTE of a site and role is the sum over activities and
studies (same denominator), and the network FTE is the sum over sites and roles. Across
months FTE is **never summed**: the reports show monthly values, the peak (and the first
month it is reached) and, where useful, the average of a year.

## 3. Scenarios

The plan comes as three scenario sheets: *Pessimistic*, *Conservative* (the base) and
*Optimistic*. They are computed independently with the same standards and calendar, so the
difference between two scenarios is only the difference in planned activities. Rules:

* The base scenario (configurable) drives the staffing gap and the missing-standard
  quantities.
* Studies whose status is excluded (by default *Cancelled*) are dropped from **every**
  scenario, and the rows they still had are reported - a cancelled study left in the
  optimistic sheet would otherwise inflate the plan.
* Months outside the planning horizon and rows with a quantity of zero or less are skipped
  and counted.

## 4. Time standards as validated master data

Before any FTE is computed, the time standards are checked against the master data:

| check | outcome |
|---|---|
| site is not a code, site name or location | rows ignored, reported |
| role is not one of the configured roles | rows ignored, reported with the closest role (difflib) |
| minutes missing, not a number or negative | row dropped, reported |
| study/activity name not in the master data | standard unused, reported with the closest name of that study (difflib ratio >= 0.6) |
| zero minutes | kept (adds no workload), reported |
| the same site, activity and role twice | resolved by the configured policy (`max` by default: never under-staff), reported |

Names are compared through one normalisation rule (bracketed codes removed, spacing
collapsed, case ignored), so formatting noise does not create false alarms.

Then every planned activity is checked for at least one standard at its site. Activities
without one **cannot be staffed**: they are listed as errors with the planned quantity
affected and, when a misspelt standard exists, the exact fix (`Rename 'Ext. End' to
'Extension End'`).

## 5. Staffing gap and hiring advice

For the base scenario, per site, role and month:

* `gap_fte = required_fte - headcount_fte`
* `utilization = required_fte / headcount_fte`
* status: *Deficit* (required > headcount), *At risk* (utilization >= 85%), *Surplus*
  (utilization < 60%), *No demand*, otherwise *OK* (bands are configurable).
* `hiring_need = ceil(gap_fte)` when the gap is positive.

`ceil` alone would turn a 0.07 FTE gap into "hire one person", so the hiring plan adds advice
per site and role, using the peak gap and how long the deficit lasts:

| condition | action |
|---|---|
| no month in deficit | No action |
| peak gap below 0.5 FTE | Part-time or shared cover |
| deficit lasts at most 3 months | Overtime or temporary staff |
| otherwise | Hire (`ceil` of the peak gap) |

**Productivity sensitivity.** FTE is linear in the minutes, so +/-10% productivity is
`peak / 1.10` and `peak / 0.90`; the report shows the FTE short and the hiring need for both.

## 6. Actual vs plan

One monthly series per scenario: **actuals up to the cut-off month** (once, labelled
`Actual`), then **that scenario's plan after it**. The actual months are never repeated per
scenario and plan months before the cut-off are never added, so totals cannot double count.

* The cut-off can be a date (`2026-11-30`) or a month (`2026-11`).
* Actual locations (`ALB Norte`) are mapped to their site; unknown locations are reported.
* Months without any data are listed (*Month without data*), so a gap in the series is
  never mistaken for zero activity.
* **Seam check:** the average of the last 3 actual months is compared with the first 3 planned
  months per site; a change beyond +/-25% is flagged *Check plan*, a site with plan but no
  actuals is *No actuals* (a new site), not an infinite change.

## Assumptions and limits

* Time standards are hands-on minutes; non-productive time (training, meetings, leave) is not
  modelled. Divide the result by an availability factor if needed.
* Holidays are national. Regional holidays or local events must be added as site closures.
* The detail is monthly; intra-month peaks are not visible.
* Headcount is a snapshot. Planned hires or leavers are not projected.
* All data in this repository is synthetic (seed 42). Figures illustrate the method, not any
  real organisation.
