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
      --config "composite-sources=<run>/combination_2/query-executions.csv"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from analysis.correctness import to_markdown
from analysis.load import instance_load, load_ratios, load_summary, plot_load, plot_load_panels, plot_load_vs_work
from analysis.headline import (HERO, Configuration, NoUntimedInstances, arrival_curves, baseline_times, cost_ratios, cost_summary,
                               has_requests, plot_requests, request_ratios, request_summary,
                               cost_milestones, has_cpu, load_configurations, plot_cost, plot_cost_milestones,
                               milestone_times, paired_speedups, plot_arrival, plot_headline, plot_milestones,
                               plot_speedups, repetition_curves, summarize, LEVELS, baseline_scale,
                               level_curve_on_grid, workload_arrival)

DEFAULT_BASELINE = "traversal only, default join"
DEFAULT_SCATTER = ["pattern-only", "composite-sources"]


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
    parser.add_argument("--split-by", default=None, metavar="NAME",
                        help="also draw the figures for hard and easy query templates apart, into <out-dir>/hard "
                             "and <out-dir>/easy: a template is hard if this configuration's median time over its "
                             "executions is at least --split-ms")
    parser.add_argument("--split-ms", type=float, default=10000,
                        help="the median time from which a template is hard (default: %(default)s)")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--title", default=None)
    args = parser.parse_args()

    configs = load_configurations(args.config)
    render(args, configs, parser)
    if args.split_by:
        # Hard and easy queries apart, so the many short instances do not weigh as much as the long ones.
        # Templates, not instances, are split, by one configuration's median time per template: an instance
        # classed by its own time would carry its noise into the speedups (regression to the mean).
        by_name = {c.name: c for c in configs}
        if args.split_by not in by_name:
            parser.error(f"--split-by {args.split_by!r} is not one of the --config names")
        medians = by_name[args.split_by].executions.groupby("name")["time_ms"].median()
        groups = {"hard": sorted(medians.index[medians >= args.split_ms]),
                  "easy": sorted(medians.index[medians < args.split_ms])}
        title = args.title or f"FedShop: result arrival against {args.baseline or configs[0].name}"
        for group, templates in groups.items():
            if not templates:
                continue
            print(f"{group}: {' '.join(templates)}")
            sub = argparse.Namespace(**{**vars(args), "out_dir": args.out_dir / group,
                                        "title": f"{title}, {group} queries ({', '.join(templates)}; "
                                                 f"{args.split_by} median {'≥' if group == 'hard' else '<'} "
                                                 f"{args.split_ms / 1000:g} s)"})
            render(sub, [Configuration(c.name, c.executions[c.executions["name"].isin(templates)])
                         for c in configs], parser)


