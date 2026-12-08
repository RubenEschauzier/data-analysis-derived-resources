"""Structure of the query templates, to see which kinds of query a configuration helps.

Each template is split by how the engine reaches its data (`ACCESS`):
- class enumeration: a variable whose only constraint is `rdf:type <Class>`, which no seed IRI reaches, so every
  instance of the class has to be found;
- backlinks: a pattern points into a resource (`?x p <IRI>`, `?x p ?y` with only ?y reached), which following
  outgoing links never finds;
- forward: every pattern is reached by dereferencing the seed IRIs and following outgoing links.
Shape (star, path, snowflake, ...) and size are kept as secondary traits. SERVICE blocks do not change the access
pattern: the plain form that runs drops them, and only part of the shops and review sites (`known.ratio`) have a
known endpoint, so their patterns can match data that has to be discovered.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter, NullLocator
import numpy as np
import pandas as pd

from .classes import CLASS_COLORS, CLASSES, THRESHOLD
from .headline import HEADLINE_INK, HEADLINE_MUTED, HEADLINE_RULE, TEXT_IN, geomean, headline_rc, save_figure

ACCESS = ("class enumeration", "backlinks", "forward")
SHAPES = ("star", "path", "star + path", "snowflake", "cyclic", "disconnected")
RDF_TYPE = {"a", "rdf:type", "<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>"}
TOKEN = re.compile(r'<[^>\s]*>|"(?:[^"\\]|\\.)*"(?:\^\^[^\s()]+|@[\w-]+)?|\?\w+|[{}.;,()]|[^\s{}.;,()]+')


@dataclass
class TriplePattern:
    subject: str
    predicate: str
    object: str
    optional: bool
    at_endpoint: bool


@dataclass
class Template:
    name: str
    patterns: list[TriplePattern] = field(default_factory=list)
    unions: int = 0
    filters: int = 0


def parse_template(name: str, text: str) -> Template:
    """The triple patterns of a SPARQL template, each marked as optional and/or inside a SERVICE block.

    @param text  The query; `{{Placeholder}}`s are read as constants.
    @return Duplicates (as the branches of a UNION repeat) kept once.
    """
    text = re.sub(r"\{\{(\w+)\}\}", r"\1", "\n".join(line for line in text.splitlines()
                                                       if not line.strip().upper().startswith(("PREFIX", "#"))))
    tokens = TOKEN.findall(text[text.index("{") + 1:text.rindex("}")])
    template, scopes, terms, seen, index = Template(name), [], [], set(), 0
    pending = None  # scope of the next "{"
    while index < len(tokens):
        token, upper = tokens[index], tokens[index].upper()
        index += 1
        if upper in ("OPTIONAL", "SERVICE", "MINUS", "GRAPH"):
            pending = upper
        elif token == "{":
            scopes.append(pending or "GROUP")
            pending = None
        elif token == "}":
            scopes.pop()
            terms = []
        elif upper == "UNION":
            template.unions += 1
        elif upper in ("FILTER", "BIND"):
            template.filters += upper == "FILTER"
            while index < len(tokens) and tokens[index] != "(":  # a function name, as in FILTER regex(...)
                index += 1
            depth = 0
            while index < len(tokens):  # the balanced expression
                depth += (tokens[index] == "(") - (tokens[index] == ")")
                index += 1
                if depth == 0:
                    break
        elif token in (".", ";", ","):
            terms = terms[:1] if token == ";" else terms[:2] if token == "," else []
        elif pending in ("SERVICE", "GRAPH"):
            continue  # the endpoint or graph IRI
        else:
            terms.append(token)
            if len(terms) == 3:
                key = tuple(terms)
                if key not in seen:
                    seen.add(key)
                    template.patterns.append(TriplePattern(*terms, optional="OPTIONAL" in scopes,
                                                           at_endpoint="SERVICE" in scopes))
    return template


def load_templates(folder: Path) -> list[Template]:
    """Every `<name>.sparql` in a folder, parsed."""
    return [parse_template(path.stem, path.read_text()) for path in sorted(folder.glob("*.sparql"))]


def _is_constant(term: str) -> bool:
    return not term.startswith("?")


def _forward_closure(reached: set[str], patterns: list[TriplePattern]) -> set[str]:
    """`reached` grown by following patterns from subject to object."""
    reached, grew = set(reached), True
    while grew:
        grew = False
        for pattern in patterns:
            if pattern.subject in reached and pattern.object not in reached:
                reached.add(pattern.object)
                grew = True
    return reached


def access_pattern(template: Template) -> dict:
    """How the engine reaches the template's data: one of ACCESS, with the patterns and variables behind it.

    @return `access`, `seeds` (constant IRIs in subject or non-class object position), `enumerated` (typed
            variables nothing else reaches) and `backlink_patterns` (patterns reached only through their object).
    """
    patterns = template.patterns
    typing = [p for p in patterns if p.predicate in RDF_TYPE]
    linking = [p for p in patterns if p.predicate not in RDF_TYPE]
    seeds = {p.subject for p in patterns if _is_constant(p.subject)} | \
            {p.object for p in linking if _is_constant(p.object) and p.object.startswith("<")}
    reached = _forward_closure(seeds, patterns)
    enumerated = {p.subject for p in typing if not _is_constant(p.subject)} - reached
    reached = _forward_closure(reached | enumerated, patterns)
    backlinks = [p for p in linking if p.subject not in reached]
    access = ACCESS[0] if enumerated else ACCESS[1] if backlinks else ACCESS[2]
    return {"access": access, "seeds": sorted(seeds), "enumerated": sorted(enumerated),
            "backlink_patterns": len(backlinks)}


def join_graph(patterns: list[TriplePattern]) -> dict[str, set[str]]:
    """Undirected graph over variables and constant IRIs, one edge per non-type pattern between two of them."""
    graph: dict[str, set[str]] = {}
    for p in patterns:
        if p.predicate in RDF_TYPE:
            continue
        graph.setdefault(p.subject, set())
        if not p.object.startswith('"'):
            graph.setdefault(p.object, set())
            graph[p.subject].add(p.object)
            graph[p.object].add(p.subject)
    return graph


def _distances(graph: dict[str, set[str]], start: str) -> dict[str, int]:
    distance, queue = {start: 0}, deque([start])
    while queue:
        node = queue.popleft()
        for other in graph[node] - distance.keys():
            distance[other] = distance[node] + 1
            queue.append(other)
    return distance


def shape_traits(template: Template) -> dict:
    """Shape of the required patterns' join graph: star, path, star + path, snowflake, cyclic or disconnected.

    A hub is a node with three or more neighbours (a star centre); the longest path is the graph's diameter in edges.
    """
    graph = join_graph([p for p in template.patterns if not p.optional])
    components, seen = 0, set()
    for node in graph:
        if node not in seen:
            components += 1
            seen |= _distances(graph, node).keys()
    edges = sum(len(neighbours) for neighbours in graph.values()) // 2
    hubs = [node for node, neighbours in graph.items() if len(neighbours) >= 3]
    longest = max((max(_distances(graph, node).values()) for node in graph), default=0)
    if components > 1:
        shape = "disconnected"
    elif edges >= len(graph):
        shape = "cyclic"
    elif longest <= 2:
        shape = "star"
    elif not hubs:
        shape = "path"
    else:
        shape = "snowflake" if len(hubs) >= 2 else "star + path"
    return {"shape": shape, "hubs": len(hubs), "longest_path": longest}


def template_structure(templates: list[Template]) -> pd.DataFrame:
    """Per template: access pattern, shape and size.

    @return Indexed by template name.
    """
    rows = []
    for template in templates:
        access = access_pattern(template)
        rows.append({"template": template.name, "access": access["access"], **shape_traits(template),
                     "patterns": len(template.patterns), "optional": sum(p.optional for p in template.patterns),
                     "at_endpoint": sum(p.at_endpoint for p in template.patterns),
                     "backlink_patterns": access["backlink_patterns"], "unions": template.unions,
                     "filters": template.filters, "enumerated": " ".join(access["enumerated"]),
                     "seeds": " ".join(access["seeds"])})
    return pd.DataFrame(rows).set_index("template")


def _class_counts(frame: pd.DataFrame) -> dict:
    return {label: int((frame["class"] == label).sum()) for label in CLASSES}


def structure_by_template(classified: pd.DataFrame, structure: pd.DataFrame) -> pd.DataFrame:
    """Per baseline and template: its structure, the geometric-mean rate ratio and the class counts.

    @param classified  `classify_instances` rows of the hero, with a `baseline` column.
    """
    rows = [{"baseline": baseline, "template": template, "rate_ratio": geomean(frame["rate_ratio"]),
             "instances": len(frame), **_class_counts(frame)}
            for (baseline, template), frame in classified.groupby(["baseline", "template"], sort=False)]
    return pd.DataFrame(rows).merge(structure.reset_index(), on="template", how="left")


def structure_summary(classified: pd.DataFrame, structure: pd.DataFrame, trait: str = "access") -> pd.DataFrame:
    """Per baseline and value of a structural trait: templates, instances, geometric-mean rate ratio, class counts."""
    merged = classified.merge(structure[[trait]], left_on="template", right_index=True, how="left")
    rows = [{"baseline": baseline, trait: value, "templates": frame["template"].nunique(), "instances": len(frame),
             "rate_ratio": geomean(frame["rate_ratio"]), **_class_counts(frame)}
            for (baseline, value), frame in merged.groupby(["baseline", trait], sort=False)]
    order = {value: index for index, value in enumerate((*classified["baseline"].unique(), *ACCESS, *SHAPES))}
    return pd.DataFrame(rows).sort_values(["baseline", trait], key=lambda column: column.map(order)).reset_index(drop=True)


def _ratio_x_axis(ax, low: float, high: float) -> None:
    """A log x-axis from `low` to `high`, ticked at 1-2-5 steps."""
    ax.set_xscale("log")
    ax.set_xlim(low, high)
    steps = [m * 10.0 ** k for k in range(-3, 4) for m in (1, 2, 5)]
    ax.xaxis.set_major_locator(FixedLocator([t for t in steps if low <= t <= high]))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}×"))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.xaxis.set_minor_formatter(NullFormatter())


def _class_legend(fig, present: list[str], mean_label: str = "template geo. mean") -> None:
    """The legend above a figure: one dot per class, a hollow dot for bounds and the geometric-mean tick."""
    fig.legend(handles=[*(Line2D([], [], linestyle="none", marker="o", markersize=4, color=CLASS_COLORS[label],
                                 label=label) for label in present),
                        Line2D([], [], linestyle="none", marker="o", markersize=4, markerfacecolor="white",
                               markeredgecolor=HEADLINE_MUTED, label="never completed (bound)"),
                        Line2D([], [], linestyle="none", marker="|", markersize=8, color=HEADLINE_INK,
                               markeredgewidth=1.3, label=mean_label)],
               loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=len(present) + 2, frameon=False,
               borderaxespad=0.0, handletextpad=0.3, columnspacing=1.2)


# Schematic join graphs, drawn beside the shape rows: nodes (x, y) and edges between their indices
SHAPE_GLYPHS = {
    "star": ([(0.5, 0), (0.15, 0), (0.85, 0), (0.5, 0.3), (0.5, -0.3)], [(0, 1), (0, 2), (0, 3), (0, 4)]),
    "path": ([(0.08, 0), (0.36, 0), (0.64, 0), (0.92, 0)], [(0, 1), (1, 2), (2, 3)]),
    "star + path": ([(0.3, 0), (0.08, 0.28), (0.08, -0.28), (0.3, 0.32), (0.6, 0), (0.9, 0)],
                    [(0, 1), (0, 2), (0, 3), (0, 4), (4, 5)]),
    "snowflake": ([(0.32, 0), (0.68, 0), (0.08, 0.28), (0.08, -0.28), (0.92, 0.28), (0.92, -0.28)],
                  [(0, 1), (0, 2), (0, 3), (1, 4), (1, 5)]),
    "cyclic": ([(0.3, 0.28), (0.7, 0.28), (0.7, -0.28), (0.3, -0.28), (0.05, 0.28), (0.95, -0.28)],
               [(0, 1), (1, 2), (2, 3), (3, 0), (0, 4), (2, 5)]),
    "disconnected": ([(0.2, 0), (0.05, 0.28), (0.05, -0.28), (0.35, 0), (0.8, 0), (0.65, 0), (0.95, 0.28),
                      (0.95, -0.28)], [(0, 1), (0, 2), (0, 3), (4, 5), (4, 6), (4, 7)]),
}


def _draw_glyph(ax, shape: str, y: float, left: float = 0.55, width: float = 0.45, height: float = 0.75) -> None:
    """The schematic join graph of `shape` on row `y`, scaled into x `left`..`left + width` of an axes spanning 0..1."""
    nodes, edges = SHAPE_GLYPHS[shape]
    nodes = [(left + width * x, height * dy) for x, dy in nodes]
    for a, b in edges:
        ax.plot([nodes[a][0], nodes[b][0]], [y + nodes[a][1], y + nodes[b][1]], color=HEADLINE_MUTED, linewidth=0.8,
                zorder=1)
    ax.scatter([x for x, _ in nodes], [y + dy for _, dy in nodes], s=7, color=HEADLINE_INK, edgecolor="white",
               linewidth=0.4, zorder=2)


def plot_structure_groups(classified: pd.DataFrame, structure: pd.DataFrame, out: Path, hero: str, trait: str = "access",
                          threshold: float = THRESHOLD) -> None:
    """Per baseline a panel with one row per value of a structural trait: every instance's rate ratio, by class.

    A tick and its label give the row's geometric mean. For `shape`, each row also shows a schematic of the shape.
    """
    baselines = list(classified["baseline"].unique())
    merged = classified.merge(structure[[trait]], left_on="template", right_index=True, how="left")
    values = [v for v in (ACCESS if trait == "access" else SHAPES) if (merged[trait] == v).any()]
    rng = np.random.default_rng(0)
    glyphs = trait == "shape"
    labels = []
    for value in values:
        templates = sorted(structure.index[structure[trait] == value].intersection(merged["template"].unique()))
        listed = ", ".join(templates) if len(templates) <= 3 else f"{len(templates)} templates"
        labels.append(f"{value[0].upper()}{value[1:]}\n{listed}")

    with plt.rc_context(headline_rc()):
        ratios = [0.55] * glyphs + [1] * len(baselines)
        fig, axes = plt.subplots(1, len(ratios), figsize=(TEXT_IN, 0.7 + 0.36 * len(values)), sharey=True,
                                 gridspec_kw={"width_ratios": ratios}, squeeze=False)
        panels = axes[0][1:] if glyphs else axes[0]
        if glyphs:
            for y, (value, label) in enumerate(zip(values, labels)):
                _draw_glyph(axes[0][0], value, y)
                axes[0][0].text(0.48, y, label, ha="right", va="center", fontsize=7, color=HEADLINE_MUTED)
            axes[0][0].set_xlim(0, 1.02)
            axes[0][0].axis("off")
        for ax, baseline in zip(panels, baselines):
            own = merged[merged["baseline"] == baseline]
            ax.axvspan(1 - threshold, 1 + threshold, color=CLASS_COLORS["no benefit"], alpha=0.18, linewidth=0)
            ax.axvline(1, color=HEADLINE_MUTED, linewidth=0.6)
            y = own[trait].map({v: i for i, v in enumerate(values)}).to_numpy() + rng.uniform(-0.2, 0.2, len(own))
            bound = (own["kind"] != "exact").to_numpy()
            colors = own["class"].map(CLASS_COLORS).to_numpy()
            ax.scatter(own["rate_ratio"][~bound], y[~bound], s=8, color=colors[~bound], edgecolor="white",
                       linewidth=0.3, zorder=3)
            ax.scatter(own["rate_ratio"][bound], y[bound], s=8, facecolor="white", edgecolor=colors[bound],
                       linewidth=0.7, zorder=3)
            for row, value in enumerate(values):
                mean = geomean(own.loc[own[trait] == value, "rate_ratio"])
                ax.plot([mean, mean], [row - 0.3, row + 0.3], color=HEADLINE_INK, linewidth=1.6, zorder=4)
                ax.text(mean, row - 0.34, f"{mean:.2f}×", fontsize=6.8, fontweight="semibold", color=HEADLINE_INK,
                        ha="center", va="bottom", zorder=5,
                        bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.3})
            _ratio_x_axis(ax, min(own["rate_ratio"].min() / 1.4, 1 - 2 * threshold),
                          max(own["rate_ratio"].max() * 1.4, 1 + 2 * threshold))
            ax.set_xlabel(f"Rate of {hero}, relative to {baseline}", labelpad=2)
            ax.grid(True, axis="x", color=HEADLINE_RULE, linewidth=0.6)
            ax.set_axisbelow(True)
        if not glyphs:
            axes[0][0].set_yticks(range(len(values)), labels)
            axes[0][0].tick_params(axis="y", length=0)
        axes[0][0].set_ylim(len(values) - 0.5, -0.75)
        _class_legend(fig, [label for label in CLASSES if (classified["class"] == label).any()], "geo. mean")
        fig.tight_layout(pad=0.25, w_pad=1.2)
        save_figure(fig, out)


def plot_structure_templates(classified: pd.DataFrame, structure: pd.DataFrame, out: Path, hero: str,
                   threshold: float = THRESHOLD) -> None:
    """Per baseline a panel: every instance's rate ratio, templates grouped by access pattern and coloured by class.

    A tick marks the template's geometric mean; hollow dots are bounds (the answer was never completed).
    Templates are sorted within their group by the first baseline's ratio.
    """
    baselines = list(classified["baseline"].unique())
    first = classified[classified["baseline"] == baselines[0]].groupby("template")["rate_ratio"].apply(geomean)
    rows, groups, position = [], [], 0.6  # (template, y), (access, top, bottom)
    for access in ACCESS:
        members = [t for t in structure.index[structure["access"] == access] if t in first.index]
        if not members:
            continue
        top = position
        for template in sorted(members, key=lambda t: -first[t]):
            rows.append((template, position))
            position += 1
        groups.append((access, top, position - 1))
        position += 1.6  # room for the next group's label
    y_of = dict(rows)
    rng = np.random.default_rng(0)

    with plt.rc_context(headline_rc()):
        fig, axes = plt.subplots(1, len(baselines), figsize=(TEXT_IN, 0.75 + 0.15 * position), sharey=True,
                                 squeeze=False)
        for ax, baseline in zip(axes[0], baselines):
            own = classified[classified["baseline"] == baseline]
            ax.axvspan(1 - threshold, 1 + threshold, color=CLASS_COLORS["no benefit"], alpha=0.18, linewidth=0)
            ax.axvline(1, color=HEADLINE_MUTED, linewidth=0.6)
            for access, top, bottom in groups[1:]:
                ax.axhline(top - 1.3, color=HEADLINE_RULE, linewidth=0.8)
            y = own["template"].map(y_of).to_numpy() + rng.uniform(-0.22, 0.22, len(own))
            bound = (own["kind"] != "exact").to_numpy()
            colors = own["class"].map(CLASS_COLORS).to_numpy()
            ax.scatter(own["rate_ratio"][~bound], y[~bound], s=9, color=colors[~bound], edgecolor="white",
                       linewidth=0.3, zorder=3)
            ax.scatter(own["rate_ratio"][bound], y[bound], s=9, facecolor="white", edgecolor=colors[bound],
                       linewidth=0.7, zorder=3)
            means = own.groupby("template")["rate_ratio"].apply(geomean)
            ax.scatter(means, means.index.map(y_of), marker="|", s=70, color=HEADLINE_INK, linewidth=1.3, zorder=4)
            for access, top, bottom in groups:
                members = own[own["template"].map(structure["access"]) == access]
                ax.text(0.01, top - 0.8, f"{access.capitalize()}: {geomean(members['rate_ratio']):.2f}× (geo. mean)",
                        fontsize=6.8, fontweight="semibold", color=HEADLINE_INK, ha="left", va="center", zorder=5,
                        bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.8},
                        transform=ax.get_yaxis_transform())
            _ratio_x_axis(ax, min(own["rate_ratio"].min() / 1.4, 1 - 2 * threshold),
                          max(own["rate_ratio"].max() * 1.4, 1 + 2 * threshold))
            ax.set_xlabel(f"Result arrival rate of {hero}, relative to {baseline}", labelpad=2)
            ax.grid(True, axis="x", color=HEADLINE_RULE, linewidth=0.6)
            ax.set_axisbelow(True)
        labels = [f"{t}  {structure.loc[t, 'shape']} · {structure.loc[t, 'patterns']} TP" for t, _ in rows]
        axes[0][0].set_yticks([y for _, y in rows], labels)
        axes[0][0].tick_params(axis="y", length=0)
        axes[0][0].set_ylim(position - 1.2, -0.6)
        _class_legend(fig, [label for label in CLASSES if (classified["class"] == label).any()])
        fig.tight_layout(pad=0.25, w_pad=1.2)
        save_figure(fig, out)
