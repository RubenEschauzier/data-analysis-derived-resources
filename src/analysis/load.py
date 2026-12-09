"""Server load against total server work: does a configuration load the servers harder while doing less work?

Three measures per execution (the figures show the first and last), from the CPU the servers use (FedShop: CSS and the SPARQL endpoints):
- average load: server CPU seconds / execution time, the cores kept busy on average;
- peak load: per server component its highest CPU use over one 50 ms sample, summed (cores). Components need not
  peak at the same moment, so this bounds the servers' combined peak from above;
- total work: server CPU seconds, which grows with execution time.
A configuration that ends sooner can do less work in total at a higher load; plotting load against work separates
the two. Per instance every measure is the geometric mean over repetitions. A run cut off at the timeout did more
work than it was measured for; its loads are measured over the time it ran.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

from .headline import (COLUMN_IN, HEADLINE_MUTED, HEADLINE_RULE, HERO, TEXT_IN, Configuration, draw_boxes, geomean, headline_rc,
                       label_quadrants, line_style, log_y_axis, ratio_axes, save_figure)

# Column, title, unit. Peak load is kept in the tables only: components hit their core limit in nearly every run
LOAD_MEASURES = (("load", "Average server load", "cores"), ("peak", "Peak server load", "cores"),
                 ("cpu_s", "Server CPU time", "s"))
PLOTTED = ("load", "cpu_s")


def instance_load(config: Configuration, timeout_ms: float) -> pd.DataFrame:
    """Per instance, the geometric mean over repetitions of each of LOAD_MEASURES.

    @return Indexed by instance, with `timed_out` when some repetition hit the timeout.
    """
    runs = config.executions
    frame = pd.DataFrame({
        "instance": runs["instance"], "template": runs["name"],
        "load": runs["server_cpu_ms"] / runs["time_ms"], "peak": runs["server_peak_cores"],
        "cpu_s": runs["server_cpu_ms"] / 1000, "timed_out": runs["time_ms"] >= 0.99 * timeout_ms})
    grouped = frame.groupby("instance")
    return pd.DataFrame({"template": grouped["template"].first(),
                         **{column: grouped[column].apply(geomean) for column, _, _ in LOAD_MEASURES},
                         "timed_out": grouped["timed_out"].any()})


def load_ratios(baseline: pd.DataFrame, config: pd.DataFrame, name: str) -> pd.DataFrame:
    """Per instance, configuration / baseline for each of LOAD_MEASURES (`instance_load` frames).

    @return One row per shared instance; `timed_out` when either configuration hit the timeout there.
    """
    shared = baseline.index.intersection(config.index)
    base, conf = baseline.loc[shared], config.loc[shared]
    return pd.DataFrame({"configuration": name, "instance": shared, "template": base["template"].to_numpy(),
                         **{f"{column}_ratio": (conf[column] / base[column]).to_numpy()
                            for column, _, _ in LOAD_MEASURES},
                         "timed_out": (base["timed_out"] | conf["timed_out"]).to_numpy()})


def load_summary(loads: dict[str, pd.DataFrame], ratios: pd.DataFrame) -> pd.DataFrame:
    """Per configuration, geometric means over instances of each measure and of its ratio to the baseline."""
    rows = []
    for name, frame in loads.items():
        own = ratios[ratios["configuration"] == name]
        row = {"configuration": name, "instances": len(frame), "timed_out": int(frame["timed_out"].sum())}
        for column, _, _ in LOAD_MEASURES:
            row[column] = geomean(frame[column])
            row[f"{column}_ratio"] = geomean(own[f"{column}_ratio"]) if len(own) else 1.0
            row[f"{column}_higher"] = int((own[f"{column}_ratio"] > 1).sum())
        rows.append(row)
    return pd.DataFrame(rows)


def plot_load(loads: dict[str, pd.DataFrame], out: Path, baseline: str, hero: str = HERO) -> None:
    """Box plots per configuration of each measure: one panel per measure, every instance a dot over its box.

    Hollow dots are instances where some repetition hit the timeout.
    """
    names = list(loads)
    colors = [line_style(name, baseline, hero)[0] for name in names]
    measures = [m for m in LOAD_MEASURES if m[0] in PLOTTED]
    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(1, len(measures), figsize=(TEXT_IN, 2.3), squeeze=False)
        for index, (ax, (column, title, unit)) in enumerate(zip(axes[0], measures)):
            groups = [loads[name][column].to_numpy() for name in names]
            draw_boxes(ax, groups, [loads[name]["timed_out"].to_numpy() for name in names], list(range(len(names))),
                       colors, width=0.55)
            log_y_axis(ax, np.concatenate(groups), "")
            ax.set_title(f"({chr(ord('a') + index)}) {title} ({unit})", loc="left", fontsize=7.5, pad=3)
            ax.set_xlim(-0.6, len(names) - 0.4)
            ax.set_xticks(range(len(names)), [textwrap.fill(name, 12) for name in names])
            ax.tick_params(axis="x", length=0, labelsize=6.3)
            ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
            ax.set_axisbelow(True)
            ax.spines["left"].set_visible(True)
        fig.legend(handles=[Line2D([], [], linestyle="none", marker="o", markersize=3.5, markerfacecolor="white",
                                   markeredgecolor=HEADLINE_MUTED, label="a repetition timed out")],
                   loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False, borderaxespad=0.0)
        fig.tight_layout(pad=0.25, w_pad=1.2)
        save_figure(fig, out)


def plot_load_panels(loads: dict[str, pd.DataFrame], out_prefix: Path, baseline: str, hero: str = HERO) -> None:
    """The panels of `plot_load` as separate figures, `<out_prefix>-<column>.pdf`, each half a column wide.

    For the paper, which puts them side by side in one column as subfigures with their own captions, so the
    panels carry no title or legend: the measure and unit go in the subcaption, the hollow dots in the caption.
    """
    names = list(loads)
    colors = [line_style(name, baseline, hero)[0] for name in names]
    for column, _, _ in (m for m in LOAD_MEASURES if m[0] in PLOTTED):
        with plt.rc_context(headline_rc()):
            fig, ax = plt.subplots(figsize=(COLUMN_IN / 2, 1.55))
            groups = [loads[name][column].to_numpy() for name in names]
            draw_boxes(ax, groups, [loads[name]["timed_out"].to_numpy() for name in names], list(range(len(names))),
                       colors, width=0.55)
            log_y_axis(ax, np.concatenate(groups), "")
            ax.set_xlim(-0.6, len(names) - 0.4)
            ax.set_xticks(range(len(names)), [textwrap.fill(name, 10) for name in names])
            ax.tick_params(axis="x", length=0, labelsize=6.3)
            ax.tick_params(axis="y", labelsize=6.3)
            ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
            ax.set_axisbelow(True)
            ax.spines["left"].set_visible(True)
            fig.tight_layout(pad=0.2)
            save_figure(fig, out_prefix.with_name(f"{out_prefix.name}-{column.replace('_', '-')}"))


def plot_load_vs_work(ratios: pd.DataFrame, out: Path, baseline: str, hero: str = HERO) -> None:
    """Per instance, the change in average server load against the change in total server work, both against the baseline.

    One panel per configuration. Left of 1 the servers do less work in total, below 1 they carry a lower load on
    average. Hollow points involve a timeout: the work is measured up to it.
    """
    names = list(ratios["configuration"].unique())
    rows = [("load_ratio", LOAD_MEASURES[0][1])]
    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(len(rows), len(names), figsize=(TEXT_IN, 0.45 + 2.3 * len(rows)), squeeze=False)
        for row, (column, title) in enumerate(rows):
            for col, name in enumerate(names):
                ax = axes[row][col]
                own = ratios[ratios["configuration"] == name]
                color = line_style(name, baseline, hero)[0]
                # Per column, so one configuration far from the baseline does not flatten the others
                ratio_axes(ax, own[["cpu_s_ratio", *(c for c, _ in rows)]].to_numpy(), quadrant_label=False,
                           diagonal_label=False, shaded="lower")
                clean = ~own["timed_out"]
                ax.scatter(own.loc[clean, "cpu_s_ratio"], own.loc[clean, column], s=9, color=color,
                           edgecolor="white", linewidth=0.3, zorder=3)
                ax.scatter(own.loc[~clean, "cpu_s_ratio"], own.loc[~clean, column], s=9, facecolor="white",
                           edgecolor=color, linewidth=0.6, zorder=3)
                label_quadrants(ax, own["cpu_s_ratio"], own[column], ("higher load", "lower load"))
                ax.set_title(f"({chr(ord('a') + row * len(names) + col)}) {name}\n"
                             f"{geomean(own[column]):.2f}× load, {geomean(own['cpu_s_ratio']):.2f}× CPU time "
                             "(geo. mean)", loc="left", fontsize=7, pad=3, linespacing=1.3)
                if row == len(rows) - 1:
                    ax.set_xlabel(f"Server CPU time, relative to {baseline}", labelpad=2)
            axes[row][0].set_ylabel(f"{title}, relative to {baseline}", labelpad=2)
        fig.legend(handles=[Line2D([], [], linestyle="none", marker="o", markersize=3.5, markerfacecolor="white",
                                   markeredgecolor=HEADLINE_MUTED,
                                   label="a repetition timed out (CPU time measured until the timeout)")],
                   loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False, borderaxespad=0.0)
        fig.tight_layout(pad=0.25, w_pad=1.0, h_pad=1.0)
        save_figure(fig, out)
