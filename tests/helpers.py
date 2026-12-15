"""Small helpers shared by the tests."""

from __future__ import annotations

import pandas as pd


def frame(rows: list[tuple[object, ...]], columns: str) -> pd.DataFrame:
    """Small DataFrame from tuples; ``columns`` is a space-separated list of names."""
    return pd.DataFrame(rows, columns=columns.split())
