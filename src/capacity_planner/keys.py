"""Name cleaning and the join key shared by plan, time standards and master data.

Exports from different systems spell the same activity differently: a bracketed
sponsor code (``[P-0042] ATLAS-301``), double spaces, trailing blanks, mixed case.
Every table is joined through one key built the same way everywhere:

    activity_key = lower(clean(study) + "/" + clean(activity))
"""

from __future__ import annotations

import math
import re

import pandas as pd

_BRACKETS = re.compile(r"\[[^\]]*\]")
_SPACES = re.compile(r"\s+")


def clean_text(value: object) -> str:
    """Drop bracketed codes, collapse inner whitespace and trim.

    >>> clean_text("  [P-0042]  ATLAS-301 ")
    'ATLAS-301'
    """
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    text = _BRACKETS.sub(" ", str(value))
    return _SPACES.sub(" ", text).strip()


def activity_key(study: object, activity: object) -> str:
    """Join key for one study/activity pair (lower case, cleaned)."""
    return f"{clean_text(study)}/{clean_text(activity)}".lower()


def clean_series(values: pd.Series) -> pd.Series:
    """Vectorized :func:`clean_text` that keeps the index and returns a string series."""
    text = values.astype("string").fillna("")
    text = text.str.replace(_BRACKETS.pattern, " ", regex=True)
    text = text.str.replace(_SPACES.pattern, " ", regex=True)
    return text.str.strip()


def activity_keys(study: pd.Series, activity: pd.Series) -> pd.Series:
    """Vectorized :func:`activity_key`."""
    return (clean_series(study) + "/" + clean_series(activity)).str.lower()
