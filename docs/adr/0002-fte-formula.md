# ADR 0002 - One FTE formula, computed at the finest grain

* Status: Accepted
* Date: 2026-12-15

## Context

Workload had been estimated at different grains (per study, per site, per year) with
different shortcuts (average days per month, 21-day months, hours per year). The numbers did
not add up across reports and could not be traced to an activity.

## Decision

Use one formula, at the grain of scenario x month x site x activity x role:

```
FTE = quantity x minutes / 60 / workday_hours(country) / business_days(site, month)
```

Store the detail with every factor (`quantity, minutes, hours, workday_hours,
business_days, fte`) and build every summary by summing it. FTE is summed inside a month
(across activities, studies, roles and sites) and never across months; across time the
reports show the monthly series, the peak and the first month it is reached.

## Consequences

* Any figure in a summary can be traced to the rows that produce it, and tests check that
  every summary adds up to the detail.
* The detail is large (tens of thousands of rows here, hundreds of thousands in the original
  system), so it is written with DuckDB's xlsx writer instead of row-by-row Excel writers.
* The formula assumes the whole workday is available for planned activities; availability
  (training, leave) is a separate, explicit factor if needed.
