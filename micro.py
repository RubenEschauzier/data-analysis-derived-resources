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
B5 (four query series over three link shapes and three pod counts) is one figure, `b5.pdf`: the speedup to the whole
answer over pattern-only against the number of pods, a column per series and a row per σ; the link shapes (fan-out, chain,
tree) do not differ, so each is a faint dot and the line is their median. The per-shape figures are in `b5-by-shape/`
(from the earlier version of this script).
`points.csv` lists every point with its parameters, answers and per-arm health.

    .venv/bin/python micro.py --results experiments/fedshop-micro/data/2026-12-03/results \
        --out-dir experiments/fedshop-micro/output/2026-12-03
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

from analysis.headline import COLUMN_IN, GRIDLINE, INK, MUTED, PAPER_RC, TEXT_IN, load_executions, save_figure  # noqa: E402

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
    "b4b": dict(title="B4b: seed documents (500 values)", x="seed_documents",
                xlabel="seed documents", xlog=True, rows="sigma"),
    "b4c": dict(title="B4c: the whole-or-bound threshold", x="values", xlabel="values", xlog=True,
                rows="sigma"),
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


def _tick_label(value: float) -> str:
    """A tick label; thousands as 1k, 20k so that neighbours on a log axis do not run into each other."""
    return f"{value / 1000:g}k" if value >= 1000 and value == int(value) else f"{value:g}"


def _x_ticks(ax, values: np.ndarray, xlog: bool) -> None:
    values = sorted(set(values))
    ax.set_xticks(values)
    ax.set_xticklabels([_tick_label(v) for v in values])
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
                _x_ticks(ax, summary[spec["x"]].to_numpy(dtype=float), spec["xlog"])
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
        save_figure(fig, out / f"{block}-{kind}")


def plot_b5(summary: pd.DataFrame, arms: list[str], out: Path, baseline: str = "derived-pattern-only") -> None:
    """One figure: the speedup to the whole answer over pattern-only against the number of pods.

    Columns are the query series, rows σ. The three discovery shapes (fan-out, chain, tree) are not separated: they
    do not differ (see README), so each shape is a faint dot and the line joins the median over the shapes.
    """
    series_list = sorted(summary["series"].dropna().unique())
    sigmas = sorted(summary["sigma"].dropna().unique(), reverse=True)
    pods = sorted(summary["pods"].dropna().unique())
    shown = [a for a in arms if a != baseline]
    fig, axes = plt.subplots(len(sigmas), len(series_list), figsize=(TEXT_IN, 1.45 * len(sigmas) + 0.6),
                             squeeze=False, sharex=True, sharey=True)
    for c, series in enumerate(series_list):
        for r, sigma in enumerate(sigmas):
            ax = axes[r][c]
            _style_axis(ax, xlog=True, ylog=True)
            ax.axhline(1, color=MUTED, linewidth=0.8, linestyle=(0, (3, 2)), zorder=1)
            for arm in shown:
                label, color, marker = ARMS[arm]
                frame = summary[(summary["series"] == series) & (summary["sigma"] == sigma) & (summary["arm"] == arm)]
                if frame.empty:
                    continue
                ax.scatter(frame["pods"], frame["whole_speedup"], s=7, color=color, alpha=0.35, linewidth=0, zorder=2)
                med = frame.groupby("pods")["whole_speedup"].median()
                ax.plot(med.index, med.values, color=color, marker=marker, markersize=3.5, linewidth=1.3,
                        markeredgecolor="white", markeredgewidth=0.4, zorder=3)
            ax.set_xticks(pods, [f"{int(p)}" for p in pods])
            ax.xaxis.set_minor_formatter(NullFormatter())
            if r == 0:
                ax.set_title(series, fontsize=7.5, color=INK)
            if r == len(sigmas) - 1:
                ax.set_xlabel("pods")
            if c == 0:
                ax.set_ylabel(f"σ = {sigma:g}\nspeedup")
    _legend(fig, shown)
    fig.tight_layout()
    fig.suptitle("B5: discovery while querying, speedup to the whole answer over pattern-only "
                 "(line: median over the three link shapes, dots: each shape)",
                 y=1.0 + 0.32 / fig.get_figheight(), fontsize=8, color=INK)
    save_figure(fig, out / "b5")


