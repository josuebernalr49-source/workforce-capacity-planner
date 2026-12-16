# workforce-capacity-planner

**From activity forecast to staffing plan: FTE by site, role and month under three scenarios,
with country-specific business-day calendars.**

[![CI](https://github.com/josuebernalr49-source/workforce-capacity-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/josuebernalr49-source/workforce-capacity-planner/actions/workflows/ci.yml)
![Python 3.11-3.14](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

**English** | [Español](README.es.md)

> **Context.** This repository is a clean-room re-implementation of work I did on the business planning team of a multi-site clinical research network (2026). The original system runs on confidential data, so everything here — sites, studies, participants and volumes — is synthetic, produced by the generator in this repo, and all names are fictional. No proprietary code or data was reused.

## The business problem

A network of research sites in five countries runs a portfolio of studies. Operations has a
monthly forecast of activities (visits, phone contacts, adverse-event follow-ups, data
queries...) in three scenarios, and has to answer one question every month:

> *Can the staff we have absorb the plan - and if not, where, when and which role falls short?*

Answering it by hand meant combining a forecast sheet, per-site time standards, a manually
maintained business-day sheet and the current headcount. Each source had its own problems:
holidays that move every year, activity names that do not match, duplicated or zero time
standards, cancelled studies still in the optimistic plan, and actual-vs-plan reports that
counted the history once per scenario.

## What it does

| Command | Answers |
|---|---|
| `capacity-planner calendar --compare` | How many business days does each site have per month, and where is the manual sheet wrong? |
| `capacity-planner plan --scenario all` | How many FTE does each site need, per role and month, in each scenario? |
| `capacity-planner gap` | Where does the base scenario exceed the current headcount, and is it a hire, overtime or part-time cover? |
| `capacity-planner actual-vs-plan --cutoff 2026-11-30` | How does the plan continue the actuals, without double counting? |
| `capacity-planner demo` | All of the above, end to end, on fresh synthetic data. |

Along the way it validates every input and writes one **Pending issues** table (what is
wrong, where, how many rows, which file to fix, and a suggested fix), and it exports
date-prefixed Excel workbooks ready for pivot tables.

## Architecture

```mermaid
flowchart LR
    P[plan.csv<br/>3 scenarios] --> PP[prepare_plan]
    S[time_standards.csv] --> RS[resolve_standards]
    M[master data] --> PP & RS
    CFG[(config TOML)] --> BD[business_days_table]
    PP & RS & BD --> FTE[compute_fte<br/>detail]
    FTE --> SUM[summaries]
    SUM --> GAP[gap + hiring advice]
    H[headcount.csv] --> GAP
    A[actuals.csv] --> AVP[actual vs plan]
    PP --> AVP
    PP & RS & GAP & AVP -.-> ISS[[Pending issues]]
    SUM & GAP & AVP & ISS --> XL[(Excel<br/>DuckDB + xlsxwriter)]
```

More diagrams and the module map: [docs/architecture.md](docs/architecture.md).

## Results

All numbers come from the synthetic network (seed 42) in [`data/sample/`](data/sample) and are
reproduced by `python scripts/make_figures.py`.

### Required FTE by role vs headcount

![Required FTE by role vs current headcount](docs/img/01_fte_by_role.png)

At network level, study nurses and data entry specialists run above their headcount from
October 2027 to June 2028, and sub-investigators and coordinators exceed it at the April 2028
peak, when the pipeline studies ramp up on top of the running ones.

| Role | Headcount | Dec 2026 | Dec 2027 | Peak FTE | Peak month |
|---|---:|---:|---:|---:|---:|
| Principal Investigator | 3.5 | 0.59 | 0.85 | 1.17 | 2028-04 |
| Sub-Investigator | 4.5 | 2.55 | 3.54 | 4.79 | 2028-04 |
| Study Nurse | 6.0 | 3.66 | 5.21 | 7.01 | 2028-04 |
| Study Coordinator | 6.5 | 3.56 | 4.87 | 6.65 | 2028-04 |
| Pharmacist | 1.5 | 0.48 | 0.77 | 1.01 | 2028-04 |
| Lab Technician | 3.0 | 1.48 | 2.03 | 2.77 | 2028-04 |
| Data Entry Specialist | 6.0 | 4.14 | 5.41 | 7.27 | 2028-04 |
| Call Center Agent | 1.5 | 0.57 | 0.60 | 0.83 | 2028-04 |

### Where and when staff runs short

![FTE short by site and month](docs/img/02_gap_heatmap.png)

The network total hides it, so the gap is computed per site and role and never netted
between roles: BRS is short from the first month and peaks in 2028; the small plan-only site
(EVA) needs part-time cover rather than hires.

Peak monthly FTE short (sum over roles of the positive gaps), Conservative scenario:

| Site | 2027 | 2028 | 2029 | 2030 | 2031 |
|---|---:|---:|---:|---:|---:|
| ALB | 1.45 | 2.15 | 0.00 | 0.00 | 0.00 |
| BRS | 1.65 | 3.70 | 0.20 | 0.03 | 0.00 |
| CMB | 0.46 | 0.84 | 0.06 | 0.00 | 0.00 |
| DUN | 0.03 | 0.06 | 0.06 | 0.06 | 0.06 |
| EVA | 0.21 | 0.29 | 0.30 | 0.31 | 0.17 |

### Three scenarios against today's headcount

![Network FTE by scenario](docs/img/03_fte_by_scenario.png)

Only the Optimistic scenario exceeds the total headcount, yet the Conservative one already
leaves specific site-roles short (above). The plan holds only today's portfolio - no new
studies - so the decline after 2029 is a floor, not a forecast.

| Year (avg FTE) | Pessimistic | Conservative | Optimistic |
|---|---:|---:|---:|
| 2027 | 16.7 | 23.0 | 28.2 |
| 2028 | 14.4 | 23.8 | 31.9 |
| 2029 | 9.6 | 14.0 | 18.2 |
| 2030 | 7.7 | 9.2 | 11.0 |
| 2031 | 3.1 | 3.2 | 3.8 |
| Peak month | 20.3 (2028-02) | 31.5 (2028-04) | 38.0 (2028-04) |

### Actual vs plan, one series per scenario

![Actual vs plan](docs/img/04_actual_vs_plan.png)

Actuals appear once, up to the cut-off; each scenario continues from there.

| Year | Actual | Plan Pessimistic | Plan Conservative | Plan Optimistic |
|---|---:|---:|---:|---:|
| 2025 | 21,119 |  |  |  |
| 2026 | 23,549 | 1,915 | 2,027 | 2,097 |
| 2027 |  | 21,976 | 28,168 | 33,248 |
| 2028 |  | 18,333 | 29,204 | 38,433 |
| 2029 |  | 11,891 | 17,262 | 22,981 |
| 2030 |  | 10,200 | 13,051 | 15,578 |
| 2031 |  | 4,233 | 5,691 | 7,848 |

(2026 plan values are December only; actuals run January-November.)

## Quickstart

```bash
git clone https://github.com/josuebernalr49-source/workforce-capacity-planner.git
cd workforce-capacity-planner
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

capacity-planner generate-data --out data/sample      # synthetic inputs (seed 42)
capacity-planner calendar --year 2027 --compare       # business days vs the manual sheet
capacity-planner plan --scenario all                  # FTE by site, role and month
capacity-planner gap                                  # gap vs headcount and hiring advice
capacity-planner actual-vs-plan --cutoff 2026-11-30   # actuals + plan, no double counting
capacity-planner demo --out output                    # everything, end to end (~4 s)
```

`python -m capacity_planner ...` works too, and `--config my_config.toml` replaces the
built-in configuration (sites, closures, workday hours, thresholds).

An excerpt of `capacity-planner demo --out output --run-date 2026-12-15`:

```text
[3/5] Capacity plan, all scenarios
Plan rows used: 10,511 of 10,559  |  detail rows: 50,688  |  computed in 0.2 s
Planned activities with a time standard: 98.5% (4,399 activities cannot be staffed yet)

Network FTE by scenario:
      scenario  avg_fte_2027  peak_fte peak_month
   Pessimistic          16.7      20.3    2028-02
  Conservative          23.0      31.5    2028-04
    Optimistic          28.2      38.0    2028-04

Pending issues (fix them at the source; details in the workbook):
  severity                       issue_type  issues  rows
     error            Missing time standard       5   442
   warning               Duplicate standard       1     2
   warning            Excluded study status       1    48
   warning              Invalid input value       1     1
   warning Standard name not in master data       2    10
   warning   Unknown role in time standards       1     1
   warning                     Zero minutes       2     2

Detail written with duckdb in 0.6 s
Written: output/2026-12-15 Capacity Plan - All scenarios - Detail.xlsx
Written: output/2026-12-15 Capacity Plan - All scenarios - Summary.xlsx

[4/5] Staffing gap
Site-roles that need cover (7 hire(s) recommended):
  site                  role  headcount_fte  peak_required_fte peak_month  months_in_deficit                    action
   BRS           Study Nurse            0.5              1.689    2028-04                 33                      Hire
   BRS Data Entry Specialist            1.0              1.951    2028-04                 24                      Hire
   ALB           Study Nurse            3.0              3.811    2028-04                 16                      Hire
   BRS     Study Coordinator            1.0              1.708    2028-04                 14                      Hire
   BRS      Sub-Investigator            0.5              1.185    2028-04                 24                      Hire
   ALB     Study Coordinator            3.0              3.603    2028-04                 15                      Hire
   ALB Data Entry Specialist            3.5              3.971    2028-04                 11 Part-time or shared cover
  ...

Sensitivity, +/-10% productivity - FTE short at each site-role's peak: 4.9 (better) / 7.1 (base) / 10.0 (worse)
```

(Columns trimmed for width.) The workbooks land in `output/`; the walkthrough notebook
[`notebooks/01_walkthrough.ipynb`](notebooks/01_walkthrough.ipynb) tells the same story with
the package API (`pip install jupyterlab` to run it).

## Project structure

```text
workforce-capacity-planner/
├── src/capacity_planner/
│   ├── cli.py, __main__.py       # capacity-planner <command> / python -m capacity_planner
│   ├── pipeline.py               # run_plan, run_gap, run_actual_vs_plan, run_calendar
│   ├── config.py                 # TOML configuration + validation
│   ├── default_config.toml       # sites, countries, closures, thresholds
│   ├── inputs.py, keys.py        # CSV loading and coercion, one name-normalisation rule
│   ├── business_days.py          # holiday calendars + manual-sheet comparison
│   ├── standards.py              # time-standard validation with difflib suggestions
│   ├── capacity.py               # plan cleaning, FTE detail, summaries
│   ├── gap.py                    # gap vs headcount, hiring advice, sensitivity
│   ├── actual_vs_plan.py         # unified actual + plan series, seam check
│   ├── issues.py                 # pending-issues log
│   ├── export.py, reports.py     # date-prefixed Excel (DuckDB + xlsxwriter)
│   ├── synthetic.py              # seeded synthetic network with realistic data problems
│   └── figures.py, viz.py        # README and notebook charts
├── tests/                        # pytest suite (unit + CLI end to end)
├── data/sample/                  # synthetic inputs (CSV)
├── docs/                         # architecture, methodology, data dictionary, ADRs, img/
├── notebooks/01_walkthrough.ipynb
├── scripts/make_figures.py       # rebuilds docs/img and prints the table views
├── .github/workflows/ci.yml      # lint, tests (3.11-3.14, Ubuntu + Windows), demo
└── pyproject.toml, Makefile, CHANGELOG.md, LICENSE
```

## How it works

For each scenario, month, site, activity and role:

```
FTE = quantity x minutes / 60 / workday_hours(country) / business_days(site, month)
```

*20 visits x 45 min = 15 h = 1.875 days of 8 h; over 20 business days that is 0.094 FTE.*

1. **Calendar** - weekdays minus the country's public holidays (`holidays` package) minus site
   closures; holidays a site works are kept as working days.
2. **Plan** - unknown scenarios and sites, non-positive quantities, months outside the horizon
   and excluded study statuses (*Cancelled*) are removed and counted.
3. **Time standards** - validated as master data: unknown roles and names get the closest valid
   name (difflib), duplicates follow a policy, planned activities without a standard become
   errors with the quantity they block.
4. **FTE** - computed once at the finest grain and summed (never averaged) to every summary.
5. **Gap** - per site and role and month; `ceil` of the gap plus advice (*Hire*, *Overtime or
   temporary staff*, *Part-time or shared cover*) and a +/-10% productivity sensitivity.
6. **Actual vs plan** - actuals up to the cut-off once, then each scenario; missing months listed.

Details: [methodology](docs/methodology.md) · [data dictionary](docs/data-dictionary.md) ·
[architecture](docs/architecture.md).

## Testing & quality

* `pytest`: 113 tests, ~98% line and branch coverage (the build fails under 90%). They cover
  well-known holidays and site overrides, hand-computed FTE, sums across every aggregation,
  each standards check, the hiring arithmetic, no double counting in the unified series,
  the Excel sheets written, and the CLI end to end.
* The same rules in SQL: [clinical-planning-database](https://github.com/josuebernalr49-source/clinical-planning-database)
  computes the FTE in DuckDB and gets the same 6,288 values, by scenario, site, role and month
  ([script](https://github.com/josuebernalr49-source/clinical-planning-database/blob/main/scripts/cross_check.py)).
* `ruff check` and `ruff format --check` (pyflakes, pycodestyle, isort, bugbear, pyupgrade...).
* CI on every push: lint, tests on Python 3.11, 3.12, 3.13 and 3.14 (Ubuntu) plus Windows, and
  the demo as a smoke test.
* Typed, documented public functions; `logging` in the library, prints only in the CLI;
  runs on pandas 2.2 and 3.x.

```bash
make lint      # ruff check + format check
make cov       # pytest with coverage
make demo      # end-to-end run into output/
make figures   # rebuild the README charts
```

## Design decisions

* [ADR 0001 - Business days are computed in code, not kept in a sheet](docs/adr/0001-business-days-in-code.md)
* [ADR 0002 - One FTE formula, computed at the finest grain](docs/adr/0002-fte-formula.md)
* [ADR 0003 - Scenarios as separate plans and a single actual series](docs/adr/0003-scenario-handling.md)
* [ADR 0004 - Time standards are validated master data](docs/adr/0004-time-standards-as-master-data.md)

## Impact in the original system

* Replaced a manual business-day sheet with code-based holiday calendars for four countries; the comparison surfaced 231 site-months where the manual sheet disagreed.
* Runtime ~65 s -> ~13 s; the ~360k-row detail is written in seconds with DuckDB.
* Unified actual + plan series by cut-off date for all scenarios, used in monthly operations reviews.

## Skills demonstrated

| Business Planning Partner competency | Where it shows |
|---|---|
| Capacity and workforce planning | Demand forecast -> FTE by site, role and month -> gap and hiring advice ([gap.py](src/capacity_planner/gap.py)) |
| Scenario planning and sensitivity | Three scenarios computed side by side, +/-10% productivity sensitivity, base-scenario staffing |
| Data quality and master-data governance | Time standards validated as master data, one pending-issues table with owner file and suggested fix |
| Calendar and assumption management | Country holiday calendars with site overrides, audited against the manual sheet |
| Executive and operational reporting | Date-prefixed Excel tables ready for pivots, charts with table views, actual vs plan for monthly reviews |
| Process automation | A monthly manual process turned into one command with tests and CI |
| Analytical engineering | pandas, NumPy, DuckDB, typed Python, pytest, GitHub Actions |

## Roadmap

* Availability factor per role (leave, training, meetings) and planned hires/leavers in the
  headcount.
* Cost view: FTE x loaded cost per role and country for the budget cycle.
* Weekly granularity for sites with strong intra-month peaks.
* Detail stored as Parquet and served to a small BI dashboard.

## License & author

MIT License - see [LICENSE](LICENSE). Built by **Josue Bernal**
([GitHub](https://github.com/josuebernalr49-source)).
