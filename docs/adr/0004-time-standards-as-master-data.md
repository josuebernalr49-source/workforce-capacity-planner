# ADR 0004 - Time standards are validated master data

* Status: Accepted
* Date: 2026-12-15

## Context

Minutes per activity and role are maintained by each site in a time sheet. Typical problems:
renamed activities (`Ext. End` for *Extension End*), roles typed differently (`Lab Tech`),
duplicated rows with different values, zero minutes, text in a numeric column and
activities with no standard at all. A plain join silently drops all of them, so the plan
under-states the workload and nobody knows why.

## Decision

Treat the time standards as master data with explicit validation before any FTE is
computed: map sites through codes, names and locations; check roles and minutes; compare
names with the master data through one normalisation rule (codes in brackets, spacing and
case ignored) and suggest the closest name with `difflib` (ratio >= 0.6); resolve duplicates
by a configured policy (`max`, never under-staff); and list every planned activity without a
standard as an error with the quantity affected and the exact rename that fixes it. All of it
goes to one *Pending issues* table with the file to fix (`fix_in`).

## Consequences

* Data-quality problems are fixed at the source, by the site that owns the sheet, instead of
  being patched in the code.
* The share of planned activities with a standard is a reported KPI (98.5% on the synthetic
  data), so coverage gaps are visible to management.
* Suggestions can be wrong; they are advice in the issue table, never applied automatically.
