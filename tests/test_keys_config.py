from __future__ import annotations

from importlib import resources
from pathlib import Path

import pandas as pd
import pytest

from capacity_planner import ConfigError, activity_key, clean_text, load_config
from capacity_planner.issues import IssueLog
from capacity_planner.keys import activity_keys, clean_series


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  [P-0107]  EMBER-404 ", "EMBER-404"),
        ("Visit  3 ", "Visit 3"),
        ("Infant Visit 2 (Month 2)", "Infant Visit 2 (Month 2)"),
        (None, ""),
        (float("nan"), ""),
        (42, "42"),
    ],
)
def test_clean_text(raw: object, expected: str) -> None:
    assert clean_text(raw) == expected


def test_activity_key_ignores_case_codes_and_spacing() -> None:
    assert activity_key("[P-0107] EMBER-404", "Weekly  Remote Contact") == (
        "ember-404/weekly remote contact"
    )
    assert activity_key("JUNIPER-500", "SCREENING") == activity_key("JUNIPER-500", "Screening")


def test_vectorized_keys_match_scalar_version() -> None:
    study = pd.Series(["[X] ATLAS-301", None, "LUMEN-118"], index=[10, 11, 12])
    activity = pd.Series(["Visit  3 ", "Visit 1", "VISIT 2"], index=[10, 11, 12])
    keys = activity_keys(study, activity)
    assert list(keys.index) == [10, 11, 12]
    assert keys.tolist() == [activity_key(s, a) for s, a in zip(study, activity, strict=True)]
    assert clean_series(pd.Series([pd.NA, " a  b "], dtype="string")).tolist() == ["", "a b"]


def test_default_config(config) -> None:
    assert list(config.sites) == ["ALB", "BRS", "CMB", "DUN", "EVA"]
    assert config.rules.scenarios == ("Pessimistic", "Conservative", "Optimistic")
    assert config.rules.base_scenario == "Conservative"
    assert len(config.roles) == 8
    assert {s.country for s in config.sites.values()} == {"MX", "CR", "PE", "CL", "UY"}
    assert config.site("ALB").workday_hours == 8.0


def test_locations_and_names_map_to_site_codes(config) -> None:
    values = pd.Series(["ALB Norte", "alb", "Brisa Clinical Unit", " CMB  Movil ", "Nowhere"])
    assert config.map_sites(values).tolist() == ["ALB", "ALB", "BRS", "CMB", None]


def test_resolve_scenarios(config) -> None:
    assert config.resolve_scenarios("all") == list(config.rules.scenarios)
    assert config.resolve_scenarios(None) == list(config.rules.scenarios)
    assert config.resolve_scenarios("Optimistic") == ["Optimistic"]
    assert config.resolve_scenarios(["Optimistic", "Pessimistic"]) == ["Pessimistic", "Optimistic"]
    with pytest.raises(ConfigError, match="Unknown scenario"):
        config.resolve_scenarios(["Base"])
    with pytest.raises(ConfigError, match="Unknown site"):
        config.site("XYZ")


def _default_toml() -> str:
    text = resources.files("capacity_planner").joinpath("default_config.toml").read_text("utf-8")
    return text.replace("\r\n", "\n")  # same text whatever the checkout line endings


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('base_scenario = "Conservative"', 'base_scenario = "Base"', "base_scenario"),
        ("similarity_threshold = 0.6", "similarity_threshold = 1.5", "similarity_threshold"),
        ("utilization_surplus = 0.60", "utilization_surplus = 0.95", "utilization_surplus"),
        ('duplicate_standard_policy = "max"', 'duplicate_standard_policy = "min"', "policy"),
        ("seam_months = 3", "seam_months = 0", "seam_months"),
        ("spike_max_months = 3", "spike_max_months = -1", "spike_max_months"),
        ("productivity_sensitivity = 0.10", "productivity_sensitivity = 1.0", "productivity"),
        ('horizon_end = "2031-12"', 'horizon_end = "2025-12"', "horizon_start"),
        ('country = "UY"', 'country = "AQ"', "without"),
        ("[countries.UY]\nworkday_hours = 8.0", "[countries.UY]\nworkday_hours = 0", "positive"),
        ("[roles]", "[roles_renamed]", "roles"),
    ],
)
def test_invalid_config_is_rejected(tmp_path: Path, old: str, new: str, message: str) -> None:
    text = _default_toml()
    assert old in text
    path = tmp_path / "config.toml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_config(path)


def test_custom_config_file(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        _default_toml().replace(
            "[countries.CL]\nworkday_hours = 8.0", "[countries.CL]\nworkday_hours = 8.4"
        ),
        encoding="utf-8",
    )
    assert load_config(path).site("DUN").workday_hours == 8.4


def test_issue_log_orders_by_severity_and_counts() -> None:
    log = IssueLog()
    assert log.to_frame().empty
    log.add("Zero minutes", severity="info", site="BRS")
    log.add("Missing time standard", severity="error", site="EVA", quantity=12.345)
    log.add("Duplicate standard", site="ALB")
    table = log.to_frame()
    assert table["severity"].tolist() == ["error", "warning", "info"]
    assert table.loc[0, "quantity"] == 12.35
    assert len(log) == 3
    assert log.count(severity="error") == 1
    assert log.count("Zero minutes") == 1
    with pytest.raises(ValueError, match="severity"):
        log.add("Bad", severity="fatal")
