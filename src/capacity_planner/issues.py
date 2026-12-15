"""One pending-issues table for everything that needs a human fix.

Nothing is dropped silently: every row that cannot be used (unknown site, missing
time standard, cancelled study, invalid number...) ends up here with how many rows
and how much planned quantity it affects, where to fix it and, when possible, a
suggested correction.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

ISSUE_COLUMNS = [
    "severity",
    "issue_type",
    "site",
    "study",
    "activity",
    "role",
    "rows",
    "quantity",
    "detail",
    "fix_in",
    "suggestion",
    "similarity",
]
SEVERITIES = ("error", "warning", "info")


class IssueLog:
    """Collects issues while the pipeline runs and renders them as a table."""

    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []

    def __len__(self) -> int:
        return len(self._rows)

    def add(
        self,
        issue_type: str,
        *,
        severity: str = "warning",
        site: str = "",
        study: str = "",
        activity: str = "",
        role: str = "",
        rows: int = 0,
        quantity: float = 0.0,
        detail: str = "",
        fix_in: str = "",
        suggestion: str = "",
        similarity: float | None = None,
    ) -> None:
        """Record one issue. ``severity`` is ``error`` (blocks staffing), ``warning`` or
        ``info``."""
        if severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}, got {severity!r}")
        self._rows.append(
            {
                "severity": severity,
                "issue_type": issue_type,
                "site": site,
                "study": study,
                "activity": activity,
                "role": role,
                "rows": int(rows),
                "quantity": round(float(quantity), 2),
                "detail": detail,
                "fix_in": fix_in,
                "suggestion": suggestion,
                "similarity": None if similarity is None else round(float(similarity), 2),
            }
        )

    def to_frame(self) -> pd.DataFrame:
        """Issues sorted by severity, type and location."""
        frame = pd.DataFrame(self._rows, columns=ISSUE_COLUMNS)
        if frame.empty:
            return frame
        order = {name: i for i, name in enumerate(SEVERITIES)}
        frame = frame.assign(_order=frame["severity"].map(order))
        frame = frame.sort_values(
            ["_order", "issue_type", "site", "study", "activity", "role"], kind="stable"
        )
        return frame.drop(columns="_order").reset_index(drop=True)

    def count(self, issue_type: str | None = None, severity: str | None = None) -> int:
        """Number of issues, optionally filtered by type and/or severity."""
        return sum(
            1
            for row in self._rows
            if (issue_type is None or row["issue_type"] == issue_type)
            and (severity is None or row["severity"] == severity)
        )
