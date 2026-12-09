"""Headline figures: result arrival over the whole workload, against a baseline configuration.

Two figures, built from one jbr output file per configuration: FedShop's `query-executions.csv`
(with the reference answer's size per instance) or SolidBench's `query-results-raw*.json`, which
has no reference answer; there the reference is the row count most configurations agree on
(see `fill_reference_rows`).

- `arrival`  the normalized arrival curve. For every instance, time is divided by the
  time the baseline needs for that instance (median over its replications), so every
  instance has the same yardstick and long queries do not dominate; the y-axis is the
  share of the reference answer delivered. This rescales time, it is not a ratio: the
  baseline's own curve shows when within its run its rows arrive, and 1x is when it ends.
  Per configuration: the median over replications gives one curve per instance, and the
  figure draws the median over instances with the 25th-75th percentile band.
- `milestones` per instance, the time the baseline needs to reach a milestone (first
  row, half the answer, the whole answer) against the time other configurations need,
  log-log with the diagonal. Points below it are faster than the baseline.

Shares count rows as they arrive, capped at the reference answer's size, so an
instance that returns duplicates cannot exceed 1 and one that misses rows ends below 1.
Instances whose reference answer is empty have no arrival curve and are left out
(listed in the summary).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import patheffects
from matplotlib.transforms import Bbox
from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter, NullLocator
import numpy as np
import pandas as pd

from .config import THEMES, series_dash

# The normalized time axis: from 1/1000 to 2x the baseline's time, log-spaced. The figure trims
# the empty start (see `plot_arrival`), so the grid can be wide enough for any baseline.
GRID = np.logspace(-3, math.log10(2), 600)
TICKS = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 1, 1.5, 2]
MILESTONES = (("first", "First row"), ("half", "Half the answer"), ("last", "Whole answer"))

# Colour and dash slot per configuration, fixed whichever configurations or baseline a figure
# shows: a configuration keeps its colour across every figure of the paper.
SLOTS = {
    "pattern-only": 0,
    "derived full": 1,
    "composite-sources": 2,
    "final configuration": 2,  # the old name of composite-sources (renamed 2026-12-09), for older commands
    "traversal only": 3,
    "traversal-only": 3,  # the paper's spelling (2026-12-09); same slot as "traversal only"
    "traversal only, default join": 4,
    "FedX": 5,
}


# FedShop's server components: CSS and the SPARQL endpoints, each pinned to its own cores
FEDSHOP_SERVERS = ("css", "knownEndpoints", "discoveredEndpoints")


@dataclass(frozen=True)
class Configuration:
    """One configuration's executions and how the figures name and draw it."""
    name: str
    executions: pd.DataFrame

    @property
    def slot(self) -> int:
        """Categorical slot (colour and dash) of this configuration."""
        if self.name not in SLOTS:
            raise ValueError(f"no colour for configuration {self.name!r}: name it as in SLOTS ({', '.join(SLOTS)})")
        return SLOTS[self.name]


def load_executions(path: Path) -> pd.DataFrame:
    """One row per measured execution: instance, total time and sorted arrival times (ms).

    A `.json` file is jbr's raw SolidBench output: it has no reference answer, so
    `reference_rows` is -1 until `fill_reference_rows` sets it.
    """
    if path.suffix == ".json":
        df = pd.DataFrame(json.loads(path.read_text()))
        df["id"] = df["id"].astype(str)
        df["instance"] = df["name"] + "#" + df["id"]
        df["time_ms"] = pd.to_numeric(df["time"], errors="coerce")
        df["delivered"] = pd.to_numeric(df["results"], errors="coerce").fillna(0).astype(int)
        df["reference_rows"] = -1
        df["arrivals"] = df["timestamps"].apply(lambda ts: sorted(float(t) for t in ts or []))
        # CPU time of the servers and of the engine, ms. SolidBench: the Solid server and the engine (jbr's
        # "endpoint"); FedShop: CSS plus the SPARQL endpoints, and the engine (its proxy only measures, so is left out).
        # FedShop also records each component's peak, its highest CPU use over one 50 ms sample (100 = one core):
        # `server_peak_cores` sums them, an upper bound of the servers' combined peak as they need not peak together
        df["server_peak_cores"] = math.nan
        # HTTP requests the engine sent (jbr records a count; a list of requests is counted)
        df["http_requests"] = df["httpRequests"].apply(lambda r: len(r) if isinstance(r, list) else r) \
            if "httpRequests" in df else math.nan
        df["http_requests"] = pd.to_numeric(df["http_requests"], errors="coerce")
        if "engineCpuSeconds" in df:
            number = lambda column: pd.to_numeric(df[column], errors="coerce")
            df["client_cpu_ms"] = number("engineCpuSeconds") * 1000
            df["server_cpu_ms"] = sum(number(f"{server}CpuSeconds") for server in FEDSHOP_SERVERS) * 1000
            df["server_peak_cores"] = sum(number(f"{server}CpuMax") for server in FEDSHOP_SERVERS) / 100
        else:
            for column, raw in (("server_cpu_ms", "serverCpuTime"), ("client_cpu_ms", "endpointCpuTime")):
                df[column] = pd.to_numeric(df[raw], errors="coerce") if raw in df else math.nan
        return df[["name", "id", "instance", "time_ms", "reference_rows", "arrivals", "delivered",
                   "server_cpu_ms", "client_cpu_ms", "server_peak_cores", "http_requests"]]
    df = pd.read_csv(path, sep=";", dtype={"id": str}, keep_default_na=False)
    df["instance"] = df["name"] + "#" + df["id"]
    df["time_ms"] = pd.to_numeric(df["time"], errors="coerce")
    df["reference_rows"] = pd.to_numeric(df["referenceRows"], errors="coerce").fillna(0).astype(int)
    df["arrivals"] = df["timestamps"].apply(
        lambda s: sorted(float(t) for t in str(s).split()) if str(s).strip() else [])
    return df[["name", "id", "instance", "time_ms", "reference_rows", "arrivals"]]


def load_configurations(specs: list[str]) -> list[Configuration]:
    """Configurations from `NAME=PATH` specs, with reference answers filled in where the input has none."""
    configs = []
    for spec in specs:
        name, _, path = spec.partition("=")
        configs.append(Configuration(name, load_executions(Path(path))))
    return fill_reference_rows(configs)


def fill_reference_rows(configs: list[Configuration]) -> list[Configuration]:
    """Give executions without a reference answer one: the row count most configurations agree on.

    Per configuration and instance the median delivered count over replications; the reference
    is the most common of those (the largest on a tie). A configuration that returns duplicates
    or misses rows is outvoted, so its share is capped or ends below 1 as with a real reference.
    """
    if all((c.executions["reference_rows"] >= 0).all() for c in configs):
        return configs
    medians = pd.concat({c.name: c.executions.groupby("instance")["delivered"].median().round()
                         for c in configs}, axis=1)
    reference = medians.apply(lambda row: max(row.dropna().value_counts().pipe(
        lambda counts: counts[counts == counts.max()].index)), axis=1).astype(int)
    filled = []
    for config in configs:
        executions = config.executions.copy()
        missing = executions["reference_rows"] < 0
        executions.loc[missing, "reference_rows"] = executions.loc[missing, "instance"].map(reference)
        filled.append(Configuration(config.name, executions))
    return filled


def _share(arrivals: list[float], reference_rows: int, times: np.ndarray) -> np.ndarray:
    """Share of the reference answer delivered by each of `times` (ms), capped at 1."""
    counts = np.searchsorted(np.asarray(arrivals), times, side="right")
    return np.minimum(counts / reference_rows, 1.0)


def _milestone_ms(arrivals: list[float], reference_rows: int, which: str) -> float:
    """When a milestone was reached in one execution (ms), NaN if it never was."""
    needed = {"first": 1, "half": math.ceil(reference_rows / 2), "last": reference_rows}[which]
    return arrivals[needed - 1] if len(arrivals) >= needed else math.nan


def baseline_times(baseline: pd.DataFrame) -> pd.Series:
    """Pattern-only's time per instance: the median total time over its replications (ms)."""
    return baseline.groupby("instance")["time_ms"].median()


def arrival_curves(config: Configuration, baseline_ms: pd.Series, grid: np.ndarray = GRID) -> pd.DataFrame:
    """Per instance, the median share over replications at every point of `grid` (times `baseline_ms`)."""
    curves = {}
    for instance, runs in config.executions.groupby("instance"):
        reference = int(runs["reference_rows"].iloc[0])
        if reference == 0 or instance not in baseline_ms.index:
            continue
        times = grid * baseline_ms[instance]
        shares = np.vstack([_share(a, reference, times) for a in runs["arrivals"]])
        curves[instance] = np.median(shares, axis=0)
    return pd.DataFrame(curves, index=grid)


