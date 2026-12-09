"""Scaling: how a configuration's gain over the baseline changes along a sweep (pod size, number of pods).

Each sweep point regenerates the workload, so an instance at one point is not the same query at the
next: only templates carry over. Every number is therefore computed per point (paired speedups,
classes) and compared across points, never paired across them.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter, NullLocator
import numpy as np
import pandas as pd

from .classes import CLASS_COLORS, CLASSES, THRESHOLD, classify, classify_instances
from .headline import (COLUMN_IN, HEADLINE_MUTED, HEADLINE_RULE, TEXT_IN, Configuration, draw_boxes, geomean,
                       headline_rc, instance_milestones, line_style, load_executions, log_y_axis, paired_speedups,
                       save_figure)

SCALING_MILESTONES = ("first 10%", "half the answer", "whole answer")
# Hero blue, light to dark, so the whole answer (the class metric) reads first
MILESTONE_STYLE = {"first 10%": ("#a3bfe9", (0, (1.2, 1.4))), "half the answer": ("#6d97df", (0, (4.5, 1.6))),
                   "whole answer": ("#1449c2", "solid")}
MILESTONE_LABELS = {"half the answer": "first 50%"}


def load_sweep(sweep: Path, combinations: dict[str, str]) -> dict[float, list[Configuration]]:
    """The configurations at every point of a sweep laid out as `<prefix><value>/combination_<i>/query-executions.csv`.

    @param combinations  Configuration name to combination number, e.g. {"pattern-only": "1"}. A number written
        `<i>@<point>` takes that combination from the one point (e.g. "3@0") and uses it at every point: for a
        configuration the swept variable cannot affect, run once, such as traversal only along the endpoint fraction
        (the data and queries are the same at every fraction, and traversal never queries a publisher's endpoint).
    @return Per point value (from the folder name, e.g. x0.5 -> 0.5), its configurations, ordered by value.
    """
    folders = {}
    for folder in sweep.iterdir():
        value = re.search(r"\d+(\.\d+)?$", folder.name)
        if folder.is_dir() and value:
            folders[float(value.group())] = folder
    fixed = {}
    for name, number in combinations.items():
        if "@" in number:
            combination, point = number.split("@")
            if float(point) not in folders:
                raise ValueError(f"{name}: no point {point} in {sweep}")
            fixed[name] = load_executions(folders[float(point)] / f"combination_{combination}" / "query-executions.csv")
    points = {}
    for value, folder in folders.items():
        points[value] = [
            Configuration(name, fixed[name] if name in fixed else
                          load_executions(folder / f"combination_{number}" / "query-executions.csv"))
            for name, number in combinations.items()]
    return dict(sorted(points.items()))


# A sweep of shares (the fraction of publishers with an endpoint, 0 to 1) is drawn on a linear axis in percent;
# a sweep of scales (pod size, number of pods) on a log axis in ×. Set once by `use_share_axis`.
SHARE_AXIS = False


def use_share_axis(share: bool = True) -> None:
    """Draw the sweep points as shares (linear x axis, percent labels) instead of scales (log x axis, ×)."""
    global SHARE_AXIS
    SHARE_AXIS = share


def point_label(value: float) -> str:
    """How a sweep point is written on the axes: 0.5 -> 0.5×, 4 -> 4×; as a share, 0.25 -> 25%."""
    return f"{value:.0%}" if SHARE_AXIS else f"{value:g}×"


def _point_scale(ax, values: list[float], margin: float) -> None:
    """The x scale and limits of a sweep: log with a multiplicative margin, or linear with 1/margin-ish room."""
    if SHARE_AXIS:
        pad = 0.06 * max(values[-1] - values[0], 0.25)
        ax.set_xlim(values[0] - pad, values[-1] + pad)
    else:
        ax.set_xscale("log", base=2)
        ax.set_xlim(values[0] / margin, values[-1] * margin)


def scaling_times(points: dict[float, list[Configuration]], timeout_ms: float, seed: int = 0,
                  resamples: int = 2000) -> pd.DataFrame:
    """Per point and configuration, the geometric mean time to the whole answer over instances (s), with a 95% interval.

    @return Runs that never complete the answer count at the timeout (`censored` counts the instances with one).
    """
    rng = np.random.default_rng(seed)
    rows = []
    for value, configs in points.items():
        for config in configs:
            times = instance_milestones(config, timeout_ms)
            logs = np.log(times[1.0].to_numpy() / 1000)
            means = np.exp(rng.choice(logs, (resamples, len(logs))).mean(axis=1))
            rows.append({"point": value, "configuration": config.name, "instances": len(logs),
                         "time_s": float(np.exp(logs.mean())), "ci_low": float(np.percentile(means, 2.5)),
                         "ci_high": float(np.percentile(means, 97.5)),
                         "censored": int(times["censored_1.0"].sum())})
    return pd.DataFrame(rows)


def scaling_speedups(points: dict[float, list[Configuration]], baseline: str, hero: str,
                     timeout_ms: float) -> pd.DataFrame:
    """Per point, the hero's paired speedups over the baseline (`paired_speedups`' summary, with the point)."""
    frames = []
    for value, configs in points.items():
        by_name = {c.name: c for c in configs}
        summary, _ = paired_speedups(by_name[baseline], by_name[hero], timeout_ms)
        frames.append(summary.assign(point=value))
    return pd.concat(frames, ignore_index=True)


def scaling_classes(points: dict[float, list[Configuration]], baseline: str, hero: str, timeout_ms: float,
                    threshold: float = THRESHOLD) -> pd.DataFrame:
    """Per point, every instance classified against the baseline (`classify_instances`, with the point)."""
    frames = []
    for value, configs in points.items():
        by_name = {c.name: c for c in configs}
        frames.append(classify_instances(by_name[baseline], by_name[hero], timeout_ms, threshold).assign(point=value))
    return pd.concat(frames, ignore_index=True)


def template_ratios(classified: pd.DataFrame, threshold: float = THRESHOLD) -> pd.DataFrame:
    """Per template and point, the geometric mean rate ratio over its instances and the class of that mean.

    @return Bounded ratios are included as they are, `bounded` counts them.
    """
    rows = []
    for (template, value), frame in classified.groupby(["template", "point"]):
        ratio = geomean(frame["rate_ratio"])
        rows.append({"template": template, "point": value, "instances": len(frame), "rate_ratio": ratio,
                     "bounded": int((frame["kind"] != "exact").sum()), "class": classify(ratio, "exact", threshold)})
    return pd.DataFrame(rows)


def _point_axis(ax, values: list[float], label: str) -> None:
    """An x-axis (log, or linear for shares) ticked at the sweep's points."""
    _point_scale(ax, values, 1.35)
    ax.xaxis.set_major_locator(FixedLocator(values))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: point_label(v)))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.set_xlabel(label, labelpad=2)


