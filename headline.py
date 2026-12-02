"""Headline figures for a FedShop run: normalized result arrival and milestone scatter.

Reads one jbr output file per configuration (`--config "name=path"`: FedShop's
query-executions.csv or SolidBench's query-results-raw*.json; names as in
analysis.headline.SLOTS, which fixes each configuration's colour), normalizes time per
instance by the --baseline configuration, and writes the two figures, their numbers as
CSV, and a short markdown summary into --out-dir.

  python headline.py --out-dir output-<run>/headline \\
      --config "traversal only, default join=<run>/combination_4/query-executions.csv" \\
      --config "traversal only=<run>/combination_3/query-executions.csv" \\
      --config "pattern-only=<run>/combination_1/query-executions.csv" \\
      --config "derived full=<run>/combination_0/query-executions.csv" \\
      --config "final configuration=<run>/combination_2/query-executions.csv"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from analysis.correctness import to_markdown
from analysis.headline import (HERO, Configuration, arrival_curves, baseline_times, cost_ratios, cost_summary,
                               fill_reference_rows, has_cpu, load_executions, plot_cost,
                               milestone_times, plot_arrival, plot_headline, plot_milestones, repetition_curves,
                               summarize)

DEFAULT_BASELINE = "traversal only, default join"
DEFAULT_SCATTER = ["pattern-only", "final configuration"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", action="append", required=True, metavar="NAME=PATH",
                        help="a configuration and its query-executions.csv")
    parser.add_argument("--baseline", default=None,
                        help=f"the configuration time is normalized by (default: {DEFAULT_BASELINE!r} "
                             "if given, else the first --config)")
    parser.add_argument("--scatter", nargs="+", default=None, metavar="NAME",
                        help="configurations in the milestone figure, at most 3 for colour separation "
                             f"(default: those of {DEFAULT_SCATTER} that are given, else all but the baseline)")
    parser.add_argument("--hero", default=None,
                        help=f"the configuration the lead figure highlights (default: {HERO!r} if given, "
                             "else 'derived full')")
    parser.add_argument("--timeout-ms", type=float, default=180000,
                        help="the engine's query timeout: instances that hit it are left out of the CPU figure "
                             "(default: %(default)s)")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--title", default=None)
    args = parser.parse_args()

    configs = []
    for spec in args.config:
        name, _, path = spec.partition("=")
        configs.append(Configuration(name, load_executions(Path(path))))
    configs = fill_reference_rows(configs)
    by_name = {c.name: c for c in configs}
    baseline_name = args.baseline or (DEFAULT_BASELINE if DEFAULT_BASELINE in by_name else configs[0].name)
    baseline = by_name[baseline_name]
    scatter = args.scatter or [n for n in DEFAULT_SCATTER if n in by_name and n != baseline_name] \
        or [c.name for c in configs if c.name != baseline_name]
    if len(scatter) > 3:
        parser.error("--scatter takes at most 3 configurations: more cannot be told apart by colour in a scatter")
    others = [by_name[n] for n in scatter if n != baseline_name]
    title = args.title or f"FedShop: result arrival against {baseline_name}"
    args.out_dir.mkdir(parents=True, exist_ok=True)

    baseline_ms = baseline_times(baseline.executions)
    curves = {c.name: arrival_curves(c, baseline_ms) for c in configs}
    plot_arrival(configs, curves, args.out_dir / "arrival", baseline_name)
    plot_arrival(configs, curves, args.out_dir / "arrival-linear", baseline_name, scale="linear")
    plot_arrival(configs, curves, args.out_dir / "arrival-linear-nobands", baseline_name, scale="linear", bands=None)
    plot_arrival(configs, curves, args.out_dir / "arrival-linear-range95", baseline_name, scale="linear", bands="range95")
    plot_arrival(configs, curves, args.out_dir / "arrival-linear-ci95", baseline_name, scale="linear", bands="ci95")
    per_repetition = {c.name: repetition_curves(c, baseline_ms) for c in configs}
    plot_arrival(configs, curves, args.out_dir / "arrival-linear-repetitions", baseline_name, scale="linear",
                 bands="repetitions", per_repetition=per_repetition)
    plot_arrival(configs, curves, args.out_dir / "arrival-repetitions", baseline_name,
                 bands="repetitions", per_repetition=per_repetition)
    hero = args.hero or (HERO if HERO in by_name else "derived full")
    plot_headline(configs, curves, args.out_dir / "headline", baseline_name, per_repetition, hero=hero)
    plot_headline(configs, curves, args.out_dir / "headline-updated", baseline_name, per_repetition, hero=hero,
                  line="repetitions")
    summary = summarize(configs, curves)

    times = {c.name: milestone_times(c) for c in configs}
    ratios = plot_milestones(baseline, others, times, args.out_dir / "milestones")

    # The numbers behind both figures
    for name, frame in curves.items():
        frame.to_csv(args.out_dir / f"arrival-curves-{name.replace(' ', '-').replace(',', '')}.csv",
                     index_label="normalized_time")
    pd.concat(times, names=["configuration"]).to_csv(args.out_dir / "milestone-times.csv")
    summary.to_csv(args.out_dir / "summary.csv", index=False)
    ratios.to_csv(args.out_dir / "milestone-ratios.csv", index=False)

    cost_report = []
    if all(has_cpu(c) for c in configs):
        per_instance, per_rep = cost_ratios(configs, baseline_name, args.timeout_ms)
        cost = cost_summary(per_instance, per_rep)
        plot_cost(configs, cost, per_instance, args.out_dir / "cost", baseline_name, hero)
        per_instance.to_csv(args.out_dir / "cost-per-instance.csv", index=False)
        cost.to_csv(args.out_dir / "cost.csv", index=False)
        cost_report = [f"## CPU time against speedup, vs {baseline_name}", "",
                       f"Instances where no configuration timed out ({cost['instances'].iloc[0]}). Ratios are "
                       f"configuration / {baseline_name} per instance (CPU: engine + Solid server; speedup: "
                       f"{baseline_name}'s time / the configuration's), geometric means, with the lowest and "
                       "highest over repetitions. Totals are CPU seconds summed over those instances.", "",
                       to_markdown(cost.round(3)), ""]
    else:
        print("no per-run server CPU in the input: the CPU figure is left out")

    empty = sorted(set(baseline.executions.loc[baseline.executions["reference_rows"] == 0, "instance"]))
    instances = max(frame.shape[1] for frame in curves.values())
    replications = int(baseline.executions.groupby("instance").size().median())
    captions = [
        "## Suggested captions", "",
        "`arrival.pdf`:", "",
        f"> Result arrival over the workload. For each of the {instances} query instances, time is relative to "
        f"the time {baseline_name} takes for that instance (1 = {baseline_name} ends); the y-axis is the share "
        "of the reference answer delivered. Lines show the median over instances (each instance: the median over "
        f"{replications} replications), bands the 25th–75th percentile.", "",
        "`milestones.pdf`:", "",
        f"> Time to (a) the first row, (b) half the answer and (c) the whole answer per query instance, against "
        f"{baseline_name} (median over {replications} replications, log scales). Points below the diagonal are "
        "faster than " + baseline_name + "; hollow points on the top edge did not reach the milestone in most "
        "replications.", ""]
    report = [f"# {title}", "", *captions,
              "## Median normalized arrival curve", "",
              f"Times are fractions of {baseline_name}'s time for the same instance; `area` is the mean share "
              "delivered over log-time from 0.01x up to that time.", "", to_markdown(summary.round(3)), "",
              f"## Milestones against {baseline_name}", "",
              f"Ratio = configuration / {baseline_name} per instance (below 1 is faster).", "",
              to_markdown(ratios.round(3)), "", *cost_report,
              f"Left out (empty reference answer): {', '.join(empty) if empty else 'none'}."]
    (args.out_dir / "summary.md").write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
