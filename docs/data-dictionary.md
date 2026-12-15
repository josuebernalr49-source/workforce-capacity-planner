# Data dictionary

All inputs are UTF-8 CSV files in one folder (`data/sample/` holds the synthetic set; regenerate
it with `capacity-planner generate-data`). Text is trimmed and bracketed codes such as
`[P-0107]` are ignored when names are matched. Months are `YYYY-MM` (full dates are accepted
and cut to their month). Rows with an unusable month or number are dropped and reported as
*Invalid input value*.

## Inputs

### `studies.csv` (required)

| column | type | description |
|---|---|---|
| `study` | text | Study code, e.g. `ATLAS-301`. |
| `design` | text | Short description, e.g. *Adult vaccine, Phase 3*. |
| `status` | text | Portfolio status: *Backlog*, *Pipeline*, *Paused*, *Finished*, *Cancelled*. Statuses listed in `excluded_study_statuses` never consume staff. |
| `sites` | text | Optional: sites that run the study, `;`-separated (informative). |

### `master_activities.csv` (required)

| column | type | description |
|---|---|---|
| `study` | text | Study code. |
| `activity` | text | Activity name as the plan uses it (e.g. `Visit 2`, `Infant Visit 2 (Month 2)`). |
| `activity_type` | text | *Scheduled visit*, *Phone contact*, *Unscheduled visit*, *Adverse event (AE / SAE)*, *Data query*, *Remote follow-up*. |
| `milestone` | text | Optional: *First Activity*, *Follow-up*, *Last Activity*, *Early Termination*. |

### `plan.csv` (required)

| column | type | description |
|---|---|---|
| `scenario` | text | *Pessimistic*, *Conservative* or *Optimistic* (configurable). |
| `month` | month | Planned month. Only the planning horizon is used. |
| `site` | text | Site code, site name or location (`ALB Norte` -> `ALB`). |
| `study`, `activity` | text | Must exist in the master data (otherwise kept and reported). |
| `quantity` | number | Planned activities in the month; fractional values allowed, <= 0 skipped. |

### `time_standards.csv` (required)

| column | type | description |
|---|---|---|
| `site` | text | Site code, name or location. Standards are site-specific. |
| `study`, `activity` | text | Must match the master data (suggestions are offered when they do not). |
| `role` | text | One of the configured roles (see below). |
| `minutes` | number | Hands-on minutes the role spends on one activity; `>= 0`. |

Roles: Principal Investigator, Sub-Investigator, Study Nurse, Study Coordinator, Pharmacist,
Lab Technician, Data Entry Specialist, Call Center Agent.

### `headcount.csv` (optional; needed by `gap`)

| column | type | description |
|---|---|---|
| `site` | text | Site code, name or location. |
| `role` | text | Capacity role. HR job titles without a role are reported and not counted. |
| `headcount_fte` | number | Current FTE (several rows per site and role are added up). |

### `actuals.csv` (optional; needed by `actual-vs-plan`)

| column | type | description |
|---|---|---|
| `month` | month | Month the activities were executed. |
| `site` | text | Site code, name or **location**; unknown locations are reported. |
| `study`, `activity` | text | As executed. |
| `quantity` | number | Executed activities. |

### `manual_calendar.csv` (optional; needed by `calendar --compare`)

| column | type | description |
|---|---|---|
| `site` | text | Site code, name or location. |
| `month` | month | Month. |
| `business_days` | number | Business days the hand-maintained sheet assumed. |

## Configuration (`default_config.toml`)

| key | default | meaning |
|---|---|---|
| `planning.scenarios` / `base_scenario` | 3 scenarios / *Conservative* | Scenario names and the one used for the gap. |
| `planning.horizon_start` / `horizon_end` | `2026-12` / `2031-12` | Planning horizon (months). |
| `planning.excluded_study_statuses` | `["Cancelled"]` | Statuses that never consume staff. |
| `planning.duplicate_standard_policy` | `max` | `max`, `mean` or `first` for duplicated standards. |
| `planning.similarity_threshold` | `0.6` | Minimum difflib ratio to suggest a name. |
| `planning.productivity_sensitivity` | `0.10` | +/- productivity change for the sensitivity table. |
| `planning.utilization_at_risk` / `utilization_surplus` | `0.85` / `0.60` | Status bands. |
| `planning.part_time_threshold` / `spike_max_months` | `0.5` / `3` | Hiring advice thresholds. |
| `planning.seam_months` / `seam_tolerance` | `3` / `0.25` | Seam check window and tolerance. |
| `countries.<ISO2>.workday_hours` | `8.0` | Hours per workday, per country. |
| `sites.<CODE>` | 5 sites | `name`, `country`, `locations`, `extra_closures`, `removed_holidays`. |

