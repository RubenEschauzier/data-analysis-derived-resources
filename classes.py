"""Divide query instances into slower, no benefit and faster against a baseline, by result arrival rate.

Takes the configurations as headline.py does (`--config "name=path"`), classifies every configuration
other than --baseline per instance (see analysis.classes) and writes, into --out-dir, two box-plot figures
per configuration (class-rates-*: both arrival rates per class; class-ratios-*: the rate ratio), a per-template class count, and the tables behind them.

  python classes.py --out-dir output-<run>/classes --baseline "traversal only" \\
      --config "traversal only=<E>-adaptive-only.json" --config "derived full=<E>-derived.json"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from analysis.classes import THRESHOLD, class_summary, classify_instances, plot_class_by_template, plot_class_rates
from analysis.correctness import to_markdown
from analysis.headline import load_configurations


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", action="append", required=True, metavar="NAME=PATH",
                        help="a configuration and its jbr output file")
    parser.add_argument("--baseline", required=True, help="the configuration every other is compared with")
    parser.add_argument("--threshold", type=float, default=THRESHOLD,
                        help="relative rate change that counts as slower or faster (default: %(default)s)")
    parser.add_argument("--timeout-ms", type=float, default=180000,
                        help="the engine's query timeout: runs that never complete the answer count at it "
                             "(default: %(default)s)")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    configs = {c.name: c for c in load_configurations(args.config)}
    baseline = configs[args.baseline]
    args.out_dir.mkdir(parents=True, exist_ok=True)

    classified = pd.concat([classify_instances(baseline, config, args.timeout_ms, args.threshold)
                            for name, config in configs.items() if name != args.baseline], ignore_index=True)
    summary = class_summary(classified)
    for name in classified["configuration"].unique():
        slug = name.replace(' ', '-').replace(',', '')
        plot_class_rates(classified, name, args.baseline, args.out_dir / f"class-rates-{slug}",
                         args.out_dir / f"class-ratios-{slug}", args.threshold)
    plot_class_by_template(classified, args.out_dir / "class-by-template")
    classified.to_csv(args.out_dir / "classes-per-instance.csv", index=False)
    summary.to_csv(args.out_dir / "classes.csv", index=False)

    report = [
        f"# Query classes against {args.baseline}", "",
        "Result arrival rate per execution: reference rows / time from the query's start to the row completing "
        "the answer; geometric mean over repetitions. Ratio = configuration rate / baseline rate per instance "
        f"(= the paired speedup to the whole answer). Slower below {1 - args.threshold:g}×, faster above "
        f"{1 + args.threshold:g}×, no benefit in between. A run that never completes the answer counts at the "
        f"timeout ({args.timeout_ms / 1000:g} s), so its rate is an upper bound; a bounded ratio sets the class "
        "only when the bound settles it, else the instance is `undetermined`.", "",
        to_markdown(summary.round(3)), "",
        "## Per instance", "",
        to_markdown(classified.drop(columns=["baseline_censored", "configuration_censored"]).round(3)), ""]
    (args.out_dir / "classes.md").write_text("\n".join(report) + "\n")
    print("\n".join(report[:5]))


if __name__ == "__main__":
    main()