def repetition_curves(config: Configuration, baseline_ms: pd.Series) -> np.ndarray:
    """One workload curve per repetition (repetitions x GRID): the median share over instances.

    Repetition k of an instance is its k-th execution in the file, so curve k is the k-th pass
    over the workload. The spread of these curves is the run-to-run noise of the median line.
    """
    shares: dict[int, list[np.ndarray]] = {}
    for instance, runs in config.executions.groupby("instance", sort=False):
        reference = int(runs["reference_rows"].iloc[0])
        if reference == 0 or instance not in baseline_ms.index:
            continue
        times = GRID * baseline_ms[instance]
        for k, arrivals in enumerate(runs["arrivals"]):
            shares.setdefault(k, []).append(_share(arrivals, reference, times))
    complete = [k for k, rows in shares.items() if len(rows) == max(len(r) for r in shares.values())]
    return np.stack([np.median(np.vstack(shares[k]), axis=0) for k in sorted(complete)])


def milestone_times(config: Configuration) -> pd.DataFrame:
    """Per instance and milestone, the median time over replications (s).

    NaN when the milestone was reached in fewer than half the replications, so a
    configuration that usually misses rows does not get a time from its lucky runs.
    """
    rows = []
    for instance, runs in config.executions.groupby("instance"):
        reference = int(runs["reference_rows"].iloc[0])
        if reference == 0:
            continue
        row = {"instance": instance, "template": runs["name"].iloc[0]}
        for which, _ in MILESTONES:
            values = np.array([_milestone_ms(a, reference, which) for a in runs["arrivals"]])
            reached = values[~np.isnan(values)]
            row[which] = np.median(reached) / 1000 if len(reached) * 2 >= len(values) else math.nan
        rows.append(row)
    return pd.DataFrame(rows).set_index("instance")


def crossing(x: np.ndarray, y: np.ndarray, level: float) -> float:
    """The first x at which a non-decreasing curve reaches `level`, NaN if it never does."""
    above = np.nonzero(y >= level)[0]
    return float(x[above[0]]) if len(above) else math.nan


def summarize(configs: list[Configuration], curves: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Headline numbers per configuration, read off the median curve.

    `time_to_X` is the normalized time at which the median instance has X of its answer;
    `area` is the mean share over log-time from 0.01x up to the baseline's time (1.0 = everything
    at once, a diefficiency-style summary of continuous delivery).
    """
    rows = []
    inside = (GRID >= 0.01) & (GRID <= 1.0)
    for config in configs:
        median = curves[config.name].median(axis=1).to_numpy()
        rows.append({
            "configuration": config.name,
            "instances": curves[config.name].shape[1],
            "time_to_10%": crossing(GRID, median, 0.1),
            "time_to_50%": crossing(GRID, median, 0.5),
            "time_to_90%": crossing(GRID, median, 0.9),
            "time_to_100%": crossing(GRID, median, 1.0),
            "share_at_baseline_time": float(np.interp(1.0, GRID, median)),
            "area": float(np.trapezoid(median[inside], np.log10(GRID[inside])) / np.log10(GRID[inside][-1] / GRID[0])),
        })
    return pd.DataFrame(rows)


# ---- Paired speedups ---------------------------------------------------------------------------
# The gains to quote. The median curve's crossings are not speedups: where the median curve
# reaches a level is the median over instances of the time to that level, taken per configuration,
# so their ratio compares the middle instance of one configuration with the middle instance of
# another, usually a different instance. When a configuration speeds up only part of the workload,
# the times split into an early and a late group, and the ratio jumps to the gap between the groups
# as soon as the middle instance changes group (FedShop, final configuration against pattern-only:
# 2.5x to the first 10% from the curves, 1.37x paired; the 25 instances it speeds up get there
# 3x sooner, the other 53 0.96x). Paired: per instance, the geometric mean over repetitions of
# the time to the milestone, the ratio baseline / configuration, then the geometric mean over
# instances, so a 2x gain and a 2x loss cancel and long queries weigh no more than short ones.
# Repetitions are not paired one to one (repetition k of two configurations has nothing in common);
# the ratio of the per-instance geometric means equals the geometric mean over every pairing.
PAIRED_MILESTONES = (("first", "first result"), (0.1, "first 10%"), (0.5, "half the answer"),
                     (1.0, "whole answer"), ("end", "query end"))


def _time_to(arrivals: list[float], reference_rows: int, level) -> float:
    """When one execution reached a milestone (ms): the first result or a share of the reference answer."""
    needed = 1 if level == "first" else max(1, math.ceil(level * reference_rows))
    return arrivals[needed - 1] if len(arrivals) >= needed else math.nan


def instance_milestones(config: Configuration, timeout_ms: float) -> pd.DataFrame:
    """Per instance and milestone, the geometric mean time over repetitions (ms) and whether it is censored.

    A repetition that never reached a milestone (it timed out or missed rows), or that ran into the
    timeout for `end`, counts at `timeout_ms`, and the instance's time is then marked censored: it is a
    lower bound, not a time.
    """
    rows = {}
    for instance, runs in config.executions.groupby("instance"):
        reference = int(runs["reference_rows"].iloc[0])
        if reference <= 0:
            continue
        row = {"template": runs["name"].iloc[0]}
        for level, _ in PAIRED_MILESTONES:
            if level == "end":
                values = runs["time_ms"].to_numpy(float)
                censored = values >= 0.99 * timeout_ms
            else:
                values = np.array([_time_to(a, reference, level) for a in runs["arrivals"]], float)
                censored = np.isnan(values)
            values = np.where(censored, timeout_ms, np.maximum(values, 1.0))
            row[level] = float(np.exp(np.log(values).mean()))
            row[f"censored_{level}"] = bool(censored.any())
        rows[instance] = row
    return pd.DataFrame.from_dict(rows, orient="index")


def censoring_kind(baseline_censored: pd.Series, config_censored: pd.Series) -> np.ndarray:
    """What a per-instance speedup is: exact, a lower bound (only the baseline censored), an upper bound or censored."""
    return np.select([~baseline_censored & ~config_censored, baseline_censored & ~config_censored,
                      ~baseline_censored & config_censored], ["exact", "lower bound", "upper bound"], "censored")


def paired_speedups(baseline: Configuration, config: Configuration, timeout_ms: float,
                    resamples: int = 2000, seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per milestone, the geometric mean over instances of baseline time / configuration time.

    `speedup` and its 95% interval (`ci_low`, `ci_high`; bootstrap over instances) use the instances
    where both reached the milestone in every repetition. `at_least` also counts the instances where
    only the baseline did not, at the timeout: their speedup is a lower bound, and so is this mean
    (`at_least_low`, `at_least_high`: its 95% interval, bootstrap over those instances).
    `excluded_config` counts instances the configuration did not reach but the baseline did, which
    neither number includes. Returns (summary, per-instance speedups).
    """
    rng = np.random.default_rng(seed)
    bound_rng = np.random.default_rng(seed + 1)  # its own stream: the intervals of `speedup` stay as they were
    base, conf = instance_milestones(baseline, timeout_ms), instance_milestones(config, timeout_ms)
    shared = base.index.intersection(conf.index)
    base, conf = base.loc[shared], conf.loc[shared]
    rows, per_instance = [], []
    for level, label in PAIRED_MILESTONES:
        ratio = base[level] / conf[level]
        both = ~base[f"censored_{level}"] & ~conf[f"censored_{level}"]
        only_base = base[f"censored_{level}"] & ~conf[f"censored_{level}"]
        only_conf = ~base[f"censored_{level}"] & conf[f"censored_{level}"]
        logs = np.log(ratio[both].to_numpy())
        if len(logs) == 0:
            continue
        means = np.exp(rng.choice(logs, (resamples, len(logs))).mean(axis=1))
        bound_logs = np.log(ratio[both | only_base].to_numpy())
        bound_means = np.exp(bound_rng.choice(bound_logs, (resamples, len(bound_logs))).mean(axis=1))
        best = ratio[both].idxmax()
        rows.append({
            "configuration": config.name, "milestone": label, "instances": int(both.sum()),
            "speedup": float(np.exp(logs.mean())),
            "ci_low": float(np.percentile(means, 2.5)), "ci_high": float(np.percentile(means, 97.5)),
            "faster": int((ratio[both] > 1).sum()), "slower": int((ratio[both] < 1).sum()),
            "median": float(ratio[both].median()),
            "up_to": float(ratio[best]), "up_to_instance": best,
            "at_least": float(np.exp(bound_logs.mean())),
            "at_least_low": float(np.percentile(bound_means, 2.5)),
            "at_least_high": float(np.percentile(bound_means, 97.5)),
            "censored_baseline": int(only_base.sum()), "excluded_config": int(only_conf.sum()),
        })
        per_instance.append(pd.DataFrame({
            "configuration": config.name, "milestone": label, "instance": shared, "template": base["template"],
            "baseline_ms": base[level], "configuration_ms": conf[level], "speedup": ratio,
            "kind": censoring_kind(base[f"censored_{level}"], conf[f"censored_{level}"]),
        }))
    return pd.DataFrame(rows), pd.concat(per_instance, ignore_index=True)


