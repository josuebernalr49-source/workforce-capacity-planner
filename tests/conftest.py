"""Shared fixtures: one synthetic dataset (seed 42) and the runs built on it, per session.

Session fixtures are shared between tests, so tests must not modify them in place
(use ``.copy()`` or build a small frame of their own).
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")  # never open a window, also on CI runners without a display

from pathlib import Path

import pytest

from capacity_planner import (
    Config,
    Inputs,
    load_config,
    load_inputs,
    run_actual_vs_plan,
    run_gap,
    run_plan,
    write_dataset,
)
from capacity_planner.pipeline import ActualVsPlanRun, GapRun, PlanRun

CUTOFF = "2026-11-30"


@pytest.fixture(scope="session")
def config() -> Config:
    return load_config()


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory: pytest.TempPathFactory, config: Config) -> Path:
    folder = tmp_path_factory.mktemp("synthetic") / "data"
    write_dataset(folder, config, seed=42)
    return folder


@pytest.fixture(scope="session")
def inputs(data_dir: Path) -> Inputs:
    return load_inputs(data_dir)


@pytest.fixture(scope="session")
def plan_run(inputs: Inputs, config: Config) -> PlanRun:
    return run_plan(inputs, config)


@pytest.fixture(scope="session")
def gap_run(inputs: Inputs, config: Config) -> GapRun:
    return run_gap(inputs, config)


@pytest.fixture(scope="session")
def avp_run(inputs: Inputs, config: Config) -> ActualVsPlanRun:
    return run_actual_vs_plan(inputs, config, CUTOFF)
