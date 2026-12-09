"""Query classes: is an instance slower, no different or faster than the baseline, by result arrival rate?

An execution's result arrival rate is the reference answer's size over the time from the query's start
to the row that completes it (the last result of a complete run). Rates are averaged over repetitions by
the geometric mean. As both configurations are measured against the same reference, an instance's rate
ratio (configuration / baseline) equals the paired speedup to the whole answer (see `paired_speedups`).

The numerator is the reference, not the rows a run delivered: a run that sends one row after 10 ms and
then stalls until the timeout would otherwise have a rate of 100 rows/s. A run that never completes the
answer (it timed out or missed rows) is censored at the timeout instead, so its rate is an upper bound.
A run that has the whole answer but does not terminate is not censored: its last result is when the
answer was complete.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator
import numpy as np
import pandas as pd

from .headline import (COLUMN_IN, HEADLINE_MUTED, HEADLINE_RULE, TEXT_IN, Configuration, censoring_kind, draw_boxes,
                       geomean, headline_rc, instance_milestones, line_style, log_y_axis, save_figure)

THRESHOLD = 0.1
CLASSES = ("slower", "no benefit", "faster", "undetermined")
# Diverging: two poles and a grey midpoint (validated for colour-vision deficiency); undetermined is quieter still
CLASS_COLORS = {"slower": "#c8372d", "no benefit": "#9a9a9a", "faster": "#1449c2", "undetermined": "#d4d4d4"}


def classify(ratio: float, kind: str, threshold: float = THRESHOLD) -> str:
    """The class of one instance from its rate ratio, using a bound only where it settles the class.

    @param kind  `censoring_kind`'s value: a lower bound can only prove faster, an upper bound only slower.
    @return One of CLASSES.
    """
    if kind == "exact":
        return "slower" if ratio < 1 - threshold else "faster" if ratio > 1 + threshold else "no benefit"
    if kind == "lower bound" and ratio > 1 + threshold:
        return "faster"
    if kind == "upper bound" and ratio < 1 - threshold:
        return "slower"
    return "undetermined"


def classify_instances(baseline: Configuration, config: Configuration, timeout_ms: float,
                       threshold: float = THRESHOLD) -> pd.DataFrame:
    """Per instance, both configurations' result arrival rates (rows/s), their ratio and the class.

    @return One row per instance both configurations ran, with `kind` saying whether the ratio is exact or a bound.
    """
    base, conf = instance_milestones(baseline, timeout_ms), instance_milestones(config, timeout_ms)
    shared = base.index.intersection(conf.index)
    base, conf = base.loc[shared], conf.loc[shared]
    reference = config.executions.groupby("instance")["reference_rows"].first().reindex(shared)
    kind = censoring_kind(base["censored_1.0"], conf["censored_1.0"])
    ratio = base[1.0] / conf[1.0]
    return pd.DataFrame({
        "configuration": config.name, "instance": shared, "template": base["template"].to_numpy(),
        "reference_rows": reference.to_numpy(),
        "baseline_s": base[1.0].to_numpy() / 1000, "configuration_s": conf[1.0].to_numpy() / 1000,
        "baseline_rate": reference.to_numpy() / base[1.0].to_numpy() * 1000,
        "configuration_rate": reference.to_numpy() / conf[1.0].to_numpy() * 1000,
        "baseline_censored": base["censored_1.0"].to_numpy(), "configuration_censored": conf["censored_1.0"].to_numpy(),
        "rate_ratio": ratio.to_numpy(), "kind": kind,
        "class": [classify(r, k, threshold) for r, k in zip(ratio, kind)],
    })


def class_summary(classified: pd.DataFrame) -> pd.DataFrame:
    """Per configuration and class: instance count and share, templates, and the rate ratio's spread.

    @return Geometric means include bounded ratios; `bounded` counts them.
    """
    rows = []
    for name, own in classified.groupby("configuration", sort=False):
        for label in CLASSES:
            frame = own[own["class"] == label]
            if frame.empty:
                continue
            rows.append({
                "configuration": name, "class": label, "instances": len(frame), "share": len(frame) / len(own),
                "templates": frame["template"].nunique(), "bounded": int((frame["kind"] != "exact").sum()),
                "geomean_ratio": geomean(frame["rate_ratio"]), "median_ratio": float(frame["rate_ratio"].median()),
                "min_ratio": float(frame["rate_ratio"].min()), "max_ratio": float(frame["rate_ratio"].max()),
                "baseline_rate": geomean(frame["baseline_rate"]),
                "configuration_rate": geomean(frame["configuration_rate"]),
            })
    return pd.DataFrame(rows)


def plot_class_rates(classified: pd.DataFrame, config: str, baseline: str, rates_out: Path, ratio_out: Path,
                     threshold: float = THRESHOLD) -> None:
    """Box plots per class, as two separate figures: both configurations' result arrival rates
    (`rates_out`) and the rate ratio (`ratio_out`).

    Every instance is a dot over its box; hollow dots are bounds (the answer was never completed).
    Whiskers span the lowest to highest instance.
    """
    rows = classified[classified["configuration"] == config]
    present = [label for label in CLASSES if (rows["class"] == label).any()]
    base_color = line_style(baseline, baseline)[0]
    conf_color = line_style(config, baseline, config)[0]
    by_class = [rows[rows["class"] == label] for label in present]
    tick_labels = [f"{label.capitalize()}\nn = {len(frame)}" for label, frame in zip(present, by_class)]

    def finish(fig, ax, out: Path) -> None:
        ax.set_xlim(-0.6, len(present) - 0.4)
        ax.set_xticks(range(len(present)), tick_labels)
        ax.tick_params(axis="x", length=0)
        ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
        ax.set_axisbelow(True)
        ax.spines["left"].set_visible(True)
        fig.tight_layout(pad=0.25)
        save_figure(fig, out)

    with plt.rc_context(headline_rc()):
        fig, ax = plt.subplots(figsize=(COLUMN_IN, 2.4))
        groups, censored, positions, colors = [], [], [], []
        for index, frame in enumerate(by_class):
            for offset, column, color in ((-0.2, "baseline", base_color), (0.2, "configuration", conf_color)):
                groups.append(frame[f"{column}_rate"].to_numpy())
                censored.append(frame[f"{column}_censored"].to_numpy())
                positions.append(index + offset)
                colors.append(color)
        draw_boxes(ax, groups, censored, positions, colors, width=0.34)
        log_y_axis(ax, np.concatenate(groups), "")
        ax.set_ylabel("Result arrival rate (rows/s)", labelpad=3)
        ax.legend(handles=[Patch(facecolor=conf_color, alpha=0.5, label=config),
                           Patch(facecolor=base_color, alpha=0.5, label=baseline),
                           Line2D([], [], linestyle="none", marker="o", markersize=3.5, markerfacecolor="white",
                                  markeredgecolor=HEADLINE_MUTED, label="never complete (upper bound)")],
                  loc="lower left", bbox_to_anchor=(-0.02, 1.02), ncol=2, frameon=False, handlelength=1.2,
                  columnspacing=1.2, borderaxespad=0.0)
        finish(fig, ax, rates_out)

        fig, ax = plt.subplots(figsize=(COLUMN_IN, 1.55))  # 2.2 until 2026-12-09: shorter for the paper's 2x2 figure
        ax.axhspan(1 - threshold, 1 + threshold, color=CLASS_COLORS["no benefit"], alpha=0.18, linewidth=0, zorder=0)
        ax.axhline(1, color=HEADLINE_MUTED, linewidth=0.6, zorder=1)
        ratios = [frame["rate_ratio"].to_numpy() for frame in by_class]
        draw_boxes(ax, ratios, [(frame["kind"] != "exact").to_numpy() for frame in by_class], list(range(len(present))),
                   [CLASS_COLORS[label] for label in present], width=0.5)
        log_y_axis(ax, np.concatenate([*ratios, [1 - threshold, 1 + threshold]]), "×")
        ax.set_ylabel(f"Speedup over\n{baseline}", labelpad=3)  # the rate ratio is the speedup to the whole answer
        ax.legend(handles=[Patch(facecolor=CLASS_COLORS["no benefit"], alpha=0.35,
                                 label=f"no benefit: within ±{threshold:.0%}"),
                           Line2D([], [], linestyle="none", marker="o", markersize=3.5, markerfacecolor="white",
                                  markeredgecolor=HEADLINE_MUTED, label="bound (answer never completed)")],
                  loc="lower left", bbox_to_anchor=(-0.02, 1.02), ncol=2, frameon=False, handlelength=1.2,
                  columnspacing=1.2, borderaxespad=0.0)
        finish(fig, ax, ratio_out)


def plot_class_by_template(classified: pd.DataFrame, out: Path) -> None:
    """Per configuration, how many instances of each template fall in each class (stacked bars)."""
    names = list(classified["configuration"].unique())
    templates = sorted(classified["template"].unique())
    present = [label for label in CLASSES if (classified["class"] == label).any()]
    counts = classified.groupby(["configuration", "template", "class"]).size()
    width = COLUMN_IN if len(names) == 1 else TEXT_IN
    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(1, len(names), figsize=(width, 0.55 + 0.15 * len(templates)), sharey=True,
                                 squeeze=False)
        for ax, name in zip(axes[0], names):
            left = np.zeros(len(templates))
            for label in present:
                values = np.array([counts.get((name, t, label), 0) for t in templates], float)
                ax.barh(range(len(templates)), values, left=left, color=CLASS_COLORS[label], height=0.72,
                        edgecolor="white", linewidth=0.8, label=label)
                left += values
            ax.set_title(name, loc="left", fontsize=7.5, pad=3)
            ax.set_xlabel("Instances", labelpad=2)
            ax.xaxis.set_major_locator(FixedLocator(range(0, int(left.max()) + 1)))
            ax.invert_yaxis()
        axes[0][0].set_yticks(range(len(templates)), templates)
        axes[0][0].tick_params(axis="y", length=0)
        fig.legend(*axes[0][0].get_legend_handles_labels(), loc="lower center", bbox_to_anchor=(0.5, 1.0),
                   ncol=len(present), frameon=False, handlelength=1.2, borderaxespad=0.0)
        fig.tight_layout(pad=0.25, w_pad=1.0)
        save_figure(fig, out)
