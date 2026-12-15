"""workforce-capacity-planner: from activity forecast to staffing plan.

FTE by site, role and month under three scenarios, with country-specific business-day
calendars, validated time standards, staffing gaps and a unified actual-vs-plan series.

Typical use::

    from capacity_planner import load_config, load_inputs, run_plan

    config = load_config()
    run = run_plan(load_inputs("data/sample"), config)
    run.fte_by_site_role()
"""

from __future__ import annotations

from .business_days import business_days_table, compare_calendars, public_holidays
from .capacity import fte
from .config import Config, ConfigError, load_config
from .gap import hiring_need
from .inputs import InputError, Inputs, load_inputs
from .keys import activity_key, clean_text
from .pipeline import run_actual_vs_plan, run_calendar, run_gap, run_plan
from .synthetic import generate, write_dataset

__version__ = "1.0.0"

__all__ = [
    "Config",
    "ConfigError",
    "InputError",
    "Inputs",
    "__version__",
    "activity_key",
    "business_days_table",
    "clean_text",
    "compare_calendars",
    "fte",
    "generate",
    "hiring_need",
    "load_config",
    "load_inputs",
    "public_holidays",
    "run_actual_vs_plan",
    "run_calendar",
    "run_gap",
    "run_plan",
    "write_dataset",
]
