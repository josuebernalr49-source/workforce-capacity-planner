# Architecture

`capacity_planner` is a small, layered Python package: plain CSV files in, Excel workbooks
and charts out. Each module does one job and every step reports what it dropped or could not
match in one *pending issues* table, so nothing is lost silently.

## Data flow

```mermaid
flowchart LR
    subgraph IN["Inputs (CSV)"]
        P[plan.csv<br/>3 scenarios]
        S[time_standards.csv]
        M[master_activities.csv<br/>studies.csv]
        H[headcount.csv]
        A[actuals.csv]
        MC[manual_calendar.csv]
    end
    CFG[(config TOML<br/>sites, countries,<br/>closures, rules)]

    P --> PP[prepare_plan<br/>clean + exclude]
    M --> PP
    S --> RS[resolve_standards<br/>validate + suggest]
    M --> RS
    CFG --> BD[business_days_table<br/>holidays + overrides]
    PP --> FTE[compute_fte<br/>detail rows]
    RS --> FTE
    BD --> FTE
    FTE --> SUM[summaries<br/>site x role x month]
    SUM --> GAP[gap_analysis<br/>hiring plan + sensitivity]
    H --> GAP
    A --> AVP[unify_actual_and_plan<br/>one series per scenario]
    PP --> AVP
    MC --> CMP[compare_calendars]
    BD --> CMP

    PP -.-> ISS[[IssueLog<br/>pending issues]]
    RS -.-> ISS
    GAP -.-> ISS
    AVP -.-> ISS

    SUM --> XL[(Excel workbooks<br/>DuckDB + xlsxwriter)]
    GAP --> XL
    AVP --> XL
    CMP --> XL
    ISS --> XL
```

## Modules

```mermaid
flowchart TB
    cli[cli.py<br/>argparse commands] --> pipeline[pipeline.py<br/>run_plan / run_gap /<br/>run_actual_vs_plan / run_calendar]
    cli --> reports[reports.py<br/>workbook layouts]
    cli --> synthetic[synthetic.py<br/>seeded generator]
    reports --> export[export.py<br/>DuckDB / xlsxwriter]
    pipeline --> inputs[inputs.py<br/>load + coerce CSV]
    pipeline --> capacity[capacity.py<br/>plan cleaning, FTE]
    pipeline --> standards[standards.py<br/>time-standard checks]
    pipeline --> gap[gap.py<br/>gap, hiring, sensitivity]
    pipeline --> avp[actual_vs_plan.py<br/>unified series]
    pipeline --> bdays[business_days.py<br/>calendars]
    capacity --> keys[keys.py<br/>join keys]
    standards --> keys
    inputs --> keys
    bdays --> config[config.py<br/>TOML + validation]
    pipeline --> issues[issues.py<br/>IssueLog]
    figures[figures.py<br/>README / notebook charts] --> viz[viz.py<br/>shared chart style]
```

| Module | Responsibility | Pure? |
|---|---|---|
| `config.py` | Load and validate the TOML configuration (scenarios, horizon, roles, countries, sites, closures, thresholds). | yes |
| `inputs.py` | Read the CSV files, check required columns, coerce months and numbers, count dropped rows. | reads files |
| `keys.py` | One normalisation rule for names (`[codes]`, spacing, case) used by every join. | yes |
| `business_days.py` | Holiday calendars per country + site overrides; comparison with a manual sheet. | yes |
| `standards.py` | Time-standard validation with `difflib` suggestions; planned activities without a standard. | yes |
| `capacity.py` | Plan cleaning (scenarios, sites, horizon, excluded statuses) and the FTE detail. | yes |
| `gap.py` | Headcount validation, monthly gap, hiring advice and productivity sensitivity. | yes |
| `actual_vs_plan.py` | Actuals up to the cut-off and each scenario after it, as one series; seam check. | yes |
| `issues.py` | The pending-issues log shared by all steps. | yes |
| `pipeline.py` | Orchestration: one function per CLI command, returning dataclasses. | yes |
| `export.py`, `reports.py` | Date-prefixed workbooks: Excel tables for summaries, DuckDB for the large detail. | writes files |
| `cli.py`, `__main__.py` | `capacity-planner` console script and `python -m capacity_planner`. | prints |
| `synthetic.py` | Deterministic synthetic network (seed 42) with realistic data-quality problems. | yes |
| `figures.py`, `viz.py` | Charts for the README and the notebook (matplotlib, no pyplot state). | yes |

## Design rules

* **Library code logs, the CLI prints.** Modules use `logging`; only `cli.py` writes to stdout.
* **Diagnostics never fail silently.** A row that is dropped, unmapped or unparsable is
  counted and lands in the *Pending issues* sheet with *where to fix it* (`fix_in`).
* **Small pure functions over DataFrames.** No global state; the pipeline functions return
  dataclasses (`PlanRun`, `GapRun`, `ActualVsPlanRun`, `CalendarRun`) that tests inspect.
* **pandas 2.2 and 3.x.** No `inplace=True`, no chained assignment, strings handled through
  `astype("string")`, `.loc` / `.assign` everywhere.
* **OS independent.** `pathlib`, UTF-8 everywhere, CSV written with LF line endings; CI runs on
  Ubuntu and Windows.
* **Configuration over code.** Sites, locations, closures, workday hours and thresholds live in
  a TOML file (`--config my.toml`); the defaults ship inside the package.

## Performance

The detail table (one row per scenario, month, site, activity and role) is the only large
object. It is computed with vectorised merges and written with DuckDB's xlsx writer, which
needs seconds for hundreds of thousands of rows; when that extension is unavailable the
writer falls back to xlsxwriter in constant-memory mode (row by row) and logs it. Summary
workbooks are small and are written as real Excel tables (filters, frozen header) so planners
can pivot them directly.
