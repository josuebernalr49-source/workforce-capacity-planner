# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed
- README: link to [clinical-planning-database](https://github.com/josuebernalr49-source/clinical-planning-database), whose SQL gives the same results as this code.

## [1.0.0] - 2026-12-15

### Added
- Business-day calendars per site and month from country holidays (MX, CR, PE, CL, UY) with
  site closures and worked holidays, and a comparison against a manual business-day sheet.
- FTE by scenario, month, site, activity and role (`quantity x minutes / 60 / workday hours /
  business days`) with summaries by site-role-month, site-month and scenario-month and peaks.
- Time-standard validation as master data: unknown sites and roles, invalid and zero minutes,
  duplicates (configurable policy) and names not in the master data, with `difflib`
  suggestions; planned activities without a standard reported with the quantity they block.
- Plan cleaning: unknown scenarios and sites, non-positive quantities, months outside the
  horizon and excluded study statuses (*Cancelled*) removed and counted.
- Staffing gap against headcount with utilization bands, `ceil` hiring need, hiring advice
  (hire, overtime or temporary staff, part-time or shared cover) and +/-10% productivity
  sensitivity.
- Unified actual + plan series by cut-off date for all scenarios, with a site x month summary,
  missing-month report and seam check.
- One pending-issues table shared by every step (severity, location, rows, file to fix,
  suggestion).
- Date-prefixed Excel workbooks: summaries as Excel tables (xlsxwriter) and the large detail
  through DuckDB's xlsx writer, with a constant-memory xlsxwriter fallback.
- `capacity-planner` CLI (`generate-data`, `calendar`, `plan`, `gap`, `actual-vs-plan`,
  `demo`), also available as `python -m capacity_planner`; TOML configuration with validation.
- Deterministic synthetic network (seed 42) with realistic data-quality problems, sample data
  in `data/sample/`.
- README charts (`scripts/make_figures.py`), walkthrough notebook, architecture, methodology,
  data dictionary and four ADRs.
- Test suite (pytest, ~98% coverage) and CI on Python 3.11-3.14, Ubuntu and Windows.
