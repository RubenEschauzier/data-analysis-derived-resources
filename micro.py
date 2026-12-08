"""Figures and tables of the micro-benchmarks (part B of the evaluation plan), one set per block.

Reads the results folder of `jbr-experiment-fedshop-discovery-micro` (`results/<point>/`, with `point.json`,
`micro.json` and one jbr output per arm in `<arm>/query-executions.csv`). Every point runs one query, five
measured executions per arm.

Per block it writes, into --out-dir:
- `<block>-times.pdf/.png`: time to the first result, half the answer and the whole answer against the block's
  knob, one line per arm (median over executions, whiskers from the fastest to the slowest execution);
- `<block>-speedup.pdf/.png`: the same three milestones as speedups over the block's baseline arm (pattern-only, or
  derived full where the block has no pattern-only arm): the baseline's median time / the arm's median time;
- `<block>.csv`: the numbers behind both, per point and arm.
B5 has four query series (join, mixed, bound with 10 or 500 values) over three discovery shapes and three pod
counts: one figure per series, with a panel per shape and pod count, for the first result and the whole answer.
`points.csv` lists every point with its parameters, answers and per-arm health.

    .venv/bin/python micro.py --results data-fedshop-micro-final-2026-12-03/results \
        --out-dir output-fedshop-micro-final-2026-12-03
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from analysis.headline import GRIDLINE, INK, MUTED, PAPER_RC, TEXT_IN, _save, load_executions  # noqa: E402

# Arms: the jbr experiment's `alg` values, their names in the paper, colour and marker. The colour follows the
# arm in every figure (validated as a categorical palette; pattern-only is the dark neutral baseline).
ARMS = {
    "derived-pattern-only": ("pattern-only", "#2b2b2b", "o"),
    "derived": ("derived full", "#257de0", "s"),
    "derived-extended": ("derived full + extended blocks", "#f47230", "^"),
    "derived-bound": ("derived full + bound composites", "#00b894", "D"),
    "derived-bound-bind-trickling": ("bound composites, bind trickling", "#6a4ce2", "v"),
    "derived-bound-no-threshold": ("bound composites, no threshold", "#f2a600", "P"),
}
MILESTONES = [("first", "first result"), ("half", "half the answer"), ("whole", "whole answer")]

# Per block: the knob on the x axis, how it is labelled and scaled, and the rows of panels (a second parameter).
BLOCKS = {
    "b2": dict(title="B2: selectivity", x="sigma", xlabel="selectivity σ", xlog=True, rows="series"),
    "b3": dict(title="B3: hop locality (σ = 0.1)", x="hop_share", xlabel="share of hops to another pod h",
               xlog=False, rows=None),
    "b4a": dict(title="B4a: bound composites, values per seed", x="values", xlabel="values", xlog=True,
                rows="sigma"),
    "b4b": dict(title="B4b: seed documents (100 values, σ = 0.1)", x="seed_documents",
                xlabel="seed documents", xlog=True, rows=None),
    "b4c": dict(title="B4c: the whole-or-bound threshold (σ = 1)", x="values", xlabel="values", xlog=True,
                rows=None),
}


def parse_args_list(args: list[str]) -> dict:
    """The point's data arguments (`microgen data b2 --series join --sigma 0.01 ...`) as parameters."""
    params = {"template": args[0]}
    names = {"--series": "series", "--sigma": "sigma", "--hop-share": "hop_share", "--values": "values",
             "--seed-documents": "seed_documents", "--discovery": "shape", "--pods": "pods"}
    for flag, value in zip(args[1::2], args[2::2]):
        key = names.get(flag, flag.lstrip("-").replace("-", "_"))
        params[key] = value if key in ("series", "shape") else float(value)
    return params


def time_to(arrivals: list[float], reference_rows: int, which: str) -> float:
    """When one execution reached a milestone (ms), NaN if it never did."""
    needed = {"first": 1, "half": max(1, math.ceil(reference_rows / 2)), "whole": max(1, reference_rows)}[which]
    return arrivals[needed - 1] if len(arrivals) >= needed else math.nan


