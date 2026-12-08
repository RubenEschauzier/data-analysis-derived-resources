"""Relate the structure of the query templates to how much the hero gains over each baseline.

Splits the templates in --queries by how the engine reaches their data (class enumeration, backlinks, forward; see
analysis.structure), classifies the hero's instances against every --baseline as classes.py does,
and writes, into --out-dir, `structure.pdf` (every instance's rate ratio per access pattern, one panel per
baseline), `structure-shapes.pdf` (the same per shape), `structure-templates.pdf` (per template, grouped by access
pattern) and the tables behind them.

  python structure.py --out-dir output-<run>/structure \\
      --queries ../querying-derived-resources/fedshop-discovery/experiments/bsbm/discovery/queries \\
      --config "traversal only=<E>-adaptive-only.json" --config "pattern-only=<E>-derived-pattern-only.json" \\
      --config "derived full=<E>-derived-extended-bound.json" \\
      --baseline "traversal only" --baseline pattern-only --hero "derived full"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from analysis.classes import THRESHOLD, classify_instances
from analysis.correctness import to_markdown
from analysis.headline import load_configurations
from analysis.structure import (load_templates, plot_structure_groups, plot_structure_templates, structure_by_template,
                                structure_summary, template_structure)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--queries", type=Path, required=True,
                        help="folder of <template>.sparql")
    parser.add_argument("--config", action="append", required=True, metavar="NAME=PATH",
                        help="a configuration and its jbr output file")
    parser.add_argument("--baseline", action="append", required=True, help="a configuration to compare with; repeatable")
    parser.add_argument("--hero", required=True, help="the configuration compared with every baseline")
    parser.add_argument("--threshold", type=float, default=THRESHOLD)
    parser.add_argument("--timeout-ms", type=float, default=180000)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    configs = {c.name: c for c in load_configurations(args.config)}
    structure = template_structure(load_templates(args.queries))
    args.out_dir.mkdir(parents=True, exist_ok=True)

    classified = pd.concat([classify_instances(configs[baseline], configs[args.hero], args.timeout_ms, args.threshold)
                            .assign(baseline=baseline) for baseline in args.baseline], ignore_index=True)
    missing = sorted(set(classified["template"]) - set(structure.index))
    if missing:
        sys.exit(f"no template in {args.queries} for: {', '.join(missing)}")
    per_template = structure_by_template(classified, structure)
    by_access = structure_summary(classified, structure, "access")
    by_shape = structure_summary(classified, structure, "shape")

    plot_structure_groups(classified, structure, args.out_dir / "structure", args.hero, "access", args.threshold)
    plot_structure_groups(classified, structure, args.out_dir / "structure-shapes", args.hero, "shape", args.threshold)
    plot_structure_templates(classified, structure, args.out_dir / "structure-templates", args.hero, args.threshold)
    structure.to_csv(args.out_dir / "templates.csv")
    per_template.to_csv(args.out_dir / "structure-per-template.csv", index=False)
    by_access.to_csv(args.out_dir / "structure-by-access.csv", index=False)
    by_shape.to_csv(args.out_dir / "structure-by-shape.csv", index=False)

    report = [
        f"# Query structure and the gain of {args.hero}", "",
        "Access pattern: *class enumeration* when a variable constrained only by `rdf:type` is reached by no seed IRI; "
        "else *backlinks* when a pattern is reached only through its object; else *forward*. Shape is that of the required patterns' join graph (hub: three or more neighbours). Rate ratio: "
        f"geometric mean over instances of {args.hero}'s result arrival rate / the baseline's; classes as in "
        f"`classes.py` (±{args.threshold:.0%}).", "",
        "## By access pattern", "", to_markdown(by_access.round(2)), "",
        "## By shape", "", to_markdown(by_shape.round(2)), "",
        "## Templates", "", to_markdown(structure.drop(columns="seeds").reset_index()), "",
        "## Per template", "",
        to_markdown(per_template[["baseline", "template", "access", "shape", "rate_ratio", "slower", "no benefit",
                                  "faster", "undetermined"]].round(2)), ""]
    (args.out_dir / "structure.md").write_text("\n".join(report) + "\n")
    print("\n".join(report[:16]))


if __name__ == "__main__":
    main()