def render(args: argparse.Namespace, configs: list[Configuration], parser: argparse.ArgumentParser) -> None:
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
    per_repetition = {c.name: repetition_curves(c, baseline_ms) for c in configs}
    plot_arrival(configs, curves, args.out_dir / "arrival-repetitions", baseline_name,
                 bands="repetitions", per_repetition=per_repetition)
    hero = args.hero or (HERO if HERO in by_name else "derived full")
    # The gains to quote: per instance against itself, geometric means over instances
    paired = [paired_speedups(baseline, c, args.timeout_ms) for c in configs if c.name != baseline_name]
    paired_summary = pd.concat([p[0] for p in paired], ignore_index=True)
    paired_per_instance = pd.concat([p[1] for p in paired], ignore_index=True)
    hero_rows = paired_summary[paired_summary["configuration"] == hero].set_index("milestone")["speedup"]
    gains = {level: hero_rows[label] for level, label in ((0.1, "first 10%"), (0.5, "half the answer"),
                                                          (1.0, "whole answer")) if label in hero_rows}
    plot_headline(configs, curves, args.out_dir / "headline", baseline_name, per_repetition, hero=hero, gains=gains)
    plot_headline(configs, curves, args.out_dir / "headline-updated", baseline_name, per_repetition, hero=hero,
                  line="repetitions", gains=gains)
    plot_headline(configs, curves, args.out_dir / "headline-crossings", baseline_name, per_repetition, hero=hero)
    # The workload's arrival curve aggregated along time: its horizontal gaps are the paired speedups
    scale = baseline_scale(baseline)
    workload = {c.name: workload_arrival(c, scale, args.timeout_ms) for c in configs}
    if hero != baseline_name:
        at = {level: int(np.argmin(np.abs(LEVELS - level))) for level in (0.1, 0.5, 1.0)}
        workload_gains = {level: workload[baseline_name][0][i] / workload[hero][0][i] for level, i in at.items()}
        plot_headline(configs, {n: level_curve_on_grid(w[0]) for n, w in workload.items()},
                      args.out_dir / "headline-workload", baseline_name,
                      {n: np.vstack([level_curve_on_grid(r) for r in w[1]]) for n, w in workload.items()},
                      hero=hero, line="workload", gains=workload_gains,
                      xlabel=f"Time, relative to {baseline_name}'s total time (geometric mean)",
                      lower_bounds=frozenset(level for level, label in ((0.1, "first 10%"), (0.5, "half the answer"),
                                                                         (1.0, "whole answer"))
                                             if (paired_summary.loc[(paired_summary["configuration"] == hero)
                                                                    & (paired_summary["milestone"] == label),
                                                                    "censored_baseline"] > 0).any()))
        pd.DataFrame({"level": LEVELS, **{f"{n}": w[0] for n, w in workload.items()}}).to_csv(
            args.out_dir / "workload-arrival.csv", index=False)
    if hero != baseline_name:
        plot_speedups(paired_per_instance, paired_summary, args.out_dir / "speedups", baseline_name, hero)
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
    paired_summary.to_csv(args.out_dir / "paired.csv", index=False)
    paired_per_instance.to_csv(args.out_dir / "paired-per-instance.csv", index=False)

    cost_report = []
    cpu_in_input = all(has_cpu(c) for c in configs)
    cpu_figures = cpu_in_input
    if cpu_figures:
        try:
            per_instance, per_rep = cost_ratios(configs, baseline_name, args.timeout_ms)
        except NoUntimedInstances:
            print("every instance has a configuration that times out: the CPU figures are left out")
            cpu_figures = False
    if cpu_figures:
        cost = cost_summary(per_instance, per_rep)
        # The same over every instance, timed-out ones included (bounds): the untimed instances are the easy ones
        per_instance_all, per_rep_all = cost_ratios(configs, baseline_name, args.timeout_ms, untimed_only=False)
        cost_all = cost_summary(per_instance_all, per_rep_all)
        plot_cost(configs, cost, per_instance, args.out_dir / "cost", baseline_name, hero, cost_all, per_instance_all)
        per_instance_all.to_csv(args.out_dir / "cost-per-instance-all.csv", index=False)
        cost_all.to_csv(args.out_dir / "cost-all.csv", index=False)
        per_instance.to_csv(args.out_dir / "cost-per-instance.csv", index=False)
        cost.to_csv(args.out_dir / "cost.csv", index=False)
        if hero != baseline_name:
            per_milestone = cost_milestones(baseline, by_name[hero], args.timeout_ms)
            plot_cost_milestones(per_milestone, args.out_dir / "cost-milestones", baseline_name, hero)
            per_milestone.to_csv(args.out_dir / "cost-milestones.csv", index=False)
        loads = {c.name: instance_load(c, args.timeout_ms) for c in sorted(configs, key=lambda c: c.name != baseline_name)}
        load_per_instance = pd.concat([load_ratios(loads[baseline_name], frame, name)
                                       for name, frame in loads.items() if name != baseline_name], ignore_index=True)
        load = load_summary(loads, load_per_instance)
        plot_load(loads, args.out_dir / "load", baseline_name, hero)
        plot_load_panels(loads, args.out_dir / "load", baseline_name, hero)
        plot_load_vs_work(load_per_instance, args.out_dir / "load-vs-work", baseline_name, hero)
        load_per_instance.to_csv(args.out_dir / "load-per-instance.csv", index=False)
        load.to_csv(args.out_dir / "load.csv", index=False)
        cost_report = [f"## CPU time against speedup, vs {baseline_name}", "",
                       f"Instances where no configuration timed out ({cost['instances'].iloc[0]}). Ratios are "
                       f"configuration / {baseline_name} per instance (CPU: engine + servers; speedup: "
                       f"{baseline_name}'s time / the configuration's), geometric means, with the lowest and "
                       "highest over repetitions. Totals are CPU seconds summed over those instances.", "",
                       to_markdown(cost.round(3)), "",
                       f"### The same over every instance ({cost_all['instances'].iloc[0]})", "",
                       "Instances where some configuration times out are included. There the baseline's time is the "
                       "timeout, so the speedup is a lower bound, and the CPU of a run that hit it is what it used "
                       "until then. The totals are the CPU seconds spent, the baseline's capped by the timeout.", "",
                       to_markdown(cost_all.round(3)), "",
                       f"## Server load against server work, vs {baseline_name}", "",
                       "Per instance, geometric means over repetitions: average load = server CPU s / execution time "
                       "(cores); peak load = the sum of each server component's highest 50 ms CPU sample (cores, an "
                       "upper bound of the combined peak); total work = server CPU s. Geometric means over all "
                       f"instances; `_ratio` is per instance against {baseline_name}, `_higher` counts instances above "
                       "it. Timed-out runs are measured up to the timeout.", "",
                       to_markdown(load.round(3)), ""]
    elif not cpu_in_input:
        print("no per-run server CPU in the input: the CPU figure is left out")

    request_report = []
    if hero != baseline_name and all(has_requests(c) for c in configs):
        req = request_ratios(configs, baseline_name, args.timeout_ms)
        req_summary = request_summary(req)
        plot_requests(req, args.out_dir / "requests", baseline_name, hero)
        req.to_csv(args.out_dir / "requests-per-instance.csv", index=False)
        req_summary.to_csv(args.out_dir / "requests.csv", index=False)
        request_report = [f"## HTTP requests, vs {baseline_name}", "",
                          "Per instance, the geometric mean over repetitions of the requests an execution sent until "
                          f"it ended; `requests_ratio` = configuration / {baseline_name}, geometric mean over "
                          "instances. A baseline run that hit the timeout stopped with requests still to send, so its "
                          "ratio is an upper bound on the saving. `speedup_whole_answer` is the paired speedup to the "
                          "whole answer; the two correlations are over instances (Spearman on ranks, Pearson on the "
                          "logs), negated so that a positive value means fewer requests go with a bigger speedup.", "",
                          to_markdown(req_summary.round(3)), ""]
    elif hero != baseline_name:
        print("no HTTP request counts in the input: the request figure is left out")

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
    paired_report = [
        f"## Paired speedups against {baseline_name}", "",
        f"The gains to quote. Per instance, the geometric mean over repetitions of the time to each milestone; "
        f"speedup = {baseline_name}'s time / the configuration's; then the geometric mean over the instances "
        "where both reached the milestone in every repetition, with a 95% bootstrap interval over instances. "
        f"`at_least` also counts the instances only {baseline_name} did not reach (at the timeout, so a lower "
        "bound); `excluded_config` are instances only the configuration did not reach, in neither number. "
        "`headline.pdf` and `headline-updated.pdf` are labelled with these; `headline-crossings.pdf` keeps the "
        "ratio of where the median curves cross each level, which is not a speedup (see the README).", "",
        to_markdown(paired_summary.round(3)), ""]
    report = [f"# {title}", "", *captions, *paired_report,
              "## Median normalized arrival curve", "",
              f"Times are fractions of {baseline_name}'s time for the same instance; `area` is the mean share "
              "delivered over log-time from 0.01x up to that time.", "", to_markdown(summary.round(3)), "",
              f"## Milestones against {baseline_name}", "",
              f"Ratio = configuration / {baseline_name} per instance (below 1 is faster).", "",
              to_markdown(ratios.round(3)), "", *cost_report, *request_report,
              f"Left out (empty reference answer): {', '.join(empty) if empty else 'none'}."]
    (args.out_dir / "summary.md").write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