LEVELS = np.linspace(0.0, 1.0, 401)  # shares of the answer; 0 stands for the first result


def _level_times(arrivals: list[float], reference_rows: int) -> np.ndarray:
    """When one execution reached each of LEVELS (ms), NaN where it never did."""
    needed = np.maximum(1, np.ceil(LEVELS * reference_rows - 1e-9)).astype(int)
    times = np.full(len(LEVELS), np.nan)
    reached = needed <= len(arrivals)
    times[reached] = np.asarray(arrivals, float)[needed[reached] - 1]
    return times


def workload_arrival(config: Configuration, scale_ms: pd.Series, timeout_ms: float) -> tuple[np.ndarray, np.ndarray]:
    """The workload's arrival curve, aggregated along time: per level of LEVELS, the geometric mean over
    instances of the normalized time to that level. Returns (that curve, one curve per repetition).

    Per instance, the time to a level is the geometric mean over repetitions, divided by `scale_ms`
    (the baseline's geometric-mean total time for that instance). Unlike the median over instances
    of the share delivered at each time, the horizontal gap between two of these curves is a paired
    speedup: at every level, baseline curve / configuration curve = the geometric mean over instances
    of each instance's baseline time / configuration time, as the scale cancels out. A level an
    execution never reached counts at `timeout_ms`, a lower bound.
    """
    per_instance, per_repetition = [], {}
    for instance, runs in config.executions.groupby("instance", sort=False):
        reference = int(runs["reference_rows"].iloc[0])
        if reference <= 0 or instance not in scale_ms.index:
            continue
        times = np.vstack([_level_times(a, reference) for a in runs["arrivals"]])
        times = np.log(np.maximum(np.where(np.isnan(times), timeout_ms, times), 1.0) / scale_ms[instance])
        per_instance.append(times.mean(axis=0))
        for k, row in enumerate(times):
            per_repetition.setdefault(k, []).append(row)
    complete = [k for k, rows in per_repetition.items() if len(rows) == len(per_instance)]
    return (np.exp(np.mean(per_instance, axis=0)),
            np.vstack([np.exp(np.mean(per_repetition[k], axis=0)) for k in sorted(complete)]))


def level_curve_on_grid(times: np.ndarray) -> np.ndarray:
    """A curve of time per level as the share delivered at every point of GRID (0 before the first result)."""
    reached = np.searchsorted(times, GRID, side="right")  # levels whose time is at or before each point
    return np.where(reached > 0, LEVELS[np.maximum(reached - 1, 0)], 0.0)


def baseline_scale(baseline: Configuration) -> pd.Series:
    """The baseline's total time per instance: the geometric mean over its repetitions (ms)."""
    return baseline.executions.groupby("instance")["time_ms"].apply(lambda t: float(np.exp(np.log(t).mean())))


def plot_speedups(per_instance: pd.DataFrame, summary: pd.DataFrame, out: Path, baseline: str, config: str) -> None:
    """Per-instance speedups against the baseline, sorted, one line per milestone (log scale).

    Paired by construction: every point is one instance against itself. Shows where the gain is,
    how many instances get slower, and the geometric mean the text quotes.
    """
    shown = [("first result", "#1449c2", "solid"), ("half the answer", "#6d97df", (0, (4.5, 1.6))),
             ("whole answer", "#2b2b2b", (0, (1.2, 1.4)))]
    with plt.rc_context(headline_rc()):
        fig, ax = plt.subplots(figsize=(COLUMN_IN, 2.15))
        ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
        ax.set_axisbelow(True)
        ax.axhline(1.0, color=HEADLINE_INK, linewidth=0.7, zorder=3)
        values = []
        for label, color, dash in shown:
            rows = per_instance[(per_instance["configuration"] == config) & (per_instance["milestone"] == label)
                                & (per_instance["kind"] == "exact")]
            if rows.empty:
                continue
            speedups = np.sort(rows["speedup"].to_numpy())[::-1]
            values.append(speedups)
            x = (np.arange(len(speedups)) + 0.5) / len(speedups)
            mean = summary.loc[(summary["configuration"] == config) & (summary["milestone"] == label), "speedup"].iloc[0]
            ax.step(x, speedups, where="mid", color=color, linestyle=dash, linewidth=1.4,
                    label=f"{label}: {mean:.2f}× (geo. mean)")
        top = max(float(v.max()) for v in values)
        bottom = min(float(v.min()) for v in values)
        ax.set_yscale("log")
        ax.set_ylim(min(0.5, bottom / 1.15), max(2.0, top * 1.15))
        ax.set_xlim(0, 1)
        ticks = [t for t in (0.25, 0.5, 1, 2, 4, 8, 16, 32) if ax.get_ylim()[0] <= t <= ax.get_ylim()[1]]
        ax.yaxis.set_major_locator(FixedLocator(ticks))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}×"))
        ax.yaxis.set_minor_formatter(NullFormatter())
        ax.xaxis.set_major_locator(FixedLocator([0, 0.25, 0.5, 0.75, 1.0]))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v * 100:g}%"))
        ax.set_xlabel("Query instances, by speedup", labelpad=3)
        ax.set_ylabel(f"Sooner than {baseline}", labelpad=3)
        legend = ax.legend(loc="lower left", bbox_to_anchor=(-0.02, 1.02), frameon=False, ncol=1,
                           handlelength=2.8, labelspacing=0.3, borderaxespad=0.0)
        legend.set_title(f"{config}, per instance", prop={"weight": "semibold", "size": 7})
        legend._legend_box.align = "left"
        fig.tight_layout(pad=0.25)
        save_figure(fig, out)


# ---- Paper style -------------------------------------------------------------------------------
# Sized and set for the ACM two-column layout VLDB and SIGMOD use (sigconf): 3.33 in column,
# 7.0 in text width, Libertine-family serif at the caption's size. Fonts are embedded as
# TrueType (pdf.fonttype 42): ACM and VLDB reject the Type 3 fonts matplotlib writes otherwise.
COLUMN_IN, TEXT_IN = 3.33, 7.0
INK, MUTED, GRIDLINE = "#1a1a1a", "#6b6b6b", "#dcdcdc"
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]  # per slot, so shape carries identity in print


def _register_fonts() -> str:
    """Make Libertinus Serif (the ACM template's face) available; fall back to any serif."""
    from matplotlib import font_manager
    for folder in (Path.home() / ".local/share/fonts", Path("/usr/share/fonts")):
        for path in folder.rglob("LibertinusSerif-*.[ot]tf") if folder.exists() else []:
            font_manager.fontManager.addfont(str(path))
    names = {f.name for f in font_manager.fontManager.ttflist}
    return "Libertinus Serif" if "Libertinus Serif" in names else "serif"


PAPER_RC = {
    "font.family": _register_fonts(),
    "font.size": 8, "axes.labelsize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
    "axes.titlesize": 8, "mathtext.fontset": "stix",
    "pdf.fonttype": 42, "ps.fonttype": 42,
    "axes.linewidth": 0.6, "axes.edgecolor": INK, "axes.labelcolor": INK, "text.color": INK,
    "xtick.color": INK, "ytick.color": INK,
    "xtick.direction": "in", "ytick.direction": "in", "xtick.top": True, "ytick.right": True,
    "xtick.major.size": 3, "ytick.major.size": 3, "xtick.minor.size": 1.5, "ytick.minor.size": 1.5,
    "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.minor.width": 0.4, "ytick.minor.width": 0.4,
    "lines.linewidth": 1.2, "legend.frameon": False, "legend.handlelength": 2.4, "legend.columnspacing": 1.2,
    "axes.grid": False, "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
}


