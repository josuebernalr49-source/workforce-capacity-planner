# ADR 0001 - Business days are computed in code, not kept in a sheet

* Status: Accepted
* Date: 2026-12-15

## Context

FTE divides workload by the business days of each site and month, so every error in the day
count goes straight into the staffing plan. The days used to come from a hand-maintained
sheet: one row per site and month, updated once a year. It missed movable holidays (Easter
week, holidays moved to a Monday), ignored site closures and exceptions, and carried typos
nobody could trace. On the synthetic network the comparison finds 54 site-months where such a
sheet is wrong; in the original system it found 231.

## Decision

Compute business days in code: weekdays minus the country's public holidays (the
`holidays` package) minus site closures, with site exceptions (`extra_closures`,
`removed_holidays`) declared in the configuration. Keep every component in the output table,
with the names of the non-working days, and keep a `calendar --compare` command that lists
every site-month where an old sheet disagrees.

## Consequences

* The calendar is reproducible and explainable day by day; a new year or a new site needs no
  manual work.
* Site-specific events must be declared in the configuration; regional holidays that the
  `holidays` package does not model become site closures.
* The planner depends on the `holidays` package being current; tests assert only long-standing
  fixed holidays (1 Jan, 1 May, 25 Dec) so they survive package updates.
