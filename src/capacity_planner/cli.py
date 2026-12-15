"""Command-line interface: ``capacity-planner <command>`` (or ``python -m capacity_planner``).

Commands:

* ``generate-data``   write the synthetic input CSV files
* ``calendar``        business days per site and month (``--compare`` with the manual sheet)
* ``plan``            FTE by site, role and month for one or all scenarios
* ``gap``             required FTE vs headcount: hiring needs and sensitivity
* ``actual-vs-plan``  actuals up to a cut-off + plan after it, by site and month
* ``demo``            everything above, end to end, on fresh synthetic data
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pandas as pd

from . import __version__
from .actual_vs_plan import ACTUAL, NETWORK
from .business_days import month_range
from .config import Config, ConfigError, load_config
from .inputs import InputError, Inputs, load_inputs, load_table
from .pipeline import run_actual_vs_plan, run_calendar, run_gap, run_plan
from .reports import export_actual_vs_plan, export_calendar, export_gap, export_plan
from .synthetic import write_dataset

DEFAULT_DATA = "data/sample"
DEFAULT_OUT = "output"
DEFAULT_CUTOFF = "2026-11-30"


def _tidy(frame: pd.DataFrame) -> pd.DataFrame:
    """Whole-number float columns print as integers, and their missing values as blanks."""
    out = frame.copy()
    for column in out.columns:
        values = out[column]
        if values.dtype.kind == "f" and values.dropna().mod(1).eq(0).all():
            out[column] = values.astype("Int64").astype("string").fillna("")
    return out


def _show(frame: pd.DataFrame, max_rows: int = 15) -> None:
    if frame.empty:
        print("  (none)")
        return
    text = _tidy(frame.head(max_rows)).to_string(index=False)
    print("\n".join(f"  {line}" for line in text.splitlines()))
    if len(frame) > max_rows:
        print(f"  ... {len(frame) - max_rows} more row(s) in the workbook")


def _issue_summary(issues: pd.DataFrame) -> pd.DataFrame:
    if issues.empty:
        return issues
    return (
        issues.groupby(["severity", "issue_type"], sort=False)
        .agg(issues=("issue_type", "size"), rows=("rows", "sum"))
        .reset_index()
    )


def _scenarios(values: Sequence[str] | None) -> list[str] | None:
    if not values or any(v.lower() == "all" for v in values):
        return None
    return list(values)


# --------------------------------------------------------------------------- commands


def cmd_generate(args: argparse.Namespace, config: Config) -> int:
    """Write the synthetic inputs."""
    paths = write_dataset(args.out, config, seed=args.seed)
    print(f"Synthetic inputs (seed {args.seed}) written to {args.out}:")
    for path in paths:
        rows = sum(1 for _ in path.open(encoding="utf-8")) - 1
        print(f"  {path.name:<24} {rows:>7,} rows")
    return 0


def _calendar_window(args: argparse.Namespace, config: Config) -> tuple[str, str]:
    if args.year:
        return f"{args.year}-01", f"{args.year}-12"
    return args.start or config.rules.horizon_start, args.end or config.rules.horizon_end


def cmd_calendar(args: argparse.Namespace, config: Config) -> int:
    """Business days per site and month, optionally compared with the manual sheet."""
    start, end = _calendar_window(args, config)
    manual = load_table(args.data, "manual_calendar") if args.compare else None
    run = run_calendar(config, start, end, manual)
    calendar = run.calendar
    if args.site:
        calendar = calendar[calendar["site"].isin(args.site)]
    if calendar["month"].nunique() <= 12:
        view = calendar.assign(month=calendar["month"].str[5:]).pivot(
            index="site", columns="month", values="business_days"
        )
        print(f"Business days per site and month ({start} .. {end}):")
    else:
        view = calendar.assign(year=calendar["month"].str[:4]).pivot_table(
            index="site", columns="year", values="business_days", aggfunc="sum"
        )
        print(f"Business days per site and year ({start} .. {end}; use --year for months):")
    _show(view.reset_index().rename_axis(columns=None), max_rows=20)
    if run.differences is not None:
        diff = run.differences
        if args.site:
            diff = diff[diff["site"].isin(args.site)]
        print(f"\nManual sheet vs computed calendar: {len(diff)} site-month(s) differ")
        counts = diff.groupby(["site", "status"]).size().rename("site_months").reset_index()
        _show(counts, max_rows=20)
        print("\nFirst differences (difference = manual - computed):")
        _show(diff[["site", "month", "business_days", "manual_business_days", "difference"]], 10)
    if args.out:
        path = export_calendar(run, args.out, args.run_date)
        print(f"\nWritten: {path}")
    return 0


def cmd_plan(args: argparse.Namespace, config: Config, inputs: Inputs | None = None) -> int:
    """FTE by site, role and month."""
    inputs = inputs or load_inputs(args.data)
    run = run_plan(inputs, config, _scenarios(args.scenario))
    totals = run.fte_by_scenario()
    peaks = (
        totals.sort_values(["scenario", "fte", "month"], ascending=[True, False, True])
        .groupby("scenario", sort=False)
        .head(1)
        .rename(columns={"month": "peak_month", "fte": "peak_fte"})
    )
    year = str(int(config.rules.horizon_start[:4]) + 1)
    first_year = totals[totals["month"].str.startswith(year)]
    avg = first_year.groupby("scenario")["fte"].mean().rename(f"avg_fte_{year}")
    table = peaks.merge(avg, on="scenario", how="left")[
        ["scenario", f"avg_fte_{year}", "peak_fte", "peak_month"]
    ]
    order = {s: i for i, s in enumerate(config.rules.scenarios)}
    table = table.sort_values("scenario", key=lambda s: s.map(order)).round(1)
    stats = run.stats
    print(
        f"Plan rows used: {stats['plan_rows_used']:,} of {stats['plan_rows_in']:,}  |  "
        f"detail rows: {stats['detail_rows']:,}  |  computed in {run.seconds:.1f} s"
    )
    print(
        f"Planned activities with a time standard: {stats['staffed_share']:.1%} "
        f"({stats['unstaffed_quantity']:,.0f} activities cannot be staffed yet)"
    )
    print("\nNetwork FTE by scenario:")
    _show(table)
    print("\nPending issues (fix them at the source; details in the workbook):")
    _show(_issue_summary(run.issues.to_frame()), max_rows=20)
    if args.out:
        paths, facts = export_plan(
            run,
            args.out,
            args.run_date,
            list(config.rules.scenarios),
            args.engine,
            with_detail=not args.no_detail,
        )
        if facts:
            print(
                f"\nDetail written with {facts['detail_engine']} in {facts['detail_seconds']:.1f} s"
            )
        for path in paths:
            print(f"Written: {path}")
    return 0


def cmd_gap(args: argparse.Namespace, config: Config, inputs: Inputs | None = None) -> int:
    """Required FTE vs current headcount."""
    inputs = inputs or load_inputs(args.data)
    run = run_gap(inputs, config, args.scenario)
    status = run.gap.groupby("status").size().rename("site_role_months").reset_index()
    print(f"Staffing gap - {run.scenario} scenario (site x role x month)")
    _show(status)
    order = {"Hire": 0, "Overtime or temporary staff": 1, "Part-time or shared cover": 2}
    needs = run.hiring[run.hiring["action"].isin(list(order))]
    needs = needs.sort_values(
        ["action", "peak_gap_fte"], key=lambda s: s.map(order) if s.name == "action" else -s
    )
    hires = int(needs.loc[needs["action"] == "Hire", "hiring_need_at_peak"].sum())
    print(f"\nSite-roles that need cover ({hires} hire(s) recommended):")
    _show(
        needs[
            [
                "site",
                "role",
                "headcount_fte",
                "peak_required_fte",
                "peak_month",
                "first_deficit_month",
                "months_in_deficit",
                "hiring_need_at_peak",
                "action",
            ]
        ],
        max_rows=15,
    )
    sens = run.sensitivity
    print(
        f"\nSensitivity, +/-{config.rules.productivity_sensitivity:.0%} productivity - "
        "FTE short at each site-role's peak: "
        f"{sens['fte_short_better'].sum():.1f} (better) / {sens['fte_short_base'].sum():.1f} "
        f"(base) / {sens['fte_short_worse'].sum():.1f} (worse)"
    )
    if args.out:
        print(f"\nWritten: {export_gap(run, args.out, args.run_date)}")
    return 0


def cmd_actual_vs_plan(
    args: argparse.Namespace, config: Config, inputs: Inputs | None = None
) -> int:
    """Actuals up to the cut-off, then the plan."""
    inputs = inputs or load_inputs(args.data)
    run = run_actual_vs_plan(inputs, config, args.cutoff, _scenarios(args.scenario))
    cut = run.unified.cutoff
    around = set(month_range(str(pd.Period(cut, freq="M") - 2), str(pd.Period(cut, freq="M") + 3)))
    network = run.summary[(run.summary["site"] == NETWORK) & run.summary["month"].isin(around)]
    print(f"Actual vs plan, network total (cut-off {cut}; '{ACTUAL}' only up to the cut-off):")
    _show(network.drop(columns="site").round(0))
    print("\nSeam check (last months of actuals vs first planned months):")
    _show(run.seam[run.seam["site"] != NETWORK], max_rows=20)
    if args.out:
        available = list(config.rules.scenarios)
        print(f"\nWritten: {export_actual_vs_plan(run, args.out, args.run_date, available)}")
    return 0


def cmd_demo(args: argparse.Namespace, config: Config) -> int:
    """Generate synthetic data and run every command on it."""
    out = Path(args.out)
    data = out / "data"
    started = time.perf_counter()
    write_dataset(data, config, seed=args.seed)
    print(f"[1/5] Synthetic inputs written to {data}")
    steps = [
        (
            "[2/5] Calendar check",
            cmd_calendar,
            argparse.Namespace(
                year=None,
                start=None,
                end=None,
                site=None,
                compare=True,
                data=data,
                out=out,
                run_date=args.run_date,
            ),
        ),
        (
            "[3/5] Capacity plan, all scenarios",
            cmd_plan,
            argparse.Namespace(
                data=data,
                scenario=["all"],
                out=out,
                engine=args.engine,
                no_detail=False,
                run_date=args.run_date,
            ),
        ),
        (
            "[4/5] Staffing gap",
            cmd_gap,
            argparse.Namespace(data=data, scenario=None, out=out, run_date=args.run_date),
        ),
        (
            "[5/5] Actual vs plan",
            cmd_actual_vs_plan,
            argparse.Namespace(
                data=data, scenario=["all"], cutoff=DEFAULT_CUTOFF, out=out, run_date=args.run_date
            ),
        ),
    ]
    inputs = load_inputs(data)
    for title, command, namespace in steps:
        print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")
        if command is cmd_calendar:
            command(namespace, config)
        else:
            command(namespace, config, inputs)
    print(f"\nDemo finished in {time.perf_counter() - started:.1f} s. Outputs in {out}")
    return 0


# --------------------------------------------------------------------------- parser


def _common() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", type=Path, help="TOML configuration (default: built-in)")
    common.add_argument(
        "--run-date",
        type=date.fromisoformat,
        default=date.today(),
        help="date used as the file-name prefix (YYYY-MM-DD, default: today)",
    )
    common.add_argument("-v", "--verbose", action="store_true", help="show INFO logging")
    return common


def build_parser() -> argparse.ArgumentParser:
    """The argument parser (exposed for tests and documentation)."""
    common = _common()
    parser = argparse.ArgumentParser(
        prog="capacity-planner",
        description="From activity forecast to staffing plan: FTE by site, role and month.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    gen = sub.add_parser("generate-data", parents=[common], help="write synthetic inputs")
    gen.add_argument("--out", default=DEFAULT_DATA, help=f"folder (default: {DEFAULT_DATA})")
    gen.add_argument("--seed", type=int, default=42)
    gen.set_defaults(func=cmd_generate)

    cal = sub.add_parser("calendar", parents=[common], help="business days per site and month")
    window = cal.add_mutually_exclusive_group()
    window.add_argument("--year", type=int, help="one calendar year")
    window.add_argument("--start", help="first month YYYY-MM (default: planning horizon)")
    cal.add_argument("--end", help="last month YYYY-MM (default: planning horizon)")
    cal.add_argument("--site", nargs="+", help="only these site codes")
    cal.add_argument("--compare", action="store_true", help="compare with manual_calendar.csv")
    cal.add_argument("--data", default=DEFAULT_DATA, help="input folder (for --compare)")
    cal.add_argument("--out", help="write the calendar workbook to this folder")
    cal.set_defaults(func=cmd_calendar)

    scenario_help = "'all' (default) or one or more of the configured scenarios"
    plan = sub.add_parser("plan", parents=[common], help="FTE by site, role and month")
    plan.add_argument("--data", default=DEFAULT_DATA, help="input folder")
    plan.add_argument("--scenario", nargs="+", default=["all"], help=scenario_help)
    plan.add_argument("--out", default=DEFAULT_OUT, help="output folder")
    plan.add_argument(
        "--engine",
        choices=["auto", "duckdb", "xlsxwriter"],
        default="auto",
        help="writer for the detail workbook",
    )
    plan.add_argument("--no-detail", action="store_true", help="skip the detail workbook")
    plan.set_defaults(func=cmd_plan)

    gap = sub.add_parser("gap", parents=[common], help="required FTE vs headcount")
    gap.add_argument("--data", default=DEFAULT_DATA, help="input folder")
    gap.add_argument("--scenario", help="scenario to staff for (default: the base scenario)")
    gap.add_argument("--out", default=DEFAULT_OUT, help="output folder")
    gap.set_defaults(func=cmd_gap)

    avp = sub.add_parser(
        "actual-vs-plan", parents=[common], help="actuals up to a cut-off, then the plan"
    )
    avp.add_argument("--data", default=DEFAULT_DATA, help="input folder")
    avp.add_argument(
        "--cutoff",
        default=DEFAULT_CUTOFF,
        help=f"last day or month of actuals (default: {DEFAULT_CUTOFF})",
    )
    avp.add_argument("--scenario", nargs="+", default=["all"], help=scenario_help)
    avp.add_argument("--out", default=DEFAULT_OUT, help="output folder")
    avp.set_defaults(func=cmd_actual_vs_plan)

    demo = sub.add_parser("demo", parents=[common], help="run everything on synthetic data")
    demo.add_argument("--out", default=DEFAULT_OUT, help="output folder")
    demo.add_argument("--seed", type=int, default=42)
    demo.add_argument("--engine", choices=["auto", "duckdb", "xlsxwriter"], default="auto")
    demo.set_defaults(func=cmd_demo)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of the ``capacity-planner`` console script."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
        force=True,
    )
    try:
        config = load_config(args.config)
        return int(args.func(args, config))
    except (ConfigError, InputError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
