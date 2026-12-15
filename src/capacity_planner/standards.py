"""Time standards (minutes per activity and role) treated as validated master data.

Before a single FTE is computed, the standards are checked against the activity
master data and against what the plan actually needs:

* unknown site or role                -> dropped, reported
* invalid minutes (empty, negative)   -> dropped, reported
* name not in the master data         -> dropped, reported with a suggested name
* zero minutes                        -> kept (contributes 0 FTE), reported
* duplicates                          -> resolved by policy (max/mean/first), reported
* planned activity without a standard -> reported as an *error*: it cannot be staffed
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from difflib import SequenceMatcher

import pandas as pd

from .config import Config
from .issues import IssueLog
from .keys import activity_keys, clean_series

log = logging.getLogger(__name__)

STANDARD_COLUMNS = ["site", "study", "activity", "key", "role", "minutes"]
FIX_STANDARDS = "time_standards.csv (site time sheet)"


def suggest_name(
    name: str, candidates: Iterable[str], threshold: float
) -> tuple[str, float] | None:
    """Closest candidate to ``name`` (case-insensitive) if its similarity >= ``threshold``."""
    best: tuple[str, float] | None = None
    for candidate in candidates:
        ratio = SequenceMatcher(None, name.lower(), candidate.lower()).ratio()
        if ratio >= threshold and (best is None or ratio > best[1]):
            best = (candidate, ratio)
    return best


def resolve_standards(
    standards: pd.DataFrame,
    master: pd.DataFrame,
    config: Config,
    issues: IssueLog,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Validate the time standards and return ``(resolved, unmatched)``.

    ``resolved`` has one row per site, activity key and role. ``unmatched`` keeps the
    standards whose names are not in the master data (with their suggestion), so the
    missing-standard check can point at them.
    """
    std = standards.copy()
    for column in ("site", "study", "activity", "role"):
        std[column] = clean_series(std[column])
    std["minutes"] = pd.to_numeric(std["minutes"], errors="coerce")
    std["key"] = activity_keys(std["study"], std["activity"])

    codes = config.map_sites(std["site"])
    unknown_site = codes.isna()
    for site, group in std[unknown_site].groupby("site", sort=True):
        issues.add(
            "Unknown site in time standards",
            site=str(site),
            rows=len(group),
            detail="Not a configured site code, site name or location; standards ignored.",
            fix_in=FIX_STANDARDS,
        )
    std["site"] = codes.where(~unknown_site, std["site"])
    unknown_role = ~unknown_site & ~std["role"].isin(list(config.roles))
    for (site, role), group in std[unknown_role].groupby(["site", "role"], sort=True):
        hint = suggest_name(str(role), config.roles, config.rules.similarity_threshold)
        issues.add(
            "Unknown role in time standards",
            site=str(site),
            role=str(role),
            rows=len(group),
            detail="The role is not in the configured role list; its minutes are ignored.",
            fix_in=FIX_STANDARDS,
            suggestion=hint[0] if hint else "",
            similarity=hint[1] if hint else None,
        )
    invalid = ~unknown_site & ~unknown_role & (std["minutes"].isna() | (std["minutes"] < 0))
    for row in std[invalid].itertuples(index=False):
        issues.add(
            "Invalid minutes",
            site=row.site,
            study=row.study,
            activity=row.activity,
            role=row.role,
            rows=1,
            detail="Minutes must be a number >= 0.",
            fix_in=FIX_STANDARDS,
        )
    std = std[~(unknown_site | unknown_role | invalid)]

    master_keys = set(activity_keys(master["study"], master["activity"]))
    by_study = (
        master.assign(study_key=clean_series(master["study"]).str.lower())
        .groupby("study_key")["activity"]
        .apply(lambda names: sorted(clean_series(names).unique()))
        .to_dict()
    )
    not_in_master = ~std["key"].isin(master_keys)
    unmatched_rows = []
    for (site, study, activity), group in std[not_in_master].groupby(
        ["site", "study", "activity"], sort=True
    ):
        candidates = by_study.get(str(study).lower(), [])
        hint = suggest_name(str(activity), candidates, config.rules.similarity_threshold)
        issues.add(
            "Standard name not in master data",
            site=str(site),
            study=str(study),
            activity=str(activity),
            rows=len(group),
            detail="No activity with this name exists for the study; the standard is unused.",
            fix_in=FIX_STANDARDS,
            suggestion=hint[0] if hint else "",
            similarity=hint[1] if hint else None,
        )
        unmatched_rows.append(
            {
                "site": site,
                "study": study,
                "activity": activity,
                "suggestion": hint[0] if hint else "",
                "similarity": hint[1] if hint else None,
            }
        )
    unmatched = pd.DataFrame(
        unmatched_rows, columns=["site", "study", "activity", "suggestion", "similarity"]
    )
    std = std[~not_in_master]

    zero = std["minutes"] == 0
    for row in std[zero].itertuples(index=False):
        issues.add(
            "Zero minutes",
            site=row.site,
            study=row.study,
            activity=row.activity,
            role=row.role,
            rows=1,
            detail="A 0-minute standard adds no workload; remove the row or fill the minutes.",
            fix_in=FIX_STANDARDS,
        )

    resolved = _resolve_duplicates(std, config.rules.duplicate_standard_policy, issues)
    log.info("Time standards: %d valid rows, %d unmatched names", len(resolved), len(unmatched))
    return resolved[STANDARD_COLUMNS].reset_index(drop=True), unmatched