# Paper figures (VLDB two-column layout): one column-wide figure per pair of blocks, the two panels side by side
# on a shared y axis, only the whole answer; what each panel shows is in the caption (README). The per-milestone
# figures of plot_block stay for the appendix.
GAIN_TINT, LOSS_TINT = "#257de0", "#e5533d"  # faint fills above / below speedup 1; marks keep their own colours
SERIES_STYLE = {"constant": ("constant", "#257de0", "s"), "join": ("join", "#f47230", "^"),
                "mixed": ("mixed", "#00b894", "D")}
SIGMA_COLOURS = {4.0: "#6a4ce2", 2.0: "#257de0", 1.0: "#00b894", 0.1: "#f2a600"}
SMALL = 5.5  # pt: legends, call-outs and margin words in the small paper figures


def _line(ax, part: pd.DataFrame, x: str, colour: str, marker: str, label: str | None, style="-",
          metric: str = "whole_speedup") -> None:
    ax.plot(part[x], part[metric], color=colour, marker=marker, markersize=3, linewidth=1.1,
            linestyle=style, label=label, markeredgecolor="white", markeredgewidth=0.4, zorder=3)


def _zones(axes, lo: float, hi: float) -> None:
    """Speedup 1 as a dashed line, a faint tint above (faster than the baseline) and below (slower), on every panel
    of a shared y range."""
    for ax in axes:
        ax.set_ylim(lo, hi)
        ax.axhspan(1, hi, color=GAIN_TINT, alpha=0.06, linewidth=0, zorder=0)
        ax.axhspan(lo, 1, color=LOSS_TINT, alpha=0.06, linewidth=0, zorder=0)
        ax.axhline(1, color=MUTED, linewidth=0.7, linestyle=(0, (3, 2)), zorder=1)


def _small_axis(ax, xlog: bool, ticks: list[float], xlabel: str, letter: str, title: str) -> None:
    _style_axis(ax, xlog=xlog, ylog=True)
    ax.set_xticks(ticks)
    ax.set_xticklabels([_tick_label(t) for t in ticks])
    if xlog:
        ax.minorticks_off()
    ax.tick_params(labelsize=6, pad=1.5, length=2)
    ax.set_xlabel(xlabel, fontsize=6.5, labelpad=1.5)
    ax.set_title(f"$\\bf{{({letter})}}$ {title}", fontsize=7, color=INK, loc="left", pad=3)


def _small_legend(ax, **kwargs) -> None:
    ax.legend(fontsize=SMALL, handlelength=1.6, handletextpad=0.4, borderaxespad=0.3, labelspacing=0.25,
              **kwargs)


def _y_range(*columns: pd.Series) -> tuple[float, float]:
    values = pd.concat(columns).dropna()
    return min(values.min(), 1) / 1.6, max(values.max(), 1) * 1.9


def _save_pair(fig, axes, ylabel: str, out: Path) -> None:
    axes[0].set_ylabel(ylabel, fontsize=6.5, labelpad=1.5)
    fig.subplots_adjust(left=0.13, right=0.94, bottom=0.2, top=0.9, wspace=0.08)
    save_figure(fig, out)


def plot_paper_selectivity_locality(summaries: dict[str, pd.DataFrame], out: Path) -> None:
    """(a) B2: derived full over pattern-only against σ, a line per query series; (b) B3: derived full and extended
    blocks over pattern-only against the share of hops that leave the pod, to the whole answer (solid) and to the
    first result (dotted)."""
    if not {"b2", "b3"} <= summaries.keys():
        return
    fig, axes = plt.subplots(1, 2, figsize=(COLUMN_IN, 1.75), sharey=True)
    left, right = axes
    b2 = summaries["b2"][summaries["b2"]["arm"] == "derived"]
    b3 = summaries["b3"][summaries["b3"]["arm"].isin(["derived", "derived-extended"])]

    _small_axis(left, True, [0.001, 0.01, 0.1, 1, 8], "selectivity σ", "a", "B2: selectivity")
    for series, (name, colour, marker) in SERIES_STYLE.items():
        _line(left, b2[b2["series"] == series].sort_values("sigma"), "sigma", colour, marker, name)
    _small_legend(left, loc="upper right")

    _small_axis(right, False, [0, 0.25, 0.5, 0.75, 1], "hops to another pod h", "b", "B3: hop locality")
    right.set_xticklabels(["0", ".25", ".5", ".75", "1"])
    for arm in ("derived", "derived-extended"):
        part = b3[b3["arm"] == arm].sort_values("hop_share")
        _line(right, part, "hop_share", ARMS[arm][1], ARMS[arm][2], None)
        _line(right, part, "hop_share", ARMS[arm][1], ARMS[arm][2], None, style=(0, (1, 1.2)),
              metric="first_speedup")
    handles = [plt.Line2D([], [], color=ARMS[a][1], marker=ARMS[a][2], markersize=3, linewidth=1.1,
                          markeredgecolor="white", markeredgewidth=0.4, label=l)
               for a, l in (("derived", "derived full"), ("derived-extended", "+ extended blocks"))]
    handles += [plt.Line2D([], [], color=MUTED, linewidth=1.0, linestyle=st, label=l)
                for l, st in (("whole answer", "-"), ("first result", (0, (1, 1.2))))]
    _small_legend(right, handles=handles, loc="center left", bbox_to_anchor=(0.28, 0.52))
    right.tick_params(labelleft=False)

    _zones(axes, *_y_range(b2["whole_speedup"], b3["whole_speedup"], b3["first_speedup"]))
    _save_pair(fig, axes, "speedup over pattern-only", out / "micro-selectivity-locality")