def _ratio_y_axis(ax, low: float, high: float) -> None:
    """A log y-axis of ratios from `low` to `high`, ticked at even steps on the log scale."""
    ax.set_yscale("log")
    ax.set_ylim(low, high)
    steps = [1, 1.25, 1.5, 2, 3, 4] if high < 5 else [0.25, 0.5, 1, 2, 4, 8, 16]
    ax.yaxis.set_major_locator(FixedLocator([s for s in steps if low <= s <= high]))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}×"))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_minor_formatter(NullFormatter())


def plot_scaling(speedups: pd.DataFrame, out: Path, baseline: str, hero: str, variable: str,
                 lower_bound: bool = False) -> None:
    """The hero's paired speedups over the baseline to the first 10%, half and whole answer along the sweep.

    Each with its 95% bootstrap interval over the point's instances, dodged along x so they do not hide each other.
    With `lower_bound`, the lower bound that also counts the instances only the baseline never reached, at the
    timeout (`at_least`): for a baseline that times out on most instances, where the speedup over the instances
    both complete leaves out where the gain is largest.
    """
    shown = speedups[speedups["milestone"].isin(SCALING_MILESTONES)]
    if lower_bound:
        shown = shown.assign(speedup=shown["at_least"], ci_low=shown["at_least_low"],
                             ci_high=shown["at_least_high"])
    values = sorted(shown["point"].unique())
    with plt.rc_context(headline_rc()):
        fig, ax = plt.subplots(figsize=(COLUMN_IN, 2.1))
        for offset, milestone in zip((0.93, 1.0, 1.075), SCALING_MILESTONES):
            frame = shown[shown["milestone"] == milestone]
            color, dash = MILESTONE_STYLE[milestone]
            x = frame["point"] + (offset - 1) * 0.4 if SHARE_AXIS else frame["point"] * offset
            ax.vlines(x, frame["ci_low"], frame["ci_high"], color=color, linewidth=0.9, alpha=0.8, zorder=2)
            ax.plot(x, frame["speedup"], color=color, linestyle=dash, linewidth=1.5, marker="o", markersize=3,
                    zorder=3)
        _ratio_y_axis(ax, min(0.95, shown["ci_low"].min() / 1.05), shown["ci_high"].max() * 1.05)
        _point_axis(ax, values, variable)
        ax.set_ylabel(f"Speedup over {baseline}" + (" (at least)" if lower_bound else ""), labelpad=3)
        # Lines without markers and long enough to show the dash, so each pattern reads in the legend
        ax.legend(handles=[Line2D([], [], color=MILESTONE_STYLE[m][0], linestyle=MILESTONE_STYLE[m][1], linewidth=1.5,
                                  label=MILESTONE_LABELS.get(m, m)) for m in SCALING_MILESTONES],
                  loc="lower right" if lower_bound else "upper left", frameon=False, handlelength=3.6,
                  borderaxespad=0.2, labelspacing=0.35)
        ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
        ax.set_axisbelow(True)
        ax.spines["left"].set_visible(True)
        ax.tick_params(axis="y", length=2.5)
        fig.tight_layout(pad=0.25)
        save_figure(fig, out)


