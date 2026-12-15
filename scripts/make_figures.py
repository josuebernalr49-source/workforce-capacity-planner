"""Build the README charts (docs/img/*.png) and print their table views as Markdown.

Usage (from the repository root):

    python scripts/make_figures.py            # uses data/sample
    python scripts/make_figures.py --data DIR

If the input folder does not exist, fresh synthetic data (seed 42) is generated in a
temporary folder first.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402

from capacity_planner import figures, viz  # noqa: E402
from capacity_planner.config import Config, load_config  # noqa: E402
from capacity_planner.inputs import load_inputs  # noqa: E402
from capacity_planner.pipeline import (  # noqa: E402
    ActualVsPlanRun,
    GapRun,
    PlanRun,
    run_actual_vs_plan,
    run_gap,
    run_plan,
)
from capacity_planner.synthetic import write_dataset  # noqa: E402

CUTOFF = "2026-11"
OUT = ROOT / "docs" / "img"


def markdown(frame: pd.DataFrame) -> str:
    """A GitHub Markdown table (no extra dependency): first column left, numbers right."""
    head = "| " + " | ".join(str(c) for c in frame.columns) + " |"
    rule = "|" + "|".join("---" if i == 0 else "---:" for i in range(len(frame.columns))) + "|"
    body = ["| " + " | ".join(str(v) for v in row) + " |" for row in frame.itertuples(index=False)]
    return "\n".join([head, rule, *body])


def table_fte_by_role(plan: PlanRun, gap: GapRun, config: Config) -> pd.DataFrame:
    base = config.rules.base_scenario
    by_role = plan.fte_by_site_role()
    net = (
        by_role[by_role["scenario"] == base].groupby(["role", "month"], as_index=False)["fte"].sum()
    )
    headcount = gap.headcount.groupby("role")["headcount_fte"].sum()
    rows = []
    for role in config.roles:
        data = net[net["role"] == role].set_index("month")["fte"]
        rows.append(
            {
                "Role": role,
                "Headcount": f"{headcount.get(role, 0.0):.1f}",
                "Dec 2026": f"{data.get('2026-12', 0.0):.2f}",
                "Dec 2027": f"{data.get('2027-12', 0.0):.2f}",
                "Peak FTE": f"{data.max():.2f}",
                "Peak month": data.idxmax(),
            }
        )
    return pd.DataFrame(rows)


def table_heatmap(gap: GapRun, config: Config) -> pd.DataFrame:
    short = gap.gap.assign(short=gap.gap["gap_fte"].clip(lower=0), year=gap.gap["month"].str[:4])
    monthly = short.groupby(["site", "year", "month"])["short"].sum()
    peak = monthly.groupby(["site", "year"]).max().unstack("year").reindex(list(config.sites))
    peak = peak.drop(columns=[c for c in peak.columns if c < "2027"]).fillna(0.0)
    table = peak.map(lambda v: f"{v:.2f}").reset_index().rename(columns={"site": "Site"})
    table.columns.name = None
    return table


def table_scenarios(plan: PlanRun, gap: GapRun, config: Config) -> pd.DataFrame:
    totals = plan.fte_by_scenario().assign(year=lambda d: d["month"].str[:4])
    avg = totals.pivot_table(index="year", columns="scenario", values="fte", aggfunc="mean")
    avg = avg.reindex(columns=list(config.rules.scenarios))
    avg = avg[avg.index >= "2027"]
    table = avg.map(lambda v: f"{v:.1f}").reset_index().rename(columns={"year": "Year (avg FTE)"})
    peaks = totals.loc[totals.groupby("scenario")["fte"].idxmax()].set_index("scenario")
    peak_row = {"Year (avg FTE)": "Peak month"}
    peak_row.update(
        {s: f"{peaks.loc[s, 'fte']:.1f} ({peaks.loc[s, 'month']})" for s in config.rules.scenarios}
    )
    table = pd.concat([table, pd.DataFrame([peak_row])], ignore_index=True)
    table.columns.name = None
    return table


def table_actual_vs_plan(avp: ActualVsPlanRun, config: Config) -> pd.DataFrame:
    data = avp.unified.data.assign(year=avp.unified.data["month"].str[:4])
    yearly = data.pivot_table(index="year", columns="series", values="quantity", aggfunc="sum")
    yearly = yearly.reindex(columns=["Actual", *config.rules.scenarios])
    yearly.columns = ["Actual", *[f"Plan {s}" for s in config.rules.scenarios]]
    table = yearly.map(lambda v: "" if pd.isna(v) else f"{v:,.0f}").reset_index()
    table = table.rename(columns={"year": "Year"})
    table.columns.name = None
    return table


def main() -> int:
    """Build the four figures and print the Markdown table views."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "sample")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    config = load_config()
    viz.apply_matplotlib_style()
    with tempfile.TemporaryDirectory() as tmp:
        data = args.data
        if not data.exists():
            data = Path(tmp)
            write_dataset(data, config)
        inputs = load_inputs(data)
    plan = run_plan(inputs, config)
    gap = run_gap(inputs, config)
    avp = run_actual_vs_plan(inputs, config, CUTOFF)
    base = config.rules.base_scenario
    scenarios = list(config.rules.scenarios)

    by_role = plan.fte_by_site_role()
    network_role = (
        by_role[by_role["scenario"] == base].groupby(["role", "month"], as_index=False)["fte"].sum()
    )
    headcount = gap.headcount.groupby("role")["headcount_fte"].sum().to_dict()
    charts = {
        "01_fte_by_role.png": figures.fte_by_role_figure(
            network_role, headcount, list(config.roles), base
        ),
        "02_gap_heatmap.png": figures.gap_heatmap_figure(gap.gap, list(config.sites), base),
        "03_fte_by_scenario.png": figures.scenario_totals_figure(
            plan.fte_by_scenario(), scenarios, base, float(gap.headcount["headcount_fte"].sum())
        ),
        "04_actual_vs_plan.png": figures.actual_vs_plan_figure(
            avp.unified.data, avp.unified.cutoff, scenarios, base
        ),
    }
    for name, fig in charts.items():
        figures.save(fig, args.out / name)
        print(f"saved docs/img/{name}")

    tables = {
        "01 FTE by role": table_fte_by_role(plan, gap, config),
        "02 Peak monthly FTE short": table_heatmap(gap, config),
        "03 FTE by scenario": table_scenarios(plan, gap, config),
        "04 Activities per year": table_actual_vs_plan(avp, config),
    }
    for title, table in tables.items():
        print(f"\n### {title}\n")
        print(markdown(table))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
