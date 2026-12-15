from __future__ import annotations

import numpy as np
import pandas as pd

from capacity_planner import business_days_table, generate
from capacity_planner.synthetic import (
    ACTUALS_START,
    CUTOFF,
    PLAN_END,
    PLAN_START,
    SITE_STUDIES,
    future_window,
    manual_calendar,
)


def test_generation_is_deterministic(config, inputs) -> None:
    first = generate(config, seed=42)
    second = generate(config, seed=42)
    assert first.keys() == second.keys()
    for name in first:
        pd.testing.assert_frame_equal(first[name], second[name])
    assert len(first["plan"]) == len(inputs.plan)


def test_plan_and_actuals_cover_the_expected_windows(inputs) -> None:
    plan, actuals = inputs.plan, inputs.actuals
    assert plan["month"].min() == PLAN_START
    assert plan["month"].max() <= PLAN_END
    assert actuals["month"].min() == ACTUALS_START
    assert actuals["month"].max() == CUTOFF
    assert set(plan["site"]) == {"ALB", "BRS", "CMB", "DUN", "EVA"}
    assert set(plan["scenario"]) == {"Pessimistic", "Conservative", "Optimistic"}
    glacier = plan[plan["study"] == "GLACIER-150"]
    assert set(glacier["scenario"]) == {"Optimistic"}  # cancelled, still in one sheet
    assert (plan["quantity"] > 0).all()


def test_scenarios_shift_pipeline_starts() -> None:
    fjord = next(s for s in SITE_STUDIES if s.study == "FJORD-220" and s.site == "ALB")
    windows = {name: future_window(fjord, name) for name in ("Pessimistic", "Optimistic")}
    assert windows["Optimistic"] is not None
    assert windows["Pessimistic"] is not None
    assert windows["Optimistic"][1] < windows["Pessimistic"][1]  # starts earlier


def test_imperfect_inputs_are_injected(inputs) -> None:
    std, headcount = inputs.time_standards, inputs.headcount
    assert "Lab Tech" in set(std["role"])
    assert "Research Assistant" in set(headcount["role"])
    lumen = std[
        (std["site"] == "ALB")
        & (std["activity"] == "Visit 2")
        & (std["role"] == "Study Nurse")
        & (std["study"] == "LUMEN-118")
    ]
    assert sorted(lumen["minutes"]) == [30, 35]
    assert "CMB Temporal" in set(inputs.actuals["site"])
    assert (headcount["headcount_fte"] > 0).all()


def test_manual_calendar_has_the_classic_mistakes(config) -> None:
    rng = np.random.default_rng(1)
    sheet = manual_calendar(config, rng)
    assert len(sheet) == 5 * 61
    computed = business_days_table(config, PLAN_START, PLAN_END)
    merged = sheet.merge(computed, on=["site", "month"], suffixes=("_manual", ""))
    wrong = merged[merged["business_days_manual"] != merged["business_days"]]
    assert len(wrong) > 6  # movable holidays and closures, not only the typos
    other = manual_calendar(config, np.random.default_rng(2))
    assert not other.equals(sheet)  # the typos depend on the seed