def save_figure(fig, out: Path) -> None:
    """Vector PDF for the paper, PNG for a quick look."""
    fig.savefig(out.with_suffix(".pdf"), bbox_inches="tight", pad_inches=0.02)
    fig.savefig(out.with_suffix(".png"), dpi=300, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


def _start(curves: dict[str, pd.DataFrame]) -> float:
    """Where the time axis starts: the largest tick below the first time any band leaves zero."""
    first = min((GRID[np.argmax(frame.quantile(0.75, axis=1).to_numpy() > 0)]
                 for frame in curves.values() if (frame.quantile(0.75, axis=1) > 0).any()), default=0.1)
    return max([t for t in TICKS if t <= first * 0.8], default=GRID[0])


BANDS = {
    "iqr": "25th–75th percentile over instances",
    "range95": "2.5th–97.5th percentile over instances",
    "ci95": "95% bootstrap confidence interval of the median (instances resampled 1,000 times)",
    "repetitions": "lowest to highest of the per-repetition median curves (run-to-run noise)",
}


def band(frame: pd.DataFrame, kind: str, resamples: int = 1000, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Lower and upper edge of a band around the median curve, per point of GRID (see BANDS).

    `iqr` and `range95` describe how instances differ; `ci95` how certain the median curve is:
    the instances are resampled with replacement and the median curve recomputed each time.
    """
    values = frame.to_numpy()  # grid points x instances
    if kind == "iqr":
        return np.quantile(values, 0.25, axis=1), np.quantile(values, 0.75, axis=1)
    if kind == "range95":
        return np.quantile(values, 0.025, axis=1), np.quantile(values, 0.975, axis=1)
    if kind == "ci95":
        rng = np.random.default_rng(seed)
        picks = rng.integers(0, values.shape[1], size=(resamples, values.shape[1]))
        medians = np.stack([np.median(values[:, pick], axis=1) for pick in picks])
        return np.quantile(medians, 0.025, axis=0), np.quantile(medians, 0.975, axis=0)
    raise ValueError(f"unknown band {kind!r}: one of {', '.join(BANDS)}")


def plot_arrival(configs: list[Configuration], curves: dict[str, pd.DataFrame], out: Path,
                 baseline: str, scale: str = "log", bands: str | None = "iqr", theme_name: str = "light",
                 per_repetition: dict[str, np.ndarray] | None = None) -> None:
    """The headline figure, one column wide: median normalized arrival curve per configuration, IQR band.

    `scale` is the time axis: "log" (from where results start, up to 2x) or "linear" (0 to 1.25x,
    where early differences are compressed but distances read as plain time). With
    `bands="repetitions"`, `per_repetition` holds each configuration's repetition_curves.
    """
    colors = THEMES[theme_name]["series"]
    with plt.rc_context(PAPER_RC):
        fig, ax = plt.subplots(figsize=(COLUMN_IN, 2.3))
        ax.grid(True, axis="y", color=GRIDLINE, linewidth=0.4)
        ax.set_axisbelow(True)
        ordered = sorted(configs, key=lambda c: c.slot)
        for config in ordered:
            frame = curves[config.name]
            median = frame.median(axis=1)
            if bands == "repetitions":
                low, high = per_repetition[config.name].min(axis=0), per_repetition[config.name].max(axis=0)
                ax.fill_between(GRID, low, high, color=colors[config.slot], alpha=0.15, linewidth=0)
            elif bands:
                low, high = band(frame, bands)
                ax.fill_between(GRID, low, high, color=colors[config.slot], alpha=0.15, linewidth=0)
            ax.plot(GRID, median, color=colors[config.slot], linestyle=series_dash(config.slot), label=config.name)
        # When the baseline is the slowest, nothing changes after it ends: the axis stops at 1
        done_at_baseline = all(np.allclose(curves[c.name].median(axis=1)[GRID >= 1], curves[c.name].median(axis=1)[GRID >= 1].iloc[0])
                               for c in ordered)
        if not done_at_baseline:
            ax.axvline(1.0, color=MUTED, linewidth=0.6, linestyle=(0, (1, 1.5)))
            ax.text(1.06, 0.5, f"{baseline} ends", rotation=90, va="center", ha="left", fontsize=6.5, color=MUTED)
        if scale == "log":
            ax.set_xscale("log")
            ax.set_xlim(_start(curves), 1.0 if done_at_baseline else GRID[-1])
            ax.xaxis.set_major_locator(FixedLocator(TICKS))
            ax.xaxis.set_minor_formatter(NullFormatter())
        else:
            right = 1.0 if done_at_baseline else 1.25
            ax.set_xlim(0, right)
            ax.xaxis.set_major_locator(FixedLocator([t for t in (0, 0.25, 0.5, 0.75, 1.0, 1.25) if t <= right]))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}"))
        ax.set_ylim(0, 1.0)
        ax.yaxis.set_major_locator(FixedLocator([0, 0.25, 0.5, 0.75, 1.0]))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v * 100:g}"))
        ax.set_xlabel(f"Time relative to {baseline}'s execution time" + (" (log scale)" if scale == "log" else ""))
        ax.set_ylabel("Answer delivered (%)")
        fig.legend(*ax.get_legend_handles_labels(), loc="lower center", bbox_to_anchor=(0.5, 1.0),
                   ncol=3 if len(ordered) > 4 else len(ordered), borderaxespad=0.2)
        fig.tight_layout(pad=0.2)
        save_figure(fig, out)


def plot_milestones(baseline: Configuration, others: list[Configuration], times: dict[str, pd.DataFrame],
                    out: Path, theme_name: str = "light") -> pd.DataFrame:
    """Per-instance scatter of milestone times against the baseline, one panel per milestone, text width."""
    colors = THEMES[theme_name]["series"]
    base = times[baseline.name]
    finite = pd.concat([times[c.name][[m for m, _ in MILESTONES]] for c in [baseline, *others]]).stack()
    low, high = max(finite[finite > 0].min() * 0.7, 0.05), finite.max() * 1.4
    table = []
    with plt.rc_context(PAPER_RC):
        fig, axes = plt.subplots(1, len(MILESTONES), figsize=(TEXT_IN, 2.45), sharey=True)
        for index, (ax, (which, label)) in enumerate(zip(axes, MILESTONES)):
            ax.plot([low, high], [low, high], color=MUTED, linewidth=0.6, zorder=1)
            for config in others:
                joined = base[[which]].join(times[config.name][[which]], lsuffix="_base", rsuffix="_other", how="inner")
                color, marker = colors[config.slot], MARKERS[config.slot]
                reached = joined.dropna()
                missed = joined[joined[f"{which}_base"].notna() & joined[f"{which}_other"].isna()]
                ax.scatter(reached[f"{which}_base"], reached[f"{which}_other"], s=11, color=color, marker=marker,
                           edgecolor="white", linewidth=0.3, label=config.name, zorder=3)
                # Not reached in most replications: hollow, on the top edge
                ax.scatter(missed[f"{which}_base"], [high / 1.12] * len(missed), s=12, facecolor="none",
                           edgecolor=color, linewidth=0.7, marker=marker, zorder=3)
                ratio = reached[f"{which}_other"] / reached[f"{which}_base"]
                table.append({"milestone": label, "configuration": config.name, "instances": len(reached),
                              "not_reached": len(missed), "faster": int((ratio < 1).sum()),
                              "geomean_ratio": float(np.exp(np.log(ratio).mean())) if len(ratio) else math.nan,
                              "median_ratio": float(ratio.median()) if len(ratio) else math.nan})
            ax.set_xscale("log"); ax.set_yscale("log")
            ax.set_xlim(low, high); ax.set_ylim(low, high)
            ax.set_aspect("equal")
            for axis in (ax.xaxis, ax.yaxis):
                axis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}"))
                axis.set_minor_formatter(NullFormatter())
            ax.set_xlabel(f"{baseline.name} (s)")
            ax.set_title(f"({chr(ord('a') + index)}) {label}", loc="left", pad=3)
        axes[0].set_ylabel("Configuration (s)")
        # Inside the first panel, top left: far above the diagonal, where (almost) no instance lies
        axes[0].legend(loc="upper left", borderaxespad=0.4, handletextpad=0.2, markerscale=1.4,
                       frameon=True, framealpha=0.9, edgecolor="none", fancybox=False)
        fig.tight_layout(pad=0.2, w_pad=1.2)
        save_figure(fig, out)
    return pd.DataFrame(table)


# ---- Headline figure -----------------------------------------------------------------------------
# The single figure the paper leads with. One accent colour for composite-sources, the
# baseline in near-black, every other configuration in a quieter tone with its own dash, and the
# two gains that matter written on the plot. Set in Inter so it reads as a figure, not as text.
HERO = "composite-sources"
HEADLINE_STYLE = {  # colour, dash, width
    HERO: ("#1449c2", "solid", 2.0),
    "derived full": ("#6d97df", (0, (4.5, 1.6)), 1.3),
    "pattern-only": ("#a3bfe9", (0, (1.2, 1.4)), 1.4),
    "traversal only": ("#9a9a9a", (0, (4.5, 1.6)), 1.3),
    "traversal-only": ("#9a9a9a", (0, (4.5, 1.6)), 1.3),
    "traversal only, default join": ("#9a9a9a", "solid", 1.3),
}
BASELINE_STYLE = ("#2b2b2b", "solid", 1.3)
HEADLINE_INK, HEADLINE_MUTED, HEADLINE_RULE = "#222222", "#6e6e6e", "#e6e6e6"


def line_style(name: str, baseline: str, hero: str = HERO) -> tuple:
    """Colour, dash and width of a configuration in the headline style: the baseline dark, the hero in the accent."""
    return BASELINE_STYLE if name == baseline else HEADLINE_STYLE[HERO] if name == hero \
        else HEADLINE_STYLE.get(name, ("#9a9a9a", "solid", 1.2))


def headline_rc() -> dict:
    from matplotlib import font_manager
    names = {f.name for f in font_manager.fontManager.ttflist}
    family = "Inter" if "Inter" in names else "sans-serif"
    return {**PAPER_RC, "font.family": family, "font.size": 7.5, "axes.labelsize": 7.5,
            "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
            "axes.edgecolor": HEADLINE_MUTED, "axes.labelcolor": HEADLINE_INK, "text.color": HEADLINE_INK,
            "xtick.color": HEADLINE_MUTED, "ytick.color": HEADLINE_MUTED,
            "xtick.direction": "out", "ytick.direction": "out", "xtick.top": False, "ytick.right": False,
            "xtick.major.size": 2.5, "ytick.major.size": 0, "xtick.major.width": 0.6,
            "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
            "lines.solid_capstyle": "round", "lines.dash_capstyle": "butt"}


def plot_headline(configs: list[Configuration], curves: dict[str, pd.DataFrame], out: Path, baseline: str,
                  per_repetition: dict[str, np.ndarray] | None = None, hero: str = HERO,
                  line: str = "instances", gains: dict[float, float] | None = None,
                  xlabel: str | None = None, lower_bounds: frozenset = frozenset()) -> None:
    """The paper's lead figure: linear time up to the baseline's end, repetition bands, gains annotated.

    `line="instances"` draws the median over instances of each instance's median over repetitions;
    that is not the statistic the band is built from, so the line can leave its band. With
    `line="repetitions"` (needs `per_repetition`) the line is the median of the per-repetition
    curves the band spans, so it always lies inside it, and each band runs until its slowest
    repetition completes rather than until the line does.

    `gains` (level -> paired speedup, see `paired_speedups`) labels each level with the paired
    geometric mean instead of the ratio of the curves' crossings, which is no speedup; the arrows
    are then left out, as their length would show the crossings' ratio.

    `line="workload"` draws `workload_arrival`'s curves, aggregated along time (`curves` and
    `per_repetition` then hold them on GRID, one row per configuration and per repetition): their
    horizontal gaps are the paired speedups, so `gains` keeps the arrows, and the time axis ends
    shortly after the last curve. Levels in `lower_bounds` are labelled "≥": the baseline did not
    reach them in some executions, which count at the timeout.
    """
    if line == "workload":
        medians = {c.name: pd.Series(curves[c.name], index=GRID) for c in configs}
    elif line == "repetitions":
        medians = {c.name: pd.Series(np.median(per_repetition[c.name], axis=0), index=GRID) for c in configs}
    elif line == "instances":
        medians = {c.name: curves[c.name].median(axis=1) for c in configs}
    else:
        raise ValueError(f"unknown line {line!r}: 'instances', 'repetitions' or 'workload'")
    done = all(np.isclose(m[GRID <= 1].iloc[-1], m.iloc[-1]) for m in medians.values())
    right = 1.0 if done else 1.25
    if line == "workload":  # up to just past where the last curve has the whole answer
        last = max(crossing(GRID, m.to_numpy(), 1.0) for m in medians.values())
        right = max(0.5, math.ceil(last * 1.05 / 0.25) * 0.25) if not math.isnan(last) else 1.25
    order = [baseline] + [c.name for c in sorted(configs, key=lambda c: c.slot) if c.name not in (baseline, hero)] \
        + ([hero] if hero in medians and hero != baseline else [])

    with plt.rc_context(headline_rc()):
        fig, ax = plt.subplots(figsize=(COLUMN_IN, 1.7))  # 2.15 until 2026-12-09: shorter for the paper's 2x2 figure
        ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
        ax.set_axisbelow(True)
        for name in order:
            color, dash, width = line_style(name, baseline, hero)
            # Each line stops where its answer is complete, marked with a dot
            end = crossing(GRID, medians[name].to_numpy(), 1.0)
            shown = GRID <= (end if end <= right else GRID[-1])
            if per_repetition is not None:
                reps = per_repetition[name]
                if line in ("repetitions", "workload"):  # until the slowest repetition has the whole answer
                    band_end = crossing(GRID, reps.min(axis=0), 1.0)
                    spanned = GRID <= (band_end if band_end <= right else GRID[-1])
                else:
                    spanned = shown
                ax.fill_between(GRID[spanned], reps.min(axis=0)[spanned], reps.max(axis=0)[spanned], color=color,
                                alpha=0.22 if name == hero else 0.14, linewidth=0, zorder=2)
            ax.plot(GRID[shown], medians[name][shown], color=color, linestyle=dash, linewidth=width,
                    zorder=4 if name == hero else 3, label=name)
            if end <= right:
                ax.plot([end], [1.0], marker="o", markersize=3.2, color=color, markeredgecolor="white",
                        markeredgewidth=0.6, zorder=5, clip_on=False)

        if hero in medians and hero != baseline:
            # The gains, read off the median curves: how much sooner the hero gets there
            # Each gain is labelled where its text crosses the fewest curve points: centred above
            # the arrow, left of its head or right of its tail, whichever is clearest
            ax.set_xlim(0, right)
            ax.set_ylim(0, 1.0)
            renderer = fig.canvas.get_renderer()
            # The curves as dense points, steep jumps included (a curve can rise 50% between grid points)
            steps = np.linspace(0, 1, 25)[:, None]
            points = np.concatenate([
                np.column_stack([(GRID[:-1] + steps * np.diff(GRID)).ravel(),
                                 (m.to_numpy()[:-1] + steps * np.diff(m.to_numpy())).ravel()])
                for m in medians.values()])
            halo = [patheffects.withStroke(linewidth=2.4, foreground="white")]
            taken = []
            for level, words in ((0.1, "to the first 10%"), (0.5, "to half the answer"), (1.0, "to the whole answer")):
                slow = crossing(GRID, medians[baseline].to_numpy(), level)
                fast = crossing(GRID, medians[hero].to_numpy(), level)
                if gains is not None:
                    if level not in gains or math.isnan(fast) or math.isnan(slow):
                        continue
                    gain = gains[level]
                    bound = "≥" if level in lower_bounds else ""
                    gain_text = f"{bound}{gain:.2f}× sooner" if gain >= 1 else f"{1 / gain:.2f}× later"
                    if line == "workload" and fast < slow:  # the gap is the gain here, so it may be drawn
                        ax.annotate("", xy=(fast, level), xytext=(slow, level), zorder=6,
                                    arrowprops=dict(arrowstyle="-|>,head_length=0.35,head_width=0.18",
                                                    color=HEADLINE_INK, linewidth=0.7, shrinkA=1.5, shrinkB=1.5))
                    fast, slow = min(fast, slow), max(fast, slow)
                else:
                    if not (fast < slow):
                        continue
                    gain_text = f"{slow / fast:.1f}× sooner"
                    ax.annotate("", xy=(fast, level), xytext=(slow, level), zorder=6,
                                arrowprops=dict(arrowstyle="-|>,head_length=0.35,head_width=0.18",
                                                color=HEADLINE_INK, linewidth=0.7, shrinkA=1.5, shrinkB=1.5))
                # Above the arrow, except near the top, where there is no room before the legend
                below = level > 0.85
                # Offsets in points, so the two lines of a label keep
                # their spacing whatever the figure's height
                unit = fig.dpi / 72 / ax.get_window_extent(renderer).height
                va, words_y, gain_y = ("top", level - 13.5 * unit, level - 4 * unit) if below else \
                    ("bottom", level + 3.5 * unit, level + 11.5 * unit)
                best = None
                for x, ha in (((fast + slow) / 2, "center"), (fast - 0.02, "right"), (slow + 0.02, "left")):
                    texts = [ax.text(x, words_y, words, ha=ha, va=va, fontsize=6, color=HEADLINE_MUTED,
                                     zorder=6, path_effects=halo),
                             ax.text(x, gain_y, gain_text, ha=ha, va=va, fontsize=7,
                                     fontweight="semibold", color=HEADLINE_INK, zorder=6, path_effects=halo)]
                    box = Bbox.union([t.get_window_extent(renderer) for t in texts]).transformed(ax.transData.inverted())
                    hits = int(((points[:, 0] >= box.x0) & (points[:, 0] <= box.x1) &
                                (points[:, 1] >= box.y0) & (points[:, 1] <= box.y1)).sum())
                    outside = box.x0 < 0 or box.x1 > right or box.y0 < 0 or box.y1 > 1.0
                    overlap = any(box.overlaps(other) for other in taken)
                    score = hits + 10_000 * (outside or overlap)
                    if best is None or score < best[0]:
                        if best is not None:
                            for t in best[2]:
                                t.remove()
                        best = (score, box, texts)
                    else:
                        for t in texts:
                            t.remove()
                taken.append(best[1])

        ax.set_xlim(0, right)
        ax.set_ylim(0, 1.0)
        ax.xaxis.set_major_locator(FixedLocator(list(np.arange(0, right + 1e-9, 0.25 if right <= 1.25 else 0.5))))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: "0" if v == 0 else f"{v:g}×"))
        ax.yaxis.set_major_locator(FixedLocator([0, 0.25, 0.5, 0.75, 1.0]))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v * 100:g}%"))
        ax.tick_params(axis="y", pad=2)
        ax.set_xlabel(xlabel or f"Time, relative to {baseline}'s total time", labelpad=3)
        ax.set_ylabel("Answer delivered", labelpad=3)
        handles, labels = ax.get_legend_handles_labels()
        ranked = sorted(zip(handles, labels), key=lambda hl: order[::-1].index(hl[1]))
        # Above the plot: where the curves rise differs per benchmark, so no corner is always free
        legend = ax.legend(*zip(*ranked), loc="lower left", bbox_to_anchor=(-0.02, 1.02), frameon=False, ncol=2,
                           handlelength=2.8, labelspacing=0.3, columnspacing=1.4, borderaxespad=0.0)
        for text in legend.get_texts():
            if text.get_text() == hero:
                text.set_fontweight("semibold")
        fig.tight_layout(pad=0.25)
        save_figure(fig, out)


# ---- CPU cost against speedup ----------------------------------------------------------------------
def has_cpu(config: Configuration) -> bool:
    """Whether the executions record server and engine CPU time (SolidBench's raw output does)."""
    return {"server_cpu_ms", "client_cpu_ms"} <= set(config.executions) \
        and config.executions[["server_cpu_ms", "client_cpu_ms"]].notna().all().all()


class NoUntimedInstances(ValueError):
    """No instance is left for the CPU figures: in each, some configuration times out."""


def cost_ratios(configs: list[Configuration], baseline: str, timeout_ms: float,
                untimed_only: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per instance and per repetition, speedup and CPU ratios against the baseline.

    By default instances where any configuration times out (median time within 1% of `timeout_ms`) are left
    out: their time is the timeout, not the query's. With `untimed_only=False` every instance is kept, flagged
    in `timed_out`; there the speedup is a lower bound and the CPU a measure up to the timeout. Returns (per-instance medians over
    repetitions, the same per repetition), both with columns configuration, instance, speedup,
    cpu_ratio, server_ratio, client_ratio, and the CPU seconds behind them.
    """
    runs = pd.concat({c.name: c.executions.assign(repetition=c.executions.groupby("instance").cumcount())
                      for c in configs}, names=["configuration"]).reset_index(level=0)
    runs["cpu_ms"] = runs["server_cpu_ms"] + runs["client_cpu_ms"]
    medians = runs.groupby(["configuration", "instance"])[["time_ms", "server_cpu_ms", "client_cpu_ms", "cpu_ms"]].median()
    timed_out = (medians["time_ms"] >= 0.99 * timeout_ms).groupby("instance").any()
    kept = timed_out.index[~timed_out] if untimed_only else timed_out.index
    if len(kept) == 0:
        raise NoUntimedInstances("every instance has a configuration that times out")

    def ratios(frame: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
        frame = frame[frame.index.get_level_values("instance").isin(kept)]
        base = frame.xs(baseline, level="configuration")
        out = []
        for name in frame.index.get_level_values("configuration").unique():
            own = frame.xs(name, level="configuration")
            base_aligned = base.reindex(own.index)
            out.append(pd.DataFrame({
                "configuration": name,
                "speedup": base_aligned["time_ms"] / own["time_ms"],
                "cpu_ratio": own["cpu_ms"] / base_aligned["cpu_ms"],
                "server_ratio": own["server_cpu_ms"] / base_aligned["server_cpu_ms"],
                "client_ratio": own["client_cpu_ms"] / base_aligned["client_cpu_ms"],
                "server_cpu_s": own["server_cpu_ms"] / 1000, "client_cpu_s": own["client_cpu_ms"] / 1000,
                "time_s": own["time_ms"] / 1000,
                "timed_out": timed_out.reindex(own.index.get_level_values("instance")).to_numpy()}).reset_index())
        return pd.concat(out, ignore_index=True)

    per_repetition = runs.set_index(["configuration", "instance", "repetition"])[
        ["time_ms", "server_cpu_ms", "client_cpu_ms", "cpu_ms"]]
    return ratios(medians, ["instance"]), ratios(per_repetition, ["instance", "repetition"])


def geomean(values: pd.Series) -> float:
    """Geometric mean, NaN when empty."""
    return float(np.exp(np.log(values).mean())) if len(values) else math.nan


def cost_summary(per_instance: pd.DataFrame, per_repetition: pd.DataFrame) -> pd.DataFrame:
    """Per configuration: geometric means over instances, with the range over repetitions."""
    rows = []
    for name, frame in per_instance.groupby("configuration", sort=False):
        reps = per_repetition[per_repetition["configuration"] == name].groupby("repetition")
        row = {"configuration": name, "instances": len(frame)}
        for column in ("speedup", "cpu_ratio", "server_ratio", "client_ratio"):
            row[column] = geomean(frame[column])
            by_rep = reps[column].apply(geomean)
            row[f"{column}_low"], row[f"{column}_high"] = float(by_rep.min()), float(by_rep.max())
        row["faster_and_cheaper"] = int(((frame["speedup"] > 1) & (frame["cpu_ratio"] < 1)).sum())
        row["server_cpu_s_total"] = float(frame["server_cpu_s"].sum())
        row["client_cpu_s_total"] = float(frame["client_cpu_s"].sum())
        rows.append(row)
    return pd.DataFrame(rows)


def ratio_axes(ax, values: np.ndarray, quadrant_label: bool = True, diagonal_label: bool = True,
               shaded: str = "upper") -> None:
    """Square log-log axes around 1 that hold `values`, the quadrant to aim for shaded.

    @param shaded  Which left quadrant is the one to aim for: "upper" (faster) or "lower" (lower load).
    """
    span = max(np.abs(np.log10(values)).max() * 1.18, np.log10(3))
    low, high = 10 ** -span, 10 ** span
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(low, high)
    ax.set_ylim(low, high)
    ax.set_aspect("equal")
    # Decades when the range is wide, doublings when it is narrow: always evenly spaced on the log axis
    steps = [10.0 ** k for k in range(-3, 4)] if span >= 1 else [2.0 ** k for k in range(-4, 5)]
    ticks = [t for t in steps if low <= t <= high]
    if len(ticks) > 4:  # a narrow panel fits three labels: every other step, centred on 1
        ticks = [t for t in ticks if round(math.log(t, steps[4] / steps[3])) % 2 == 0]
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_major_locator(FixedLocator(ticks))
        axis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}×"))
        axis.set_minor_formatter(NullFormatter())
    ax.tick_params(which="minor", length=0)
    ax.tick_params(axis="y", which="major", length=2.5)
    ax.spines["left"].set_visible(True)
    bottom, height = (1, high - 1) if shaded == "upper" else (low, 1 - low)
    ax.add_patch(plt.Rectangle((low, bottom), 1 - low, height, color="#eef3fc", zorder=0, linewidth=0))
    ax.axhline(1, color=HEADLINE_RULE, linewidth=0.8, zorder=1)
    ax.axvline(1, color=HEADLINE_RULE, linewidth=0.8, zorder=1)
    ax.plot([low, high], [low, high], color=HEADLINE_MUTED, linewidth=0.6, linestyle=(0, (2, 2)), zorder=1)
    if quadrant_label:
        ax.text(1 / 1.1, high / 1.15, "faster,\nless CPU", ha="right", va="top", fontsize=5.8, color="#4a6fb5",
                linespacing=1.1)
    if not diagonal_label:
        return
    # Along the diagonal's lower end, where the configurations worth having never are
    ax.text(low * 1.5, low * 1.5 / 1.3, "speedup = extra CPU", rotation=45, rotation_mode="anchor",
            ha="left", va="top", fontsize=5.3, color=HEADLINE_MUTED)


def label_quadrants(ax, cpu_ratio: pd.Series, y_ratio: pd.Series, y_words: tuple[str, str],
                    x_words: tuple[str, str] = ("less CPU", "more CPU")) -> None:
    """Write in each corner of ratio axes how many points lie in that quadrant around (1, 1).

    @param y_words  What lies above and below 1 on the y-axis, e.g. ("faster", "slower").
    @param x_words  What lies left and right of 1 on the x-axis.
    """
    low, high = ax.get_xlim()
    above, cheaper = y_ratio > 1, cpu_ratio < 1
    for count, words, x, y, ha, va in (
            ((above & cheaper).sum(), f"{y_words[0]}, {x_words[0]}", low * 1.12, high / 1.12, "left", "top"),
            ((above & ~cheaper).sum(), f"{y_words[0]}, {x_words[1]}", high / 1.12, high / 1.12, "right", "top"),
            ((~above & cheaper).sum(), f"{y_words[1]}, {x_words[0]}", low * 1.12, low * 1.12, "left", "bottom"),
            ((~above & ~cheaper).sum(), f"{y_words[1]}, {x_words[1]}", high / 1.12, low * 1.12, "right", "bottom")):
        ax.text(x, y, f"{count} {words}".replace(", ", ",\n"), ha=ha, va=va, fontsize=5.6, color=HEADLINE_MUTED,
                zorder=5, linespacing=1.1, path_effects=[patheffects.withStroke(linewidth=2.2, foreground="white")])


def log_y_axis(ax, values: np.ndarray, unit: str) -> None:
    """A log y-axis around `values`, ticked at decades (or doublings when narrow)."""
    low, high = float(np.min(values)) / 1.6, float(np.max(values)) * 1.6
    ax.set_yscale("log")
    ax.set_ylim(low, high)
    narrow = high / low < 30
    steps = [2.0 ** k for k in range(-12, 13)] if narrow else [10.0 ** k for k in range(-6, 7)]
    ax.yaxis.set_major_locator(FixedLocator([t for t in steps if low <= t <= high]))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}{unit}"))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_minor_formatter(NullFormatter())


def draw_boxes(ax, groups: list[np.ndarray], censored: list[np.ndarray], positions: list[float], colors: list[str],
           width: float, seed: int = 0) -> None:
    """Box plots with every instance drawn over its box; censored instances (bounds) hollow."""
    rng = np.random.default_rng(seed)
    parts = ax.boxplot(groups, positions=positions, widths=width, whis=(0, 100), patch_artist=True,
                       showfliers=False, manage_ticks=False)
    for index, color in enumerate(colors):
        parts["boxes"][index].set(facecolor=color, alpha=0.18, edgecolor=color, linewidth=0.8)
        parts["medians"][index].set(color=color, linewidth=1.6)
        for line in parts["whiskers"][2 * index:2 * index + 2] + parts["caps"][2 * index:2 * index + 2]:
            line.set(color=color, linewidth=0.7)
    for values, bounds, position, color in zip(groups, censored, positions, colors):
        x = position + rng.uniform(-width * 0.32, width * 0.32, len(values))
        ax.scatter(x[~bounds], values[~bounds], s=7, color=color, edgecolor="white", linewidth=0.3, zorder=4)
        ax.scatter(x[bounds], values[bounds], s=7, facecolor="white", edgecolor=color, linewidth=0.6, zorder=4)


def _geomean_panel(ax, summary: pd.DataFrame, configs: list[Configuration], styles: dict, slots: dict, baseline: str,
                   hero: str, span: np.ndarray) -> list:
    """Every configuration as a marker at its geometric means; bars the range over repetitions. Returns legend handles."""
    from matplotlib.lines import Line2D
    ratio_axes(ax, span)
    handles = []
    for _, row in summary.sort_values("configuration", key=lambda c: c.map(slots)).iterrows():
        name = row["configuration"]
        color, size = styles[name][0], (5.5 if name == hero else 4.5)
        ax.errorbar(row["cpu_ratio"], row["speedup"],
                    # The centre (over per-instance medians) can lie just outside the range of the per-repetition
                    # values (medians do not commute), so a bar's length is at least 0
                    xerr=[[max(0.0, row["cpu_ratio"] - row["cpu_ratio_low"])],
                          [max(0.0, row["cpu_ratio_high"] - row["cpu_ratio"])]],
                    yerr=[[max(0.0, row["speedup"] - row["speedup_low"])],
                          [max(0.0, row["speedup_high"] - row["speedup"])]],
                    fmt=MARKERS[slots[name]], markersize=size, color=color, markeredgecolor="white",
                    markeredgewidth=0.6, elinewidth=0.7, capsize=0, zorder=4)
        handles.append(Line2D([], [], linestyle="none", marker=MARKERS[slots[name]], markersize=size,
                              color=color, markeredgecolor="white", markeredgewidth=0.6,
                              label=f"{name} (baseline)" if name == baseline else name))
    return handles


def plot_cost(configs: list[Configuration], summary: pd.DataFrame, per_instance: pd.DataFrame, out: Path,
              baseline: str, hero: str, summary_all: pd.DataFrame | None = None,
              per_instance_all: pd.DataFrame | None = None) -> None:
    """Speedup against CPU cost: (a) every configuration, (b) the hero per instance.

    Both axes are ratios to the baseline on log scales. Left of 1 uses less CPU (engine plus
    servers), above 1 is faster; on the diagonal the speedup equals the extra CPU spent.
    With `summary_all` and `per_instance_all` (every instance, timed-out ones included) there are three panels:
    (a) the instances where nothing times out, (b) every instance, (c) the hero per instance over every
    instance. Where the baseline times out the speedup is a lower bound and the CPU is measured up to the timeout.
    """
    from matplotlib.lines import Line2D
    slots = {c.name: c.slot for c in configs}
    styles = {name: line_style(name, baseline, hero) for name in slots}
    color = styles[hero][0]
    both = summary_all is not None
    mine = (per_instance_all if both else per_instance)
    mine = mine[mine["configuration"] == hero]
    bar_columns = ["cpu_ratio_low", "cpu_ratio_high", "speedup_low", "speedup_high"]

    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(1, 3 if both else 2, figsize=(COLUMN_IN * (1.55 if both else 1.0), 1.9))
        # One span for the geometric-mean panels, so the two instance sets can be compared by eye
        span = np.concatenate([summary[bar_columns].to_numpy().ravel()] +
                              ([summary_all[bar_columns].to_numpy().ravel()] if both else []))
        n_kept = int(summary["instances"].iloc[0])
        handles = _geomean_panel(axes[0], summary, configs, styles, slots, baseline, hero, span)
        axes[0].set_title(f"(a) Geo. mean, {n_kept} instances\nwithout a timeout" if both else "(a) Geometric mean",
                          fontsize=7, loc="left", pad=3, linespacing=1.2)
        axes[0].set_ylabel("Speedup", labelpad=2)
        if both:
            _geomean_panel(axes[1], summary_all, configs, styles, slots, baseline, hero, span)
            axes[1].set_title(f"(b) Geo. mean, all {int(summary_all['instances'].iloc[0])}\ninstances (bounds)", fontsize=7,
                              loc="left", pad=3, linespacing=1.2)
            axes[1].set_yticklabels([])

        # The hero, one point per instance; filled where some configuration timed out (a bound)
        ax = axes[-1]
        ratio_axes(ax, mine[["cpu_ratio", "speedup"]].to_numpy(), quadrant_label=False)
        timed = mine["timed_out"].to_numpy(bool) if both else np.zeros(len(mine), bool)
        ax.scatter(mine.loc[~timed, "cpu_ratio"], mine.loc[~timed, "speedup"], s=8, facecolor="none",
                   edgecolor=color, linewidth=0.6, zorder=3)
        ax.scatter(mine.loc[timed, "cpu_ratio"], mine.loc[timed, "speedup"], s=8, color=color, edgecolor="white",
                   linewidth=0.3, zorder=3)
        share = int(((mine["speedup"] > 1) & (mine["cpu_ratio"] < 1)).sum())
        ax.set_title(f"({'c' if both else 'b'}) {hero}, per instance" + ("\nfilled: a timeout (bounds)" if both else ""),
                     fontsize=7, loc="left", pad=3, linespacing=1.2)
        low, high = ax.get_xlim()
        ax.text(high / 1.15, low * 1.15, f"{share} of {len(mine)}\nfaster, less CPU", ha="right", va="bottom",
                fontsize=5.8, color=HEADLINE_MUTED, linespacing=1.1)

        for ax in axes:
            ax.set_xlabel("CPU time", labelpad=2)
        fig.legend(handles=handles[::-1], loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False,
                   ncol=4 if both else 2, handletextpad=0.2, columnspacing=1.2, borderaxespad=0.0)
        fig.tight_layout(pad=0.25, w_pad=1.0)
        save_figure(fig, out)


def has_requests(config: Configuration) -> bool:
    """Whether the executions record how many HTTP requests the engine sent."""
    return "http_requests" in config.executions and config.executions["http_requests"].notna().all()


def request_ratios(configs: list[Configuration], baseline: str, timeout_ms: float) -> pd.DataFrame:
    """Per instance and configuration: HTTP requests against the baseline, and the speedup to the whole answer.

    Requests are the geometric mean over repetitions of the requests an execution sent until it ended. A baseline
    run that hit the timeout stopped there with more requests still to send, so its ratio is an upper bound on the
    saving; `bound` marks those instances (the whole-answer speedup uses the same instance's `kind`).
    Columns: configuration, instance, template, requests, baseline_requests, requests_ratio, speedup, bound, kind.
    """
    by_name = {c.name: c for c in configs}
    base = by_name[baseline]

    def requests(config: Configuration) -> pd.Series:
        return config.executions.groupby("instance")["http_requests"].apply(lambda r: geomean(r.clip(lower=1)))

    base_requests, rows = requests(base), []
    for config in configs:
        if config.name == baseline:
            continue
        _, speedups = paired_speedups(base, config, timeout_ms)
        whole = speedups[speedups["milestone"] == "whole answer"].set_index("instance")
        own = requests(config).reindex(whole.index)
        rows.append(pd.DataFrame({
            "configuration": config.name, "instance": whole.index, "template": whole["template"].to_numpy(),
            "requests": own.to_numpy(), "baseline_requests": base_requests.reindex(whole.index).to_numpy(),
            "requests_ratio": (own / base_requests.reindex(whole.index)).to_numpy(),
            "speedup": whole["speedup"].to_numpy(), "kind": whole["kind"].to_numpy(),
            "bound": whole["kind"].isin(["lower bound", "censored"]).to_numpy()}))
    return pd.concat(rows, ignore_index=True)


def request_summary(ratios: pd.DataFrame) -> pd.DataFrame:
    """Per configuration: geometric mean requests ratio, medians, the whole-answer speedup, and their correlation."""
    rows = []
    for name, frame in ratios.groupby("configuration", sort=False):
        clean = frame.dropna(subset=["requests_ratio", "speedup"])
        logs = np.log(clean[["requests_ratio", "speedup"]])
        rows.append({
            "configuration": name, "instances": len(clean), "requests_ratio": geomean(clean["requests_ratio"]),
            "median_requests": float(clean["requests"].median()),
            "median_baseline_requests": float(clean["baseline_requests"].median()),
            "speedup_whole_answer": geomean(clean["speedup"]),
            "fewer_requests": int((clean["requests_ratio"] < 1).sum()),
            # Spearman: of ranks, so the bounds (a censored speedup) do not dominate
            "spearman_requests_speedup": float(-clean["requests_ratio"].rank().corr(clean["speedup"].rank()))
            if len(clean) > 2 else math.nan,
            "log_pearson": float(-logs["requests_ratio"].corr(logs["speedup"])) if len(clean) > 2 else math.nan})
    return pd.DataFrame(rows)


def plot_requests(ratios: pd.DataFrame, out: Path, baseline: str, hero: str) -> None:
    """HTTP requests against the baseline: (a) per instance for every configuration, (b) the hero against its speedup.

    (a) Box plot of requests / baseline's requests (left of 1: fewer), every instance a dot. (b) Per instance, the
    request ratio against the speedup to the whole answer, both on log scales; points on the diagonal save as much
    time as requests. Hollow: the baseline timed out, so its requests are those up to the timeout and the ratio is
    an upper bound on the saving.
    """
    from matplotlib.lines import Line2D
    names = list(ratios["configuration"].unique())
    colors = [line_style(name, baseline, hero)[0] for name in names]
    mine = ratios[ratios["configuration"] == hero].dropna(subset=["requests_ratio", "speedup"])
    color = line_style(hero, baseline, hero)[0]
    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(1, 2, figsize=(TEXT_IN * 0.75, 2.3))
        ax = axes[0]
        groups = [ratios.loc[ratios["configuration"] == n, "requests_ratio"].dropna().to_numpy() for n in names]
        bounds = [ratios.loc[(ratios["configuration"] == n) & ratios["requests_ratio"].notna(), "bound"].to_numpy()
                  for n in names]
        draw_boxes(ax, groups, bounds, list(range(len(names))), colors, width=0.55)
        log_y_axis(ax, np.concatenate(groups + [np.array([1.0])]), "×")
        ax.axhline(1, color=HEADLINE_MUTED, linewidth=0.8, zorder=1)
        ax.set_xlim(-0.6, len(names) - 0.4)
        ax.set_xticks(range(len(names)), [name.replace(" ", "\n", 1) for name in names])
        ax.tick_params(axis="x", length=0, labelsize=6.3)
        ax.grid(True, axis="y", color=HEADLINE_RULE, linewidth=0.6)
        ax.set_axisbelow(True)
        ax.spines["left"].set_visible(True)
        ax.set_title(f"(a) HTTP requests, relative to {baseline}", loc="left", fontsize=7, pad=3)

        ax = axes[1]
        ratio_axes(ax, mine[["requests_ratio", "speedup"]].to_numpy(), quadrant_label=False, diagonal_label=False)
        clean = ~mine["bound"].to_numpy(bool)
        ax.scatter(mine.loc[clean, "requests_ratio"], mine.loc[clean, "speedup"], s=9, color=color,
                   edgecolor="white", linewidth=0.3, zorder=3)
        ax.scatter(mine.loc[~clean, "requests_ratio"], mine.loc[~clean, "speedup"], s=9, facecolor="white",
                   edgecolor=color, linewidth=0.6, zorder=3)
        label_quadrants(ax, mine["requests_ratio"], mine["speedup"], ("faster", "slower"),
                        ("fewer requests", "more requests"))
        ax.set_xlabel(f"HTTP requests, relative to {baseline}", labelpad=2)
        ax.set_ylabel("Speedup to the whole answer", labelpad=2)
        ax.set_title(f"(b) {hero}, per instance", loc="left", fontsize=7, pad=3)
        fig.legend(handles=[Line2D([], [], linestyle="none", marker="o", markersize=3.5, markerfacecolor="white",
                                   markeredgecolor=HEADLINE_MUTED,
                                   label=f"{baseline} timed out (its requests and answer time are bounds)")],
                   loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False, borderaxespad=0.0)
        fig.tight_layout(pad=0.25, w_pad=1.2)
        save_figure(fig, out)


COST_MILESTONES = ((0.1, "first 10%"), (0.5, "half the answer"), (1.0, "whole answer"))


def cost_milestones(baseline: Configuration, config: Configuration, timeout_ms: float) -> pd.DataFrame:
    """Per instance and milestone of COST_MILESTONES, the speedup and the CPU ratio against the baseline.

    Both are geometric means over repetitions (time: see `instance_milestones`; CPU: engine plus servers).
    `timed_out` marks instances where some repetition of either configuration hit the timeout: its CPU is
    what was spent until then, and `kind` says whether the speedup is exact or a bound.
    """
    base, conf = instance_milestones(baseline, timeout_ms), instance_milestones(config, timeout_ms)
    shared = base.index.intersection(conf.index)
    base, conf = base.loc[shared], conf.loc[shared]
    cpu = {c.name: (c.executions["server_cpu_ms"] + c.executions["client_cpu_ms"]).groupby(c.executions["instance"])
           .apply(geomean).reindex(shared) for c in (baseline, config)}
    return pd.concat([pd.DataFrame({
        "configuration": config.name, "instance": shared, "template": base["template"].to_numpy(),
        "milestone": label, "speedup": (base[level] / conf[level]).to_numpy(),
        "kind": censoring_kind(base[f"censored_{level}"], conf[f"censored_{level}"]),
        "cpu_ratio": (cpu[config.name] / cpu[baseline.name]).to_numpy(),
        "timed_out": (base["censored_end"] | conf["censored_end"]).to_numpy(),
    }) for level, label in COST_MILESTONES], ignore_index=True)


def plot_cost_milestones(per_instance: pd.DataFrame, out: Path, baseline: str, config: str) -> None:
    """Per instance, the speedup to the first 10%, half and the whole answer against CPU time, both against the baseline.

    One panel per milestone on shared log-log axes; each quadrant is labelled with its instance count.
    Hollow points involve a timeout: their CPU is spent up to it, and the speedup may be a bound. Titles give
    the geometric mean over exact speedups, as `paired_speedups` does.
    """
    from matplotlib.lines import Line2D
    color = line_style(config, baseline, config)[0]
    values = per_instance[["cpu_ratio", "speedup"]].to_numpy()
    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(1, len(COST_MILESTONES), figsize=(TEXT_IN, 2.55))
        for index, (ax, (_, label)) in enumerate(zip(axes, COST_MILESTONES)):
            rows = per_instance[per_instance["milestone"] == label]
            ratio_axes(ax, values, quadrant_label=False, diagonal_label=False)
            clean = (rows["kind"] == "exact") & ~rows["timed_out"]
            ax.scatter(rows.loc[clean, "cpu_ratio"], rows.loc[clean, "speedup"], s=9, color=color,
                       edgecolor="white", linewidth=0.3, zorder=3)
            ax.scatter(rows.loc[~clean, "cpu_ratio"], rows.loc[~clean, "speedup"], s=9, facecolor="white",
                       edgecolor=color, linewidth=0.6, zorder=3)
            label_quadrants(ax, rows["cpu_ratio"], rows["speedup"], ("faster", "slower"))
            ax.set_title(f"({chr(ord('a') + index)}) {label.capitalize()}: "
                         f"{geomean(rows.loc[rows['kind'] == 'exact', 'speedup']):.2f}× (geo. mean)",
                         fontsize=7, loc="left", pad=3)
            ax.set_xlabel(f"CPU time, relative to {baseline}", labelpad=2)
        axes[0].set_ylabel(f"Sooner than {baseline}", labelpad=2)
        fig.legend(handles=[
            Line2D([], [], linestyle="none", marker="o", markersize=3.5, color=color, markeredgecolor="white",
                   label=f"{config}, one point per instance"),
            Line2D([], [], linestyle="none", marker="o", markersize=3.5, markerfacecolor="white",
                   markeredgecolor=color, label="a repetition timed out (CPU until the timeout, speedup may be a bound)")],
            loc="lower center", bbox_to_anchor=(0.5, 1.0), frameon=False, ncol=2, handletextpad=0.2,
            columnspacing=1.6, borderaxespad=0.0)
        fig.tight_layout(pad=0.25, w_pad=1.2)
        save_figure(fig, out)