def load(results: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One row per execution (point, arm, milestones), and one row per point."""
    executions, points = [], []
    for point_file in sorted(results.glob("*/point.json")):
        folder = point_file.parent
        point = json.loads(point_file.read_text())
        params = parse_args_list(point["args"])
        if point["block"] == "b5":
            params["series"] = (f"bound, {int(params['values'])} values" if params["template"] == "b4"
                                else params.get("series"))
        health = json.loads((folder / "health.json").read_text())["arms"]
        points.append({"label": point["label"], "block": point["block"], **params, "answers": point["answers"],
                       "triples": point["triples"], "documents": point["documents"],
                       "arms": ",".join(point["arms"]),
                       **{f"{arm} {k}": v[k] for arm, v in health.items()
                          for k in ("executions", "errors", "incomplete", "atTimeout", "failed")}})
        for arm in point["arms"]:
            df = load_executions(folder / arm / "query-executions.csv")
            raw = pd.read_csv(folder / arm / "query-executions.csv", sep=";", keep_default_na=False)
            for i, row in df.iterrows():
                executions.append({
                    "label": point["label"], "block": point["block"], **params, "arm": arm, "execution": i,
                    "reference_rows": row["reference_rows"], "delivered": len(row["arrivals"]),
                    "correct": str(raw.loc[i, "complete"]).lower() == "true",
                    "end": row["time_ms"],
                    **{m: time_to(row["arrivals"], row["reference_rows"], m) for m, _ in MILESTONES},
                })
    return pd.DataFrame(executions), pd.DataFrame(points)


def summarize(executions: pd.DataFrame, baseline: str) -> pd.DataFrame:
    """Per point and arm: median, fastest and slowest time per milestone (ms), and the speedup over `baseline`."""
    keys = [c for c in executions.columns if c not in
            ("arm", "execution", "reference_rows", "delivered", "correct", "end", "first", "half", "whole")]
    grouped = executions.groupby(keys + ["arm"], dropna=False)
    out = grouped.agg(**{f"{m}_{s}": (m, f) for m in ("first", "half", "whole", "end")
                         for s, f in (("median", "median"), ("min", "min"), ("max", "max"))},
                      executions=("execution", "count"), correct=("correct", "sum")).reset_index()
    base = out[out["arm"] == baseline].set_index("label")
    for m in ("first", "half", "whole", "end"):
        out[f"{m}_speedup"] = out["label"].map(base[f"{m}_median"]) / out[f"{m}_median"]
    return out


def _style_axis(ax, xlog: bool, ylog: bool) -> None:
    if xlog:
        ax.set_xscale("log")
    if ylog:
        ax.set_yscale("log")
        ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1, 2, 5)))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
        ax.yaxis.set_minor_formatter(NullFormatter())
    ax.grid(True, which="major", color=GRIDLINE, linewidth=0.4)
    ax.set_axisbelow(True)
    ax.tick_params(which="both", top=False, right=False)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def _draw(ax, frame: pd.DataFrame, x: str, metric: str, arms: list[str], whiskers: bool,
          label: bool = False) -> None:
    """One line per arm along x; whiskers span the fastest to the slowest execution; with `label`, the arm's
    name beside its last point (in text ink: the marker beside it carries the colour)."""
    ends = []
    for arm in arms:
        name, colour, marker = ARMS[arm]
        part = frame[frame["arm"] == arm].sort_values(x)
        if part.empty:
            continue
        xs = part[x].to_numpy(dtype=float)
        ys = part[metric].to_numpy(dtype=float)
        if whiskers:
            low = part[metric.replace("median", "min")].to_numpy(dtype=float)
            high = part[metric.replace("median", "max")].to_numpy(dtype=float)
            ax.vlines(xs, low, high, color=colour, linewidth=0.8, alpha=0.6)
        ax.plot(xs, ys, color=colour, marker=marker, markersize=4, linewidth=1.3, label=name,
                markeredgecolor="white", markeredgewidth=0.6)
        if label and np.isfinite(ys[-1]):
            ends.append((name, xs[-1], ys[-1]))
    if ends:
        _label_ends(ax, ends)


def _label_ends(ax, ends: list[tuple[str, float, float]], gap_pt: float = 7.5) -> None:
    """Names beside the lines' last points, moved apart vertically where they would overlap."""
    fig = ax.figure
    fig.canvas.draw()
    to_pt = 72 / fig.dpi
    placed = sorted(((ax.transData.transform((x, y))[1] * to_pt, name, x, y) for name, x, y in ends))
    positions = []
    for y_pt, *_ in placed:
        positions.append(max(y_pt, positions[-1] + gap_pt) if positions else y_pt)
    shift = (sum(p for p, *_ in placed) - sum(positions)) / len(positions)  # keep the group centred
    for (y_pt, name, x, y), pos in zip(placed, positions):
        ax.annotate(name, (x, y), xytext=(5, pos + shift - y_pt), textcoords="offset points", va="center",
                    fontsize=6, color=INK, annotation_clip=False)


def _x_ticks(ax, values: np.ndarray, xlog: bool) -> None:
    values = sorted(set(values))
    ax.set_xticks(values)
    ax.set_xticklabels([f"{v:g}" for v in values])
    ax.minorticks_off() if xlog else None


def _legend(fig, arms: list[str]) -> None:
    handles = [plt.Line2D([], [], color=ARMS[a][1], marker=ARMS[a][2], markersize=4, linewidth=1.3,
                          markeredgecolor="white", markeredgewidth=0.6, label=ARMS[a][0]) for a in arms]
    fig.legend(handles=handles, loc="lower center", ncol=len(handles), bbox_to_anchor=(0.5, 1.0),
               frameon=False, handlelength=2.0)


def plot_block(summary: pd.DataFrame, block: str, spec: dict, arms: list[str], baseline: str, out: Path) -> None:
    """Times and speedups per milestone (columns) and row parameter (rows)."""
    rows = sorted(summary[spec["rows"]].dropna().unique(), reverse=spec["rows"] == "sigma") if spec["rows"] else [None]
    for kind in ("times", "speedup"):
        fig, axes = plt.subplots(len(rows), len(MILESTONES), figsize=(TEXT_IN, 1.75 * len(rows) + 0.55),
                                 squeeze=False, sharex=True, sharey=(kind == "speedup") or "row")
        for r, row_value in enumerate(rows):
            frame = summary if row_value is None else summary[summary[spec["rows"]] == row_value]
            for c, (m, m_name) in enumerate(MILESTONES):
                ax = axes[r][c]
                _style_axis(ax, spec["xlog"], ylog=True)
                if kind == "times":
                    shown = frame.assign(**{f"{m}_median": frame[f"{m}_median"] / 1000,
                                            f"{m}_min": frame[f"{m}_min"] / 1000,
                                            f"{m}_max": frame[f"{m}_max"] / 1000})
                    _draw(ax, shown, spec["x"], f"{m}_median", arms, whiskers=True,
                          label=(r == 0 and c == len(MILESTONES) - 1))
                else:
                    ax.axhline(1, color=MUTED, linewidth=0.8, linestyle=(0, (3, 2)))
                    _draw(ax, frame, spec["x"], f"{m}_speedup", [a for a in arms if a != baseline],
                          whiskers=False, label=(r == 0 and c == len(MILESTONES) - 1))
                _x_ticks(ax, frame[spec["x"]].to_numpy(dtype=float), spec["xlog"])
                if r == 0:
                    ax.set_title(m_name, fontsize=8, color=INK)
                if r == len(rows) - 1:
                    ax.set_xlabel(spec["xlabel"])
                if c == 0:
                    label = "time (s)" if kind == "times" else f"speedup over {ARMS[baseline][0]}"
                    if row_value is not None:
                        label = f"{spec['rows'].replace('sigma', 'σ')} = {row_value:g}\n{label}" \
                            if isinstance(row_value, float) else f"{row_value}\n{label}"
                    ax.set_ylabel(label)
        if kind == "speedup":
            for ax in axes.flat:
                lo, hi = ax.get_ylim()
                ax.set_ylim(min(lo, 0.8), max(hi, 1.25))
        _legend(fig, arms if kind == "times" else [a for a in arms if a != baseline])
        fig.tight_layout()
        fig.suptitle(spec["title"], y=1.0 + 0.32 / fig.get_figheight(), fontsize=8.5, color=INK)
        _save(fig, out / f"{block}-{kind}")


def plot_b5(summary: pd.DataFrame, arms: list[str], out: Path) -> None:
    """Per query series: a panel per discovery shape (rows) and pod count (columns), σ on the x axis."""
    shapes = ["fan-out", "chain", "tree"]
    pods = sorted(summary["pods"].dropna().unique())
    for series in sorted(summary["series"].dropna().unique()):
        part = summary[summary["series"] == series]
        series_arms = [a for a in arms if a in set(part["arm"])]
        for m, m_name in (("first", "first result"), ("whole", "whole answer")):
            fig, axes = plt.subplots(len(shapes), len(pods), figsize=(TEXT_IN, 1.6 * len(shapes) + 0.55),
                                     squeeze=False, sharex=True, sharey=True)
            for r, shape in enumerate(shapes):
                for c, p in enumerate(pods):
                    ax = axes[r][c]
                    _style_axis(ax, xlog=True, ylog=True)
                    frame = part[(part["shape"] == shape) & (part["pods"] == p)]
                    shown = frame.assign(**{f"{m}_{s}": frame[f"{m}_{s}"] / 1000 for s in ("median", "min", "max")})
                    _draw(ax, shown, "sigma", f"{m}_median", series_arms, whiskers=True,
                          label=(r == 0 and c == len(pods) - 1))
                    _x_ticks(ax, frame["sigma"].to_numpy(dtype=float), True)
                    if r == 0:
                        ax.set_title(f"{int(p)} pods", fontsize=8, color=INK)
                    if r == len(shapes) - 1:
                        ax.set_xlabel("selectivity σ")
                    if c == 0:
                        ax.set_ylabel(f"{shape}\ntime (s)")
            _legend(fig, series_arms)
            fig.tight_layout()
            fig.suptitle(f"B5: discovery while querying, {series} series: time to the {m_name}",
                         y=1.0 + 0.32 / fig.get_figheight(), fontsize=8.5, color=INK)
            slug = series.replace(", ", "-").replace(" ", "-")
            _save(fig, out / f"b5-{slug}-{m}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update(PAPER_RC)

    executions, points = load(args.results)
    points.to_csv(args.out_dir / "points.csv", index=False)
    wrong = executions[~executions["correct"]]
    print(f"{len(points)} points, {len(executions)} executions, {len(wrong)} not complete and correct")

    for block in ("b2", "b3", "b4a", "b4b", "b4c", "b5"):
        part = executions[executions["block"] == block].dropna(axis=1, how="all")
        arms = [a for a in ARMS if a in set(part["arm"])]
        baseline = "derived-pattern-only" if "derived-pattern-only" in arms else "derived"
        summary = summarize(part, baseline)
        summary.to_csv(args.out_dir / f"{block}.csv", index=False)
        if block == "b5":
            plot_b5(summary, arms, args.out_dir)
        else:
            plot_block(summary, block, BLOCKS[block], arms, baseline, args.out_dir)
        print(f"{block}: {part['label'].nunique()} points, arms {', '.join(ARMS[a][0] for a in arms)}; "
              f"baseline {ARMS[baseline][0]}")


if __name__ == "__main__":
    main()
