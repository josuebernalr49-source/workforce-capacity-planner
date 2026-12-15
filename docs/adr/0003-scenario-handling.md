# ADR 0003 - Scenarios as separate plans and a single actual series

* Status: Accepted
* Date: 2026-12-15

## Context

The activity forecast comes in three versions - Pessimistic, Conservative and Optimistic -
that differ in enrollment speed and in when pipeline studies start. Two recurring problems:
studies that were cancelled still had rows in one of the scenario sheets, and actual-vs-plan
reports stacked the actuals once per scenario, tripling the history in any total.

## Decision

* Each scenario is computed independently with the same standards and calendar; the base
  scenario (configurable, *Conservative*) drives the staffing gap.
* Study statuses listed in `excluded_study_statuses` are removed from every scenario, and
  the rows found are reported (*Excluded study status*).
* The actual-vs-plan series has one `Actual` series up to the cut-off month and one series per
  scenario after it. A month carries either the actual or the plans, never both; months with
  no data are listed instead of being shown as zero.

## Consequences

* Scenario differences come only from planned activities, so they are easy to explain.
* Totals of the unified series cannot double count; a test asserts it.
* A late correction to actuals before the cut-off does not change any plan number, and plan
  rows dated before the cut-off are ignored by design.
