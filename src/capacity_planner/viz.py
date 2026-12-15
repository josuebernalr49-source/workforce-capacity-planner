"""Shared chart style for static (matplotlib) and interactive (Plotly) figures.

The categorical palette is a validated set used in a FIXED order, never cycled:
a color follows its entity (site, study, scenario), never its rank. Chrome
(grid, axes, text) stays recessive so the data is the loudest thing on the page.
Text never wears a series color: values, labels and legends use the text inks.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

# Categorical slots (light surface), fixed order. Adjacent pairs are validated for
# color-vision deficiency; slots 2-5 sit below 3:1 contrast on white, so charts that
# use them ship direct labels or a table view next to the figure.
CATEGORICAL: tuple[str, ...] = (
    "#257de0",  # 1 blue
    "#f47230",  # 2 orange
    "#00b894",  # 3 aqua
    "#f2a600",  # 4 yellow
    "#ee7fac",  # 5 magenta
    "#008a17",  # 6 green
    "#6a4ce2",  # 7 violet
    "#ec4647",  # 8 red
)

# Fixed entity colors for the actual series and the plan scenarios. A scenario keeps its
# color in every chart, whatever the order or the number of series drawn; other names take
# the free categorical slots (see ``figures.series_colors``).
SCENARIO_COLORS: dict[str, str] = {
    "Actual": "#257de0",  # blue
    "Pessimistic": "#f47230",  # orange
    "Conservative": "#00b894",  # green (aqua)
    "Optimistic": "#f2a600",  # yellow
}

# Single-hue sequential ramp (blue), light -> dark. Ordinal marks start at step 250.
SEQUENTIAL_BLUE: dict[int, str] = {
    100: "#cce3fd",
    150: "#b6d5f8",
    200: "#9dc8f7",
    250: "#84b9f3",
    300: "#6aabf1",
    350: "#519ced",
    400: "#338ced",
    450: "#257de0",
    500: "#2370cd",
    550: "#1b64be",
    600: "#1757ac",
    650: "#0f4a96",
    700: "#0e3d7e",
}

# Reserved for state only, always next to an icon or a word - never "series 9".
STATUS: dict[str, str] = {
    "good": "#0aac23",
    "warning": "#fbb315",
    "serious": "#f18a59",
    "critical": "#dc3c3d",
}

SURFACE = "#ffffff"
PAGE = "#f9f9f9"
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRIDLINE = "#e7e7e7"
BASELINE = "#c2c2c2"

LINE_WIDTH = 2.0
REFERENCE_LINE_WIDTH = 1.5
AREA_ALPHA = 0.10
FONT_STACK = ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"]


def color_map(entities: Iterable[str]) -> dict[str, str]:
    """Give each entity a categorical slot in first-seen order.

    Pass the full, stable list of entities (e.g. every site), not only the ones
    left after a filter, so a filter never repaints the survivors.

    Raises:
        ValueError: if there are more entities than slots. Fold the tail into
            "Other" or use small multiples instead of inventing a ninth hue.
    """
    ordered = list(dict.fromkeys(entities))
    if len(ordered) > len(CATEGORICAL):
        raise ValueError(
            f"{len(ordered)} series exceed the {len(CATEGORICAL)} categorical slots; "
            "fold the tail into 'Other' or use small multiples."
        )
    return {name: CATEGORICAL[i] for i, name in enumerate(ordered)}


def apply_matplotlib_style() -> None:
    """Apply the shared style to matplotlib (thin marks, hairline grid, quiet axes)."""
    import matplotlib as mpl
    from cycler import cycler

    mpl.rcParams.update(
        {
            "figure.facecolor": SURFACE,
            "axes.facecolor": SURFACE,
            "savefig.facecolor": SURFACE,
            "font.family": "sans-serif",
            "font.sans-serif": FONT_STACK,
            "font.size": 10,
            "text.color": TEXT_PRIMARY,
            "axes.titlecolor": TEXT_PRIMARY,
            "axes.titlesize": 13,
            "axes.titleweight": "semibold",
            "axes.titlelocation": "left",
            "axes.labelcolor": TEXT_SECONDARY,
            "axes.edgecolor": BASELINE,
            "axes.linewidth": 1.0,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.spines.left": False,
            "axes.grid": True,
            "axes.grid.axis": "y",
            "axes.axisbelow": True,
            "axes.prop_cycle": cycler(color=list(CATEGORICAL)),
            "grid.color": GRIDLINE,
            "grid.linewidth": 1.0,
            "grid.linestyle": "-",
            "xtick.color": TEXT_SECONDARY,
            "ytick.color": TEXT_SECONDARY,
            "xtick.major.size": 0,
            "ytick.major.size": 0,
            "lines.linewidth": LINE_WIDTH,
            "lines.solid_capstyle": "round",
            "lines.solid_joinstyle": "round",
            "legend.frameon": False,
            "legend.labelcolor": TEXT_SECONDARY,
            "figure.dpi": 110,
            "savefig.dpi": 160,
            "savefig.bbox": "tight",
        }
    )


def label_line_end(ax: Any, x: Any, y: float, text: str) -> None:
    """Write a direct label just right of a line's last point, in the text ink."""
    ax.annotate(
        text,
        xy=(x, y),
        xytext=(6, 0),
        textcoords="offset points",
        va="center",
        ha="left",
        color=TEXT_PRIMARY,
        fontsize=9,
    )


def plotly_layout(**overrides: Any) -> dict[str, Any]:
    """Base layout for Plotly figures: same palette, quiet chrome, unified hover."""
    layout: dict[str, Any] = {
        "paper_bgcolor": SURFACE,
        "plot_bgcolor": SURFACE,
        "font": {
            "family": 'system-ui, -apple-system, "Segoe UI", sans-serif',
            "color": TEXT_PRIMARY,
            "size": 13,
        },
        "colorway": list(CATEGORICAL),
        "hovermode": "x unified",
        "margin": {"l": 60, "r": 30, "t": 70, "b": 50},
        "legend": {
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "left",
            "x": 0,
            "font": {"color": TEXT_SECONDARY},
        },
        "xaxis": {
            "showgrid": False,
            "linecolor": BASELINE,
            "ticks": "",
            "tickfont": {"color": TEXT_SECONDARY},
        },
        "yaxis": {
            "gridcolor": GRIDLINE,
            "gridwidth": 1,
            "zeroline": False,
            "linecolor": BASELINE,
            "tickformat": ",",
            "tickfont": {"color": TEXT_SECONDARY},
        },
    }
    layout.update(overrides)
    return layout