def plot_paper_bound(summaries: dict[str, pd.DataFrame], out: Path) -> None:
    """(a) B4b: binding a trickling seed over derived full against the number of seed documents, a line per σ;
    (b) B4c: bound composites with the rule's 500-value threshold and without it over derived full, against the
    seed's size, σ = 1 solid and 0.1 dashed."""
    if not {"b4b", "b4c"} <= summaries.keys():
        return
    fig, axes = plt.subplots(1, 2, figsize=(COLUMN_IN, 1.75), sharey=True)
    left, right = axes
    b4b = summaries["b4b"][summaries["b4b"]["arm"] == "derived-bound-bind-trickling"]
    b4c = summaries["b4c"][summaries["b4c"]["arm"].isin(["derived-bound", "derived-bound-no-threshold"])]

    _small_axis(left, True, [1, 10, 100, 2000], "seed documents", "a", "B4b: trickling seed")
    for sigma, colour in SIGMA_COLOURS.items():
        _line(left, b4b[b4b["sigma"] == sigma].sort_values("seed_documents"), "seed_documents", colour, "v",
              f"σ = {sigma:g}")
    _small_legend(left, loc="lower right", ncol=2, columnspacing=0.6)

    _small_axis(right, True, [250, 1000, 10000, 50000], "seed values n", "b", "B4c: one-shot seed")
    right.set_xlim(250 / 1.6, 50000 * 1.6)
    styles = {1.0: "-", 0.1: (0, (2, 1.2))}
    for arm in ("derived-bound", "derived-bound-no-threshold"):
        for sigma, style in styles.items():
            _line(right, b4c[(b4c["arm"] == arm) & (b4c["sigma"] == sigma)].sort_values("values"), "values",
                  ARMS[arm][1], ARMS[arm][2], None, style)
    handles = [plt.Line2D([], [], color=ARMS[a][1], marker=ARMS[a][2], markersize=3, linewidth=1.1,
                          markeredgecolor="white", markeredgewidth=0.4, label=l)
               for a, l in (("derived-bound", "rule (500)"), ("derived-bound-no-threshold", "no threshold"))]
    handles += [plt.Line2D([], [], color=MUTED, linewidth=1.0, linestyle=st, label=f"σ = {s:g}")
                for s, st in styles.items()]
    _small_legend(right, handles=handles, loc="lower left")
    right.tick_params(labelleft=False)

    _zones(axes, *_y_range(b4b["whole_speedup"], b4c["whole_speedup"]))
    _save_pair(fig, axes, "speedup over derived full", out / "micro-bound-composites")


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

    summaries = {}
    for block in ("b2", "b3", "b4a", "b4b", "b4c", "b5"):
        part = executions[executions["block"] == block].dropna(axis=1, how="all")
        arms = [a for a in ARMS if a in set(part["arm"])]
        baseline = "derived-pattern-only" if "derived-pattern-only" in arms else "derived"
        summary = summarize(part, baseline)
        summary.to_csv(args.out_dir / f"{block}.csv", index=False)
        summaries[block] = summary
        if block == "b5":
            plot_b5(summary, arms, args.out_dir, baseline)
        else:
            plot_block(summary, block, BLOCKS[block], arms, baseline, args.out_dir)
        print(f"{block}: {part['label'].nunique()} points, arms {', '.join(ARMS[a][0] for a in arms)}; "
              f"baseline {ARMS[baseline][0]}")
    plot_paper_selectivity_locality(summaries, args.out_dir)
    plot_paper_bound(summaries, args.out_dir)


if __name__ == "__main__":
    main()