def plot_scaling_panel(speedups: pd.DataFrame, out: Path, baseline: str, variable: str,
                       ylim: tuple[float, float] = (0.85, 2.8)) -> None:
    """The paper's small panel of `plot_scaling`: a quarter of the text width, four in a row on one y range.

    Always the lower bound (`at_least`: answers that never arrive count at the timeout), as in the paper's
    workload figures; it equals the speedup wherever the baseline completes every instance. No legend: the
    row shares one, from `plot_scaling_legend`. Shares are written in percent on the axis label, not per tick,
    so the ticks fit.
    """
    shown = speedups[speedups["milestone"].isin(SCALING_MILESTONES)]
    shown = shown.assign(speedup=shown["at_least"], ci_low=shown["at_least_low"], ci_high=shown["at_least_high"])
    values = sorted(shown["point"].unique())
    with plt.rc_context({**headline_rc(), "xtick.labelsize": 6.3, "ytick.labelsize": 6.3, "axes.labelsize": 7}):
        fig, ax = plt.subplots(figsize=(TEXT_IN / 4, 1.45))
        for offset, milestone in zip((0.93, 1.0, 1.075), SCALING_MILESTONES):
            frame = shown[shown["milestone"] == milestone]
            color, dash = MILESTONE_STYLE[milestone]
            x = frame["point"] + (offset - 1) * 0.4 if SHARE_AXIS else frame["point"] * offset
            ax.vlines(x, frame["ci_low"], frame["ci_high"], color=color, linewidth=0.8, alpha=0.8, zorder=2)
            ax.plot(x, frame["speedup"], color=color, linestyle=dash, linewidth=1.3, marker="o", markersize=2.5,
                    zorder=3)
        ax.axhline(1, color=HEADLINE_MUTED, linewidth=0.6, linestyle=(0, (2, 2)), zorder=1)
        _ratio_y_axis(ax, *ylim)
        _point_axis(ax, values, f"{variable} (%)" if SHARE_AXIS else variable)
        if SHARE_AXIS:
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v * 100:.0f}"))
        ax.set_ylabel(f"Speedup over\n{baseline}", labelpad=2)
        ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
        ax.set_axisbelow(True)
        ax.spines["left"].set_visible(True)
        ax.tick_params(axis="y", length=2.5)
        fig.tight_layout(pad=0.25)
        save_figure(fig, out)


def plot_scaling_legend(out: Path) -> None:
    """The milestones' line styles as one row, a text width wide, to set above a row of `plot_scaling_panel`."""
    with plt.rc_context(headline_rc()):
        fig = plt.figure(figsize=(TEXT_IN, 0.18))
        fig.legend(handles=[Line2D([], [], color=MILESTONE_STYLE[m][0], linestyle=MILESTONE_STYLE[m][1],
                                   linewidth=1.5, label=MILESTONE_LABELS.get(m, m)) for m in SCALING_MILESTONES],
                   loc="center", ncol=len(SCALING_MILESTONES), frameon=False, handlelength=3.6,
                   columnspacing=2.5, borderaxespad=0)
        save_figure(fig, out)


