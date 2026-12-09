"""Scaling figures along a sweep (pod size, number of pods): the hero against the baseline at every point.

Reads a sweep laid out as `<prefix><value>/combination_<i>/query-executions.csv` and writes, into --out-dir,
`scaling.pdf` (paired speedups per point), `scaling-class-rates.pdf` (arrival rates per class and point), `scaling-classes.pdf` (slower /
no benefit / faster per point), `scaling-templates.pdf` (per template along the sweep) and their tables.

  python scaling.py --sweep experiments/fedshop-pod-size/data/2026-12-04 --variable "Pod size" \\
      --config "pattern-only=1" --config "derived full=2" --baseline pattern-only --hero "derived full" \\
      --out-dir experiments/fedshop-pod-size/output/2026-12-04/scaling
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from analysis.classes import CLASSES, THRESHOLD
from analysis.correctness import to_markdown
from analysis.scaling import (load_sweep, point_label, use_share_axis, plot_scaling, plot_scaling_class_rates, plot_scaling_legend, plot_scaling_panel, plot_scaling_classes, plot_template_ratios, scaling_classes,
                              scaling_speedups, scaling_times, template_ratios)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sweep", type=Path, required=True, help="folder with one subfolder per sweep point")
    parser.add_argument("--config", action="append", required=True, metavar="NAME=COMBINATION",
                        help="a configuration and its combination number; NAME=COMBINATION@POINT takes it from that one "
                             "point and uses it at every point (a configuration the variable cannot affect)")
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--hero", required=True, help="the configuration compared with the baseline")
    parser.add_argument("--variable", default="Pod size", help="the swept variable, for the x-axis")
    parser.add_argument("--reference-point", type=float, default=1.0,
                        help="the point whose class colours the template panels (default: %(default)s)")
    parser.add_argument("--share-axis", action="store_true",
                        help="the swept variable is a share between 0 and 1 (such as the fraction of endpoints): "
                             "linear x axis in percent instead of a log axis in ×")
    parser.add_argument("--lower-bound", action="store_true",
                        help="plot the lower bound that counts the instances only the baseline never completes at the "
                             "timeout (for a baseline that times out on most instances, such as default)")
    parser.add_argument("--threshold", type=float, default=THRESHOLD)
    parser.add_argument("--timeout-ms", type=float, default=180000)
    parser.add_argument("--panel", action="store_true",
                        help="also write scaling-panel.pdf, the paper's small panel (a quarter of the text width, "
                             "lower bound, no legend), and scaling-legend.pdf, the legend of a row of them")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    use_share_axis(args.share_axis)
    combinations = dict(spec.partition("=")[::2] for spec in args.config)
    points = load_sweep(args.sweep, combinations)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    times = scaling_times(points, args.timeout_ms)
    speedups = scaling_speedups(points, args.baseline, args.hero, args.timeout_ms)
    classified = scaling_classes(points, args.baseline, args.hero, args.timeout_ms, args.threshold)
    templates = template_ratios(classified, args.threshold)
    counts = (classified.groupby(["point", "class"]).size().unstack(fill_value=0)
              .reindex(columns=[c for c in CLASSES if c in set(classified["class"])], fill_value=0).reset_index())

    plot_scaling(speedups, args.out_dir / "scaling", args.baseline, args.hero, args.variable, args.lower_bound)
    if args.panel:
        plot_scaling_panel(speedups, args.out_dir / "scaling-panel", args.baseline, args.variable)
        plot_scaling_legend(args.out_dir / "scaling-legend")
    plot_scaling_class_rates(classified, args.out_dir / "scaling-class-rates", args.baseline, args.hero,
                             args.variable, args.threshold)
    plot_scaling_classes(classified, args.out_dir / "scaling-classes", args.baseline, args.hero, args.variable,
                         args.threshold)
    plot_template_ratios(templates, args.out_dir / "scaling-templates", args.baseline, args.variable,
                         args.reference_point, args.threshold)
    times.to_csv(args.out_dir / "scaling-times.csv", index=False)
    speedups.to_csv(args.out_dir / "scaling-speedups.csv", index=False)
    classified.to_csv(args.out_dir / "classes-per-instance.csv", index=False)
    counts.to_csv(args.out_dir / "scaling-classes.csv", index=False)
    templates.to_csv(args.out_dir / "scaling-templates.csv", index=False)

    shown = speedups[speedups["milestone"].isin(("first 10%", "half the answer", "whole answer"))]
    report = [
        f"# Scaling of {args.hero} against {args.baseline} along {args.variable.lower()}", "",
        "Each point regenerates the workload, so instances differ per point (templates do not): every number is "
        "computed within a point. Times and speedups: geometric means over the point's instances, 95% bootstrap "
        f"interval over instances; runs that never complete the answer count at the timeout "
        f"({args.timeout_ms / 1000:g} s). Classes as in `classes.py` (±{args.threshold:.0%}).", "",
        "## Time to the whole answer (s)", "", to_markdown(times.round(3)), "",
        "## Paired speedups", "",
        to_markdown(shown[["point", "milestone", "instances", "speedup", "ci_low", "ci_high", "faster", "slower",
                           "at_least", "at_least_low", "at_least_high", "censored_baseline"]]
                    .round(3)), "",
        "## Classes per point", "", to_markdown(counts), "",
        "## Per template (geometric mean rate ratio)", "",
        to_markdown(templates.pivot(index="template", columns="point", values="rate_ratio").round(2)
                    .rename(columns=point_label).reset_index()),
        ""]
    (args.out_dir / "summary.md").write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
