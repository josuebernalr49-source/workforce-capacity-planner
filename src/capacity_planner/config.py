"""Configuration: sites, countries, roles and planning rules.

The defaults live in ``default_config.toml`` (shipped inside the package) so that
planners can change a rule - a workday length, a site closure, a threshold -
without touching code. :func:`load_config` reads that file or any other TOML file
with the same structure and validates it before anything runs.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import pandas as pd

from .keys import clean_series, clean_text

DUPLICATE_POLICIES = ("max", "mean", "first")


class ConfigError(ValueError):
    """Raised when the configuration is incomplete or inconsistent."""


@dataclass(frozen=True)
class Site:
    """A research site and its calendar rules."""

    code: str
    name: str
    country: str
    workday_hours: float
    locations: tuple[str, ...] = ()
    extra_closures: dict[str, str] = field(default_factory=dict)
    removed_holidays: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PlanningRules:
    """Business rules applied by the planner."""

    scenarios: tuple[str, ...]
    base_scenario: str
    horizon_start: str
    horizon_end: str
    excluded_study_statuses: tuple[str, ...]
    duplicate_standard_policy: str
    similarity_threshold: float
    productivity_sensitivity: float
    utilization_at_risk: float
    utilization_surplus: float
    part_time_threshold: float
    spike_max_months: int
    seam_months: int
    seam_tolerance: float


@dataclass(frozen=True)
class Config:
    """Full configuration: rules, roles (in display order) and sites by code."""

    rules: PlanningRules
    roles: tuple[str, ...]
    sites: dict[str, Site]

    def site(self, code: str) -> Site:
        """Return the site with ``code`` or raise a clear error."""
        try:
            return self.sites[code]
        except KeyError:
            known = ", ".join(sorted(self.sites))
            raise ConfigError(f"Unknown site {code!r}; configured sites: {known}") from None

    def site_lookup(self) -> dict[str, str]:
        """Lower-case alias -> site code. Aliases are the code, the site name and its
        locations (e.g. ``"alb norte" -> "ALB"``)."""
        lookup: dict[str, str] = {}
        for code, site in self.sites.items():
            for alias in (code, site.name, *site.locations):
                lookup[clean_text(alias).lower()] = code
        return lookup

    def map_sites(self, values: pd.Series) -> pd.Series:
        """Site code for every value (code, site name or location); missing when unknown."""
        lookup = self.site_lookup()
        mapped = clean_series(values).str.lower().map(lookup)
        return mapped.astype("object").where(mapped.notna(), None)

    def resolve_scenarios(self, wanted: str | list[str] | tuple[str, ...] | None) -> list[str]:
        """Normalize a scenario selection ("all", one name or a list) into config order."""
        if wanted is None or (isinstance(wanted, str) and wanted.lower() in {"all", "todos"}):
            return list(self.rules.scenarios)
        names = [wanted] if isinstance(wanted, str) else list(wanted)
        unknown = [n for n in names if n not in self.rules.scenarios]
        if unknown:
            options = ", ".join(self.rules.scenarios)
            raise ConfigError(f"Unknown scenario(s) {unknown}; choose from: all, {options}")
        return [s for s in self.rules.scenarios if s in names]


def _read_toml(path: Path | None) -> dict[str, Any]:
    if path is None:
        text = (
            resources.files("capacity_planner")
            .joinpath("default_config.toml")
            .read_text(encoding="utf-8")
        )
        return tomllib.loads(text)
    with Path(path).open("rb") as fh:
        return tomllib.load(fh)


def _require(mapping: dict[str, Any], key: str, where: str) -> Any:
    if key not in mapping:
        raise ConfigError(f"Missing '{key}' in [{where}]")
    return mapping[key]


def load_config(path: str | Path | None = None) -> Config:
    """Load and validate the configuration.

    Args:
        path: a TOML file; ``None`` uses the defaults shipped with the package.

    Raises:
        ConfigError: if a section or key is missing or a value is out of range.
    """
    raw = _read_toml(Path(path) if path is not None else None)
    planning = _require(raw, "planning", "root")
    countries = _require(raw, "countries", "root")
    sites_raw = _require(raw, "sites", "root")
    roles = tuple(_require(_require(raw, "roles", "root"), "order", "roles"))

    rules = PlanningRules(
        scenarios=tuple(_require(planning, "scenarios", "planning")),
        base_scenario=_require(planning, "base_scenario", "planning"),
        horizon_start=_require(planning, "horizon_start", "planning"),
        horizon_end=_require(planning, "horizon_end", "planning"),
        excluded_study_statuses=tuple(planning.get("excluded_study_statuses", [])),
        duplicate_standard_policy=planning.get("duplicate_standard_policy", "max"),
        similarity_threshold=float(planning.get("similarity_threshold", 0.6)),
        productivity_sensitivity=float(planning.get("productivity_sensitivity", 0.10)),
        utilization_at_risk=float(planning.get("utilization_at_risk", 0.85)),
        utilization_surplus=float(planning.get("utilization_surplus", 0.60)),
        part_time_threshold=float(planning.get("part_time_threshold", 0.5)),
        spike_max_months=int(planning.get("spike_max_months", 3)),
        seam_months=int(planning.get("seam_months", 3)),
        seam_tolerance=float(planning.get("seam_tolerance", 0.25)),
    )
    _validate_rules(rules)

    sites: dict[str, Site] = {}
    for code, spec in sites_raw.items():
        country = _require(spec, "country", f"sites.{code}")
        if country not in countries:
            raise ConfigError(f"Site {code} uses country {country!r} without [countries.{country}]")
        hours = float(_require(countries[country], "workday_hours", f"countries.{country}"))
        if hours <= 0:
            raise ConfigError(f"workday_hours must be positive for {country}")
        sites[code] = Site(
            code=code,
            name=spec.get("name", code),
            country=country,
            workday_hours=hours,
            locations=tuple(spec.get("locations", [])),
            extra_closures=dict(spec.get("extra_closures", {})),
            removed_holidays=dict(spec.get("removed_holidays", {})),
        )
    if not sites:
        raise ConfigError("No sites configured")
    return Config(rules=rules, roles=roles, sites=sites)


def _validate_rules(rules: PlanningRules) -> None:
    if not rules.scenarios:
        raise ConfigError("At least one scenario is required")
    if rules.base_scenario not in rules.scenarios:
        raise ConfigError(f"base_scenario {rules.base_scenario!r} is not in {rules.scenarios}")
    if rules.duplicate_standard_policy not in DUPLICATE_POLICIES:
        raise ConfigError(f"duplicate_standard_policy must be one of {DUPLICATE_POLICIES}")
    if not 0 < rules.similarity_threshold <= 1:
        raise ConfigError("similarity_threshold must be in (0, 1]")
    if not 0 <= rules.productivity_sensitivity < 1:
        raise ConfigError("productivity_sensitivity must be in [0, 1)")
    if not 0 < rules.utilization_surplus < rules.utilization_at_risk <= 1:
        raise ConfigError("Expected 0 < utilization_surplus < utilization_at_risk <= 1")
    if rules.part_time_threshold < 0 or rules.spike_max_months < 0:
        raise ConfigError("part_time_threshold and spike_max_months must be >= 0")
    if rules.seam_months < 1:
        raise ConfigError("seam_months must be >= 1")
    if rules.horizon_start > rules.horizon_end:
        raise ConfigError("horizon_start must not be after horizon_end")