def plot_scaling_classes(classified: pd.DataFrame, out: Path, baseline: str, hero: str, variable: str,
                         threshold: float = THRESHOLD) -> None:
    """Per point, the share of instances in each class: one 100% bar per point, slower to faster."""
    values = sorted(classified["point"].unique())
    present = [label for label in CLASSES if (classified["class"] == label).any()]
    with plt.rc_context(headline_rc()):
        fig, ax = plt.subplots(figsize=(COLUMN_IN, 0.75 + 0.27 * len(values)))
        for row, value in enumerate(values):
            frame = classified[classified["point"] == value]
            left = 0.0
            for label in present:
                count = int((frame["class"] == label).sum())
                share = count / len(frame)
                ax.barh(row, share, left=left, height=0.7, color=CLASS_COLORS[label], edgecolor="white",
                        linewidth=0.8, label=label if row == 0 else None)
                if share >= 0.07:
                    ink = "white" if label in ("slower", "faster") else "#222222"
                    ax.text(left + share / 2, row, str(count), ha="center", va="center", fontsize=6.3, color=ink)
                left += share
        ax.set_yticks(range(len(values)), [f"{point_label(v)}  (n = {(classified['point'] == v).sum()})"
                                           for v in values])
        ax.invert_yaxis()
        ax.set_ylabel(variable, labelpad=2)
        ax.set_xlim(0, 1)
        ax.xaxis.set_major_locator(FixedLocator([0, 0.25, 0.5, 0.75, 1]))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:.0%}"))
        ax.set_xlabel(f"Instances, {hero} against {baseline} (±{threshold:.0%})", labelpad=2)
        ax.tick_params(axis="y", length=0)
        fig.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=len(present), frameon=False,
                   handlelength=1.0, columnspacing=1.0, borderaxespad=0.0)
        fig.tight_layout(pad=0.25)
        save_figure(fig, out)


def plot_scaling_class_rates(classified: pd.DataFrame, out: Path, baseline: str, hero: str, variable: str,
                             threshold: float = THRESHOLD) -> None:
    """Per class, one column: along the sweep (a) both configurations' result arrival rates, (b) their ratio.

    Box plots as in `plot_class_rates`, every instance a dot (hollow: never completed the answer). Classes are
    set within each point, so a column holds different instances at every point. Undetermined instances are left out.
    """
    values = sorted(classified["point"].unique())
    present = [label for label in CLASSES[:3] if (classified["class"] == label).any()]
    base_color, conf_color = line_style(baseline, baseline)[0], line_style(hero, baseline, hero)[0]
    rates = np.concatenate([classified["baseline_rate"], classified["configuration_rate"]])
    shown = classified[classified["class"].isin(present)]
    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(2, len(present), figsize=(TEXT_IN, 4.1), sharey="row", squeeze=False)
        for col, label in enumerate(present):
            own = shown[shown["class"] == label]
            at = [own[own["point"] == v] for v in values]
            filled = [i for i, frame in enumerate(at) if len(frame)]

            ax = axes[0][col]
            groups, censored, positions, colors = [], [], [], []
            for i in filled:
                for offset, column, color in ((-0.2, "baseline", base_color), (0.2, "configuration", conf_color)):
                    groups.append(at[i][f"{column}_rate"].to_numpy())
                    censored.append(at[i][f"{column}_censored"].to_numpy())
                    positions.append(i + offset)
                    colors.append(color)
            draw_boxes(ax, groups, censored, positions, colors, width=0.34)
            log_y_axis(ax, rates, "")
            ax.set_title(f"({chr(ord('a') + col)}) {label.capitalize()}", loc="left", fontsize=7.5, pad=3)

            ax = axes[1][col]
            ax.axhspan(1 - threshold, 1 + threshold, color=CLASS_COLORS["no benefit"], alpha=0.18, linewidth=0,
                       zorder=0)
            ax.axhline(1, color=HEADLINE_MUTED, linewidth=0.6, zorder=1)
            draw_boxes(ax, [at[i]["rate_ratio"].to_numpy() for i in filled],
                       [(at[i]["kind"] != "exact").to_numpy() for i in filled], filled,
                       [CLASS_COLORS[label]] * len(filled), width=0.5)
            log_y_axis(ax, np.concatenate([shown["rate_ratio"], [1 - threshold, 1 + threshold]]), "×")
            ax.set_xticks(range(len(values)), [f"{point_label(v)}\nn = {len(frame)}" for v, frame in zip(values, at)])
            ax.set_xlabel(variable, labelpad=2)

        for ax in axes.flat:
            ax.set_xlim(-0.6, len(values) - 0.4)
            ax.tick_params(axis="x", length=0)
            ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
            ax.set_axisbelow(True)
            ax.spines["left"].set_visible(True)
        for ax in axes[0]:
            ax.set_xticks(range(len(values)), [point_label(v) for v in values])
        axes[0][0].set_ylabel("Result arrival rate (rows/s)", labelpad=3)
        axes[1][0].set_ylabel(f"Rate, relative to {baseline}", labelpad=3)
        fig.legend(handles=[Patch(facecolor=base_color, alpha=0.5, label=baseline),
                            Patch(facecolor=conf_color, alpha=0.5, label=hero),
                            Line2D([], [], linestyle="none", marker="o", markersize=3.5, markerfacecolor="white",
                                   markeredgecolor=HEADLINE_MUTED, label="never completed (bound)")],
                   loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, frameon=False, handlelength=1.2,
                   columnspacing=1.4, borderaxespad=0.0)
        fig.tight_layout(pad=0.25, w_pad=1.0, h_pad=1.2)
        save_figure(fig, out)