def _resolve_duplicates(std: pd.DataFrame, policy: str, issues: IssueLog) -> pd.DataFrame:
    group_cols = ["site", "key", "role"]
    sizes = std.groupby(group_cols)["minutes"].transform("size")
    duplicated = std[sizes > 1]
    for (site, _key, role), group in duplicated.groupby(group_cols, sort=True):
        values = ", ".join(f"{m:g}" for m in group["minutes"])
        issues.add(
            "Duplicate standard",
            site=str(site),
            study=str(group["study"].iloc[0]),
            activity=str(group["activity"].iloc[0]),
            role=str(role),
            rows=len(group),
            detail=f"Minutes found: {values}; kept the {policy} as configured.",
            fix_in=FIX_STANDARDS,
        )
    aggregations = {"study": "first", "activity": "first", "minutes": policy}
    return std.groupby(group_cols, as_index=False, sort=False).agg(aggregations)


def report_missing_standards(
    plan: pd.DataFrame,
    standards: pd.DataFrame,
    unmatched: pd.DataFrame,
    base_scenario: str,
    issues: IssueLog,
) -> pd.DataFrame:
    """Planned activities with no time standard at their site (they cannot be staffed).

    Returns one row per site and activity with the planned rows and quantity affected.
    The quantity reported is the base scenario's (or all scenarios when the base
    scenario is not in the plan).
    """
    covered = standards[["site", "key"]].drop_duplicates().assign(_covered=True)
    flagged = plan.merge(covered, on=["site", "key"], how="left")
    gaps = flagged[flagged["_covered"].isna()]
    columns = ["site", "study", "activity", "rows", "quantity"]
    if gaps.empty:
        return pd.DataFrame(columns=columns)
    has_base = (gaps["scenario"] == base_scenario).any()
    scope = gaps[gaps["scenario"] == base_scenario] if has_base else gaps
    rows = gaps.groupby(["site", "study", "activity"], as_index=False).size()
    qty = scope.groupby(["site", "study", "activity"], as_index=False)["quantity"].sum()
    missing = rows.merge(qty, on=["site", "study", "activity"], how="left").rename(
        columns={"size": "rows"}
    )
    missing["quantity"] = missing["quantity"].fillna(0.0)
    label = base_scenario if has_base else "all scenarios"
    for row in missing.itertuples(index=False):
        hint = unmatched[
            (unmatched["site"] == row.site)
            & (unmatched["study"].str.lower() == str(row.study).lower())
            & (unmatched["suggestion"] == row.activity)
        ]
        suggestion = ""
        similarity = None
        if not hint.empty:
            suggestion = f"Rename '{hint['activity'].iloc[0]}' to '{row.activity}'"
            similarity = float(hint["similarity"].iloc[0])
        issues.add(
            "Missing time standard",
            severity="error",
            site=row.site,
            study=row.study,
            activity=row.activity,
            rows=int(row.rows),
            quantity=float(row.quantity),
            detail=f"No minutes per role at this site; planned quantity ({label}) "
            "cannot be staffed.",
            fix_in=FIX_STANDARDS,
            suggestion=suggestion,
            similarity=similarity,
        )
    return missing[columns]