## Outputs

All workbooks are prefixed with the run date (`--run-date`, default today), e.g.
`2026-12-15 Capacity Plan - All scenarios - Summary.xlsx`. Summary sheets are Excel tables.

### `<date> Business Days.xlsx` (`calendar`)

| sheet | columns |
|---|---|
| Business days | `site, country, month, weekdays, public_holidays, site_closures, holidays_worked, business_days, workday_hours, non_working_days` |
| Differences vs manual | `site, month, business_days, manual_business_days, difference, status, non_working_days` |

### `<date> Capacity Plan - <scenarios> - Detail.xlsx` (`plan`)

One sheet, one row per scenario, month, site, study, activity and role:
`scenario, month, site, study, activity, activity_type, role, quantity, minutes, hours,
workday_hours, business_days, fte`.

### `<date> Capacity Plan - <scenarios> - Summary.xlsx` (`plan`)

| sheet | content |
|---|---|
| FTE by site-role-month | `scenario, site, role, month, hours, fte` |
| FTE by site-month | `scenario, site, month, hours, fte` |
| FTE by scenario-month | `scenario, month, hours, fte` (network) |
| Peak by site-role | `scenario, site, role, peak_month, peak_fte` |
| Pending issues | see below |
| Missing standards | `site, study, activity, rows, quantity` (`rows` across all scenarios, `quantity` in the base scenario) |
| Business days | the calendar used |
| Run info | run date, scenarios, row counts by outcome, coverage, timings, detail engine |

### `<date> Staffing Gap - <scenario>.xlsx` (`gap`)

| sheet | columns |
|---|---|
| Hiring plan | `scenario, site, role, headcount_fte, peak_required_fte, peak_month, peak_gap_fte, hiring_need_at_peak, first_deficit_month, months_in_deficit, avg_utilization, action` |
| Gap by month | `scenario, site, role, month, required_fte, headcount_fte, gap_fte, utilization, hiring_need, status` |
| Sensitivity | `scenario, site, role, headcount_fte, peak_fte, peak_fte_better, peak_fte_worse, fte_short_base, hiring_need_base, fte_short_better, hiring_need_better, fte_short_worse, hiring_need_worse` |
| Headcount | validated headcount per site and role |
| Pending issues | see below |

### `<date> Actual vs Plan - <scenarios>.xlsx` (`actual-vs-plan`)

| sheet | columns |
|---|---|
| Summary by site | `site, month, Actual, Plan Pessimistic, Plan Conservative, Plan Optimistic` (plus site *All sites*) |
| Series detail | `series, source, month, site, study, activity, quantity` |
| Seam check | `site, scenario, actual_avg, plan_avg, change, flag` |
| Missing months | `series, month` |
| Pending issues, Run info | as above |

### Pending issues (every workbook)

`severity, issue_type, site, study, activity, role, rows, quantity, detail, fix_in,
suggestion, similarity`, sorted by severity (`error` blocks staffing, `warning`, `info`).

| issue type | raised by |
|---|---|
| Invalid input value | unparsable month or number in any CSV |
| Unknown scenario / site in plan, Non-positive planned quantity, Month outside planning horizon | plan cleaning |
| Excluded study status, Study not in study list, Planned activity not in master data | plan cleaning |
| Unknown site / role in time standards, Invalid minutes, Standard name not in master data, Zero minutes, Duplicate standard | standards validation |
| Missing time standard (error) | planned activity with no standard at its site |
| No business days (error) | a site-month with zero business days |
| Unknown site / role in headcount, Invalid headcount | headcount validation |
| Unknown site in actuals, Non-positive actual quantity, Month without data | actual vs plan |