def plot_template_ratios(templates: pd.DataFrame, out: Path, baseline: str, variable: str, reference_point: float,
                         threshold: float = THRESHOLD) -> None:
    """Small multiples, one per template: its geometric mean rate ratio along the sweep, coloured by its class at
    `reference_point`, with the ±threshold band."""
    names = sorted(templates["template"].unique())
    values = sorted(templates["point"].unique())
    columns = 4
    rows = math.ceil(len(names) / columns)
    low = min(templates["rate_ratio"].min(), 1 - threshold) / 1.15
    high = max(templates["rate_ratio"].max(), 1 + threshold) * 1.15
    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(rows, columns, figsize=(TEXT_IN, 0.3 + 1.05 * rows), sharex=True, sharey=True,
                                 squeeze=False)
        for ax, name in zip(axes.flat, names):
            frame = templates[templates["template"] == name].sort_values("point")
            at_reference = frame.loc[frame["point"] == reference_point, "class"]
            color = CLASS_COLORS[at_reference.iloc[0] if len(at_reference) else "undetermined"]
            ax.axhspan(1 - threshold, 1 + threshold, color=CLASS_COLORS["no benefit"], alpha=0.18, linewidth=0,
                       zorder=0)
            ax.axhline(1, color=HEADLINE_MUTED, linewidth=0.5, zorder=1)
            ax.plot(frame["point"], frame["rate_ratio"], color=color, linewidth=1.4, marker="o", markersize=2.6,
                    zorder=3)
            ax.set_title(name, loc="left", fontsize=7, pad=2)
            ax.set_yscale("log")
            ax.set_ylim(low, high)
            _point_scale(ax, values, 1.4)
            ax.xaxis.set_major_locator(FixedLocator(values))
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: point_label(v)))
            ax.xaxis.set_minor_locator(NullLocator())
            ticks = [t for t in (0.25, 0.5, 1, 2, 4, 8) if low <= t <= high]
            ax.yaxis.set_major_locator(FixedLocator(ticks))
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}×"))
            ax.yaxis.set_minor_locator(NullLocator())
            ax.yaxis.set_minor_formatter(NullFormatter())
            ax.spines["left"].set_visible(True)
            ax.tick_params(labelsize=6, axis="both")
            ax.tick_params(axis="y", length=2)
        for ax in axes.flat[len(names):]:
            ax.set_visible(False)
        fig.supxlabel(variable, fontsize=7.5, y=0.01)
        fig.supylabel(f"Arrival rate, relative to {baseline}", fontsize=7.5, x=0.005)
        handles = [plt.Line2D([], [], color=CLASS_COLORS[label], linewidth=1.4, label=label)
                   for label in ("slower", "no benefit", "faster")]
        fig.legend(handles=handles, title=f"Class at {point_label(reference_point)}", title_fontsize=7,
                   loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=4, frameon=False, borderaxespad=0.0,
                   alignment="left")
        fig.tight_layout(pad=0.4, h_pad=0.6, w_pad=0.6)
        save_figure(fig, out)
