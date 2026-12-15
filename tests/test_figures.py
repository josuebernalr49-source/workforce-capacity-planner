from __future__ import annotations

from pathlib import Path

import matplotlib
import pandas as pd
import pytest
from matplotlib.figure import Figure

from capacity_planner import figures, viz

matplotlib.use("Agg")


@pytest.fixture(scope="module", autouse=True)
def _style() -> None:
    viz.apply_matplotlib_style()


def _saved(fig: Figure, path: Path) -> Path:
    target = figures.save(fig, path)
    assert target.exists()
    assert target.stat().st_size > 10_000
    return target


def test_fte_by_role_figure(plan_run, gap_run, config, tmp_path: Path) -> None:
    by_role = plan_run.fte_by_site_role()
    network = (
        by_role[by_role["scenario"] == "Conservative"]
        .groupby(["role", "month"], as_index=False)["fte"]
        .sum()
    )
    headcount = gap_run.headcount.groupby("role")["headcount_fte"].sum().to_dict()
    fig = figures.fte_by_role_figure(network, headcount, list(config.roles), "Conservative")
    visible = [ax for ax in fig.axes if ax.get_visible()]
    assert len(visible) == len(config.roles)
    first = visible[0].get_lines()[0]  # roles without demand drop to zero, not to a gap
    assert len(first.get_xdata()) == network["month"].nunique()
    assert matplotlib.colors.to_hex(first.get_color()) == viz.SCENARIO_COLORS["Conservative"]
    _saved(fig, tmp_path / "roles.png")


def test_gap_heatmap_figure(gap_run, config, tmp_path: Path) -> None:
    fig = figures.gap_heatmap_figure(gap_run.gap, list(config.sites), "Conservative")
    labels = [t.get_text() for t in fig.axes[0].get_yticklabels()]
    assert labels == list(config.sites)
    _saved(fig, tmp_path / "heatmap.png")


def test_scenario_totals_figure(plan_run, config, tmp_path: Path) -> None:
    fig = figures.scenario_totals_figure(
        plan_run.fte_by_scenario(), list(config.rules.scenarios), "Conservative", 32.5
    )
    ax = fig.axes[0]
    texts = [t.get_text() for t in ax.texts]
    assert sum(t.startswith("Peak ") for t in texts) == len(config.rules.scenarios)
    assert not set(texts) & set(config.rules.scenarios)  # names live in the legend only
    assert "Current headcount 32.5 FTE" in texts
    legend = [t.get_text() for t in fig.legends[0].get_texts()]
    assert legend == list(config.rules.scenarios)
    _saved(fig, tmp_path / "scenarios.png")


def test_actual_vs_plan_figure(avp_run, config, tmp_path: Path) -> None:
    fig = figures.actual_vs_plan_figure(
        avp_run.unified.data, "2026-11", list(config.rules.scenarios), "Conservative"
    )
    texts = [t.get_text() for t in fig.axes[0].texts]
    assert "Cut-off Nov 2026" in texts
    assert any(t.startswith("Actual ") for t in texts)
    assert not set(texts) & set(config.rules.scenarios)
    legend = [t.get_text() for t in fig.legends[0].get_texts()]
    assert legend == ["Actual", *config.rules.scenarios]
    _saved(fig, tmp_path / "avp.png")


def test_colors_follow_the_entity_not_the_rank(plan_run, config) -> None:
    scenarios = list(config.rules.scenarios)  # always the full configured list
    colors = figures.series_colors(scenarios)
    assert colors == {  # the same colors in every repository of the portfolio
        "Actual": "#257de0",
        "Pessimistic": "#f47230",
        "Conservative": "#00b894",
        "Optimistic": "#f2a600",
    }
    assert figures.series_colors(list(reversed(scenarios))) == colors  # order is irrelevant
    assert figures.series_colors(["Optimistic"])["Optimistic"] == colors["Optimistic"]
    # Drawing only one scenario's data must not repaint it.
    totals = plan_run.fte_by_scenario()
    fig = figures.scenario_totals_figure(
        totals[totals["scenario"] == "Optimistic"], scenarios, "Conservative"
    )
    (line,) = [ln for ln in fig.axes[0].get_lines() if ln.get_label() == "Optimistic"]
    assert matplotlib.colors.to_hex(line.get_color()) == colors["Optimistic"]
    assert viz.color_map(["a", "b", "a"]) == {"a": viz.CATEGORICAL[0], "b": viz.CATEGORICAL[1]}
    with pytest.raises(ValueError, match="categorical slots"):
        viz.color_map([str(i) for i in range(len(viz.CATEGORICAL) + 1)])


def test_custom_scenarios_take_free_slots() -> None:
    colors = figures.series_colors(["Base", "Conservative", "Stretch"])
    reserved = set(viz.SCENARIO_COLORS.values())
    assert colors["Conservative"] == viz.SCENARIO_COLORS["Conservative"]
    assert colors["Base"] not in reserved
    assert colors["Stretch"] not in reserved
    assert len(set(colors.values())) == len(colors)
    free = len(viz.CATEGORICAL) - len(reserved)
    with pytest.raises(ValueError, match="free categorical slots"):
        figures.series_colors([f"Custom {i}" for i in range(free + 1)])


def test_label_placement_avoids_lines_and_labels() -> None:
    fig = figures._new_figure(4, 3)
    ax = fig.add_axes((0.1, 0.1, 0.8, 0.8))
    x = pd.date_range("2027-01-01", periods=12, freq="MS")
    ax.plot(x, range(12))
    ax.set_ylim(0, 12)
    first = figures.place_label(ax, x[6], 6, "First")
    assert first is not None
    second = figures.place_label(ax, x[6], 6, "Second", [first])
    assert second is not None
    renderer = fig.canvas.get_renderer()
    box1 = figures._text_box(first, renderer)
    box2 = figures._text_box(second, renderer)
    assert not box1.overlaps(box2)
    huge = "x" * 400  # cannot fit anywhere
    assert figures.place_label(ax, x[6], 6, huge, strict=True) is None
    assert figures.place_label(ax, x[6], 6, huge) is not None  # falls back to the first spot


def test_viz_helpers() -> None:
    fig = figures._new_figure(3, 2)
    ax = fig.add_subplot()
    viz.label_line_end(ax, 1, 2, "Series A")
    assert ax.texts[0].get_text() == "Series A"
    assert ax.texts[0].get_color() == viz.TEXT_PRIMARY
    layout = viz.plotly_layout(title="Demo")
    assert layout["title"] == "Demo"
    assert layout["colorway"] == list(viz.CATEGORICAL)
    assert figures.month_dates(["2027-03"])[0] == pd.Timestamp("2027-03-01")
