# Derived-resource benchmark analysis

## TODO

- Full run with a cache in front of the servers. Likely helps traversal-only most, since it serves
  static files. This is the other end of the caching continuum: no caching is the best case for an
  endpoint; a plain caching proxy is the best case for static files (endpoints have their own
  methods, such as sub-query caching).
  Actually the cache should probably be for static files only and then a cache on virtuoso too. 
  Same size.
- Default ends at ~2400 ms on some queries with fewer results than derived / stems. Why does it stop
  there instead of running into the timeout?
- Why do runs miss rows without timing out? E.g. q08 #1, #2 and #4 at pod size 4×: both
  configurations end well within the timeout with 3-7 of 16-18 reference rows.
- Query structure on SolidBench: `structure.py` covers FedShop; SolidBench needs its templates as `.sparql`
  files (and has longer paths, where shape may matter more than on FedShop).
- A website with the full analysis, next to the paper: per template and per instance views (arrival curves,
  classes, structure, load), filterable by configuration and benchmark. The paper keeps the condensed figures.
- Add this (or something like this) to results:
B4b shows that binding a trickling seed is not uniformly bad: at σ ≥ 1 it is 2–9× faster than sending the composite whole, at σ = 0.1 about 2.5× slower. Our rule never binds trickling seeds, which is the right choice on our workloads, where the stars have σ ≈ 0.1–0.6 and only 1–2% of the star is touched. Deciding when a trickling seed should be bound, for example from an estimate of σ, is future work.



Compares SPARQL query-execution runs from two or more engine configurations over
the same set of query templates: does each configuration return the *same
answers*, and how fast does it get there?

## Where things are

```
experiments/                       local only (ignored by git): one folder per experiment
  <experiment>/                      fedshop-full, fedshop-pod-size, fedshop-n-pods, fedshop-micro, solidbench
    data/<date>/                       the run's raw output, as downloaded from the VM
    output/<date>/                     what the analysis scripts wrote for that run
    superseded/{data,output}/<date>/   runs that a later one replaced, kept for reference
archive/
  output-data-old/                 tracked: the outputs and data of the first analysis versions (v3-v5)
  in-progress-<date>*/             partial downloads of runs that were still going (ignored by git)
src/analysis/, *.py                the analysis code; every script takes its input and --out-dir as arguments
notes/                             investigation notes and their scripts
```

The folder of a run is named by the date its run started. A new run of an experiment goes to
`experiments/<experiment>/data/<date>/`; the run it replaces moves to `superseded/` (move it, do not delete it).
Example: `.venv/bin/python headline.py --out-dir experiments/fedshop-full/output/2026-12-04/headline-vs-pattern-only ...
--config "pattern-only=experiments/fedshop-full/data/2026-12-04/combination_1/query-executions.csv"`.

## Layout of the code and the first analysis

```
data/                              raw benchmark output, one file per engine
  query-results-raw-<engine>.json    <engine> is taken from the filename
src/analysis/
  config.py                        paths + the validated chart palette
  loading.py                       raw JSON -> one tidy row per query run
  aggregate.py                     two-stage collapse: median over replications,
                                   geometric mean over instances
  heterogeneity.py                 do the instances of a template behave alike?
  correctness.py                   result-count and result-hash agreement
  completion.py                    completion rates, PAR-2, matched timing,
                                   progress, setup-vs-streaming decomposition
  performance.py                   per-template timing summary + error breakdown
  plots.py                         per-template comparison figures
main.py                            runs everything, writes output/
output/
  tables/*.csv, *.md               every table, machine- and human-readable
  figures/                         one PDF per figure, light theme, grouped as
    per-template/                    per-metric bars, facets and single layouts
    per-instance/                    every instance drawn separately
      arrival/                         result-arrival curves per template, one
                                       panel per instance (log + linear)
    completion/                      how runs ended, result-arrival curves
    heterogeneity/                   variance share, speedup scatter
  report.md                        all tables + figure paths in one document
```

## Running

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

### From a jbr output tree

jbr writes `combination_<N>/query-results-raw.json`; `extract` renames those to
`query-results-raw-<config>.json`. The combination index only means something
together with the experiment's factor order, so pick the preset that matches it
(or pass `--names` in combination order):

| preset | configurations, in combination order |
| --- | --- |
| `solidbench` (default) | adaptive-derived-resources, default, adaptive, …-composite-only, …-no-chain, …-individual-requests, …-pattern-only |
| `solidbench-2026-11` | the `solidbench` set, then …-no-priority and …-extended-bound (the rerun of 2026-11-25 on) |
| `solidbench-2026-12` | adaptive-derived-resources (now with extended blocks and bound composites), default, adaptive, …-pattern-only (from 2026-12-02) |
| `solidbench-reduced` | adaptive, adaptive-derived-resources, adaptive-derived-resources-pattern-only, default |
| `fedshop` | derived, derived-pattern-only, adaptive-only, derived-no-prio, default |
| `fedshop-tracking` | derived, derived-pattern-only |

```bash
PYTHONPATH=src .venv/bin/python -m analysis.extract \
  --source <jbr-output-dir> --dest data-<name>/extracted --preset fedshop
.venv/bin/python main.py --data-dir data-<name>/extracted --out-dir output-<name>-analysis
```

`--timeout-ms` (default 180000) is the engine query timeout: it separates a
timeout from a crash and sets the PAR-2 penalty. The data-v3..v5 runs used 300s,
so re-run those with `--timeout-ms 300000`.

### Headline figures

`headline.py` draws the figures a paper leads with: result arrival over the whole
workload against one baseline configuration. Time is divided per instance by the
baseline's total time, so 1× is where the baseline ends; the line is the median over
instances (each the median over its repetitions) and the band the lowest to highest of
the per-repetition curves, i.e. run-to-run noise. `headline.pdf` is the lead figure
(one highlighted configuration, `--hero`, with its gain over the baseline written on
it); `arrival*.pdf` are the plainer variants and `milestones.pdf` the per-instance
scatter. When the input records CPU time per run (SolidBench's raw JSON: engine and Solid
server), `cost.pdf` plots speedup against CPU time, both relative to the baseline, over the
instances where nothing timed out (`--timeout-ms`). `cost-milestones.pdf` keeps every instance: per instance,
the speedup to the first 10%, half and the whole answer against CPU time, one panel per milestone,
for the hero; instances where a repetition timed out are hollow (CPU spent until the timeout). FedShop's
raw JSON counts the engine as client and CSS plus the known and discovered SPARQL endpoints as server
(not the measuring proxy). `load.pdf` (box plots per configuration) and `load-vs-work.pdf` (per instance,
against the baseline) separate the servers' average load, server CPU seconds / execution time in cores, from
their total work, server CPU seconds: a configuration that ends sooner can do less work at a higher load.
`load.csv` also has the peak load (each server component's highest 50 ms sample, summed); it is left out of
the figures as the components hit their two-core limit in nearly every run. It reads FedShop's `query-executions.csv` or `query-results-raw.json` and SolidBench's raw JSON. **Give
FedShop's `query-results-raw.json` to get the CPU, cost and load figures** (2026-12-08): the CSV has the same arrival
times and gives identical speedups, but no `server_cpu_ms`/`client_cpu_ms`, so the CPU figures are left out. SolidBench
has no reference answer, so there the row count most configurations agree on is used.

```bash
E=data-<name>/extracted/query-results-raw
.venv/bin/python headline.py --out-dir output-<name>/headline --baseline "traversal only" \
  --config "traversal only, default join=$E-default.json" --config "traversal only=$E-adaptive.json" \
  --config "pattern-only=$E-adaptive-derived-resources-pattern-only.json" \
  --config "derived full=$E-adaptive-derived-resources.json"
```

Configuration names are fixed (they set the colours): traversal only, default join;
traversal only; pattern-only; derived full; composite-sources; FedX. (`final configuration`, the old name of
composite-sources, still gets its colour, for older commands.)

A `headline-vs-<x>` output shows only x and the configurations faster than x, so x is the
slowest line on the graph. Exception (2026-12-09): `headline-vs-pattern-only` always includes traversal only too,
to show where plain traversal ends against pattern-only.

**Hard and easy queries (added 2026-12-02).** `--split-by <name>` also writes every figure for
hard and easy query templates apart, into `<out-dir>/hard` and `<out-dir>/easy`, so the many
short instances don't weigh as much as the long ones in the medians and geometric means. A
template is hard if the median time of `<name>` over its executions is at least `--split-ms`
(default 10 s). Templates are split, not instances: an instance classed by its own time would
carry its noise into the speedups (regression to the mean). Classing by one fixed configuration
keeps the groups the same in every `headline-vs-<x>` folder. On fedshop-full 2026-11-30 with
`--split-by pattern-only`, the easy templates are q02, q05, q09, q10 and q11 (pattern-only
medians 0.5–5 s) and the rest are hard (18–40 s).

`headline-updated.pdf` (added 2026-12-02) is the lead figure with line and band made from
the same curves. In `headline.pdf` the line is the median over instances of per-instance
medians, while the band spans the per-repetition curves (the median over instances within
each repetition); medians do not commute, so the line could leave its own band (pattern-only
at FedShop ×0.5 pods: 15 of 600 points, by up to 4.8 points). In `headline-updated.pdf` the
line is the median of the per-repetition curves, so it always lies inside the band, the
"× sooner" gains are read off that line, and each band runs until its slowest repetition
has the whole answer instead of being cut where the line gets there. `summary.csv` and the
`arrival*` figures still use the per-instance median line.

**Paired speedups (2026-12-02).** The gains to quote are in `paired.csv`: per instance, the
geometric mean over repetitions of the time to the first result, the first 10%, half and the
whole answer, and to the end of the query; speedup = baseline / configuration per instance;
then the geometric mean over instances, with a 95% bootstrap interval over instances, how many
got faster, the median and the largest ("up to"). Instances only the baseline did not reach
(timeouts) are counted at the timeout in `at_least`, a lower bound. `speedups.pdf` shows the
hero's per-instance speedups, sorted. `headline.pdf` and `headline-updated.pdf` are labelled
with these paired gains and have no arrows; `headline-crossings.pdf` keeps the old labels.
*Why:* the old labels were the ratio of where the two median curves reach a level. That is the
median over instances of the time to the level, per configuration, so the ratio compares the
middle instance of one configuration with the middle instance of another. When a configuration
speeds up part of the workload, its times split into an early and a late group and the ratio
jumps to the gap between them once the middle instance changes group: FedShop, final
configuration against pattern-only, read 2.4× to the first 10%, while paired it is 1.35×
(about 3× on the 25 instances it speeds up, 0.96× on the other 53).

**`headline-workload.pdf` (2026-12-02)** keeps a workload arrival curve whose gaps are these
paired speedups. It aggregates along time instead of along the share: for every level of the
answer (the first result, then 0.25% steps to the whole answer), the geometric mean over
instances of the time to that level, each instance's time being the geometric mean over its
repetitions divided by the baseline's geometric-mean total time for that instance. As the
baseline's time cancels out per instance, the horizontal gap between two curves at a level is
the geometric mean of the per-instance speedups, so the arrows have the length of the gain they
are labelled with; the band is the lowest to highest of the per-repetition curves. Levels an
execution never reached count at the timeout (`--timeout-ms`), and a gain is labelled "≥" when
the baseline missed the level somewhere. The time axis ends just after the last curve.

### Query classes

`classes.py` (same `--config` as `headline.py`, `--baseline` required) splits the instances into
*slower*, *no benefit* and *faster* per configuration against the baseline, by result arrival
rate: reference rows / time from the query's start to the row completing the answer, geometric
mean over repetitions; ±10% (`--threshold`) is no benefit. The numerator is the reference, not the
rows delivered, so a run that sends a few rows and stalls does not get a high rate; a run that never
completes the answer counts at the timeout (rate is an upper bound), and an instance whose bound
does not settle its class is *undetermined*. A run with the whole answer that does not terminate is
not censored. With equal references the rate ratio equals the paired speedup to the whole answer.
`class-rates-<config>.pdf` has box plots per class of both rates, `class-ratios-<config>.pdf` of their ratio
(two separate figures since 2026-12-09; they were panels (a) and (b) of `class-rates-<config>.pdf`),
`class-by-template.pdf` the class counts per template, `classes.md` the tables.

### Query structure

`structure.py` (`--config` as `headline.py`; `--baseline` repeatable, `--hero`, `--queries` a folder of
`<template>.sparql`) relates each template's structure to the hero's gain. Templates are
grouped by how the engine reaches their data: *class enumeration* (a variable constrained only by `rdf:type`
that no seed IRI reaches), else *backlinks* (a pattern reached only through its object, such as
`?page fs:listingOf <Product>`), else *forward* (everything reached by following outgoing links from the
seed IRIs). SERVICE blocks are ignored: only half the shops and review sites have a known endpoint. Shape (star, path, star + path, snowflake,
cyclic, disconnected) and size are secondary traits; on FedShop they do not separate the gains, the access
pattern does. `structure.pdf` has every instance's rate ratio (as `classes.py`) per access pattern, one panel per
baseline; `structure-shapes.pdf` the same per shape, with a sketch of each; `structure-templates.pdf` per template,
grouped by access pattern; `structure.md` and the CSVs have the tables.

```
.venv/bin/python structure.py --out-dir output-<name>/structure \
  --queries ../../querying-derived-resources/fedshop-discovery/experiments/bsbm/discovery/queries \
  --config "traversal only=$E-adaptive-only.json" --config "pattern-only=$E-derived-pattern-only.json" \
  --config "derived full=$E-derived-extended-bound.json" \
  --baseline "traversal only" --baseline pattern-only --hero "derived full"
```

### Scaling

`scaling.py` compares one configuration (`--hero`) with `--baseline` along a sweep (pod size, number
of pods) laid out as `<prefix><value>/combination_<i>/query-executions.csv`; `--config "name=<i>"`
maps names to combinations, `--variable` names the x-axis. Each point regenerates the workload, so an
instance is not the same query at the next point: everything is computed within a point and only
compared across points (per template where a line is followed). `scaling.pdf`: the paired speedups to the
first 10%, half and whole answer, with 95% bootstrap intervals (the geometric mean times per configuration
are in `summary.md`). `scaling-classes.pdf`: the classes of `classes.py` per point.
`scaling-class-rates.pdf`: per class, both configurations' result arrival rates and their ratio along the
sweep (as `class-rates-*.pdf`; the class is set per point, so each box holds that point's instances).
An instance is *undetermined* when neither run completes the answer (both censored): at pod size 4× three
q08 instances end within the timeout with 3-7 of 16-18 reference rows in both configurations.
`scaling-templates.pdf`: per template its geometric mean rate ratio along the sweep, coloured by its
class at `--reference-point`.

    python scaling.py --sweep experiments/fedshop-pod-size/data/2026-12-04 --variable "Pod size" \
        --config "pattern-only=1" --config "derived full=2" --baseline pattern-only --hero "derived full" \
        --out-dir experiments/fedshop-pod-size/output/2026-12-04/scaling

A sweep of shares (the fraction of publishers with an endpoint, 0 to 1) takes `--share-axis` (2026-12-08): a linear
x axis in percent that includes 0, instead of the log axis in × that pod size and number of pods use. *Why:* the
log axis dropped the point at 0 (matplotlib ignores a non-positive limit) and labelled shares as "0.25×".

### Changes of 2026-12-09

* `scaling.py --panel` also writes `scaling-panel.pdf` (`plot_scaling_panel`: a quarter of the text width, the lower
  bound `at_least`, y range fixed at 0.85-2.8× so four panels compare, shares as plain percentages with "(%)" on the
  axis label, no legend) and `scaling-legend.pdf` (`plot_scaling_legend`: the milestones as one row a text width
  wide). The paper's scaling figure is four of these in a row (pod size, number of pods, endpoint fraction against
  pattern-only and against traversal-only) under one legend. The pod-size and number-of-pods folders were regenerated
  with combination 2 named composite-sources and the axes named "Store size" and "Number of stores" (the paper's
  words); the endpoint-fraction folders with "Endpoints" and, against traversal only, the baseline named
  traversal-only. Numbers unchanged. *Why:* the paper is two-column, and at 4× pods pattern-only times out on 23 of
  80 instances (composite-sources on none), so the plain speedup (1.45×, over the 57 instances both complete) hid
  most of the gain; the lower bound is 1.84×.

* fedshop-full `2026-12-04` headline folders (`headline-vs-default`, `-vs-adaptive-only`, `-vs-pattern-only`) redrawn
  with the final configuration (combination 2) named **composite-sources** and derived full (combination 0) left out,
  so the lead figure against traversal only has three lines. *Why:* the paper names the final configuration
  composite-sources, and derived full is not a configuration it presents. `headline.py` now takes `composite-sources`
  as the default hero (same colour slot as before); the numbers are unchanged (paired speedups identical to the old
  final-configuration rows). `headline-vs-pattern-only` also includes traversal only (see the exception under
Headline figures), so it has three lines as well. Command, per folder with its baseline and the configurations from it upwards:

      E=experiments/fedshop-full/data/2026-12-04/extracted/query-results-raw
      .venv/bin/python headline.py --out-dir experiments/fedshop-full/output/2026-12-04/headline-vs-adaptive-only \
          --baseline "traversal only" --split-by pattern-only --config "traversal only=$E-traversal-only.json" \
          --config "pattern-only=$E-pattern-only.json" --config "composite-sources=$E-final-configuration.json"

* fedshop-full `2026-12-04` classes folders (`classes-vs-default`, `-vs-adaptive-only`, `-vs-pattern-only`) redrawn
  the same way as the headline folders: combination 2 named composite-sources, derived full left out, and
  traversal only included in `classes-vs-pattern-only`. `classes.py` now writes the arrival rates per class
  (`class-rates-<config>`) and the rate ratio per class (`class-ratios-<config>`) as two separate figures, each a column
  wide; the ±10% band and the hollow-dot bound, which panel (b)'s title explained, are now in the ratio figure's legend.
  *Why:* the user wanted the two panels as separate figures. The class counts and ratios are unchanged (`classes.csv`
  rows identical to the old final-configuration rows). Commands as for the headline folders, without `--split-by`.
* SolidBench `2026-12-04` headline folders (`headline-vs-default`, `-vs-adaptive-only`, `-vs-pattern-only`) redrawn:
  derived full (combination 0, with extended blocks and bound composites) named composite-sources; the default join left
  out of vs-adaptive-only and vs-pattern-only (it remains in vs-default, where it is the baseline), traversal only kept
  in vs-pattern-only; each folder now also has the load panels as separate figures (`load-load.pdf`, `load-cpu-s.pdf`,
  from `plot_load_panels`) next to the combined `load.pdf`; titles say SolidBench (they said FedShop). *Why:* the user
  wanted the load panels separate and no default join in the load figure. Numbers unchanged (paired speedups identical
  to the old derived-full rows; load identical to `paper/headline-vs-pattern-only`). Inputs: `data/2026-12-04/extracted`
  (`-default`, `-adaptive`, `-adaptive-derived-resources-pattern-only`, `-adaptive-derived-resources`), `--title
  "SolidBench: ..."`, no split.
* Endpoint-fraction fraction 1: the final configuration (combination 2) was **rerun** on the axes VM (9 Dec 10:29-12:09,
  same generation, same overrides, `rerun-c2-fraction1-2026-12-09.sh`) and the rerun replaces the anomalous run in
  `data/2026-12-04/output-1/combination_2`; the anomalous run is kept in
  `superseded/data/2026-12-04-fraction1-c2-anomalous/`. Rerun: 234/234 complete (anomalous: 221), sum of times 4,195 s
  (21,965 s), main Virtuoso 12.9 s CPU per execution (168 s; pattern-only 10 s). So the anomaly below did not
  recur: it was a fault of that run, cause still unknown. All endpoint-fraction figures regenerated with combination 2
  named composite-sources: `scaling`, `scaling-vs-traversal-only`, `scaling-vs-default` (commands as in the
  2026-12-08 entry with `composite-sources=2` and `--hero composite-sources`), `fraction-<x>` for every fraction
  (new: `fraction-1`; `headline.py --baseline pattern-only` with traversal only from fraction 0, combination 3, as
  the vs-pattern-only rule asks) and `structure-x<x>` (new: `structure-x1`). Composite-sources vs pattern-only, whole
  answer: 1.02/0.99/0.99/1.10/**1.21×** at 0/0.25/0.5/0.75/1 (half the answer 0.99/0.99/1.09/1.25/1.39×); vs traversal
  only 1.94× at fraction 1 (whole answer); vs default lower bound 8.3× at fraction 1.
* Endpoint-fraction axis complete: fraction 1 downloaded, the run renamed from `2026-12-04-partial` to
  `experiments/fedshop-endpoint-fraction/data/2026-12-04` (figures in `output/2026-12-04`; the partial figures moved
  to `superseded/output/2026-12-04-partial`). The three scaling folders were regenerated with `--reference-point 1`
  (commands as in the 2026-12-08 entry, with the new paths). **Fraction 1 is anomalous:** the final configuration
  times out on 89 of 234 executions (q01, q03, q04, q06, q12, q13, q14, q16), already from its first warm-up query,
  while pattern-only has none. The main (discovered) Virtuoso sits at its two-core limit: 168 s CPU per execution
  against 10 s for pattern-only and 23 s for the final configuration in fedshop-full. The workload matches fedshop-full
  (pattern-only within a second per template; the final configuration sends the same number of SPARQL requests,
  ~1,260 on q01) and the engine configuration matches fraction 0.75. There are no request errors or aborted requests;
  the main Virtuoso logged "No Web Server threads available" 82 times (pattern-only 8). The cause is not yet known, so
  the 100% point (final configuration vs pattern-only 0.72× to the whole answer) does not yet reflect the method.
* fedshop-full `2026-12-04` now has the `main.py` analysis (`figures/`, `tables/`, `report.md`, with the result-arrival
  curves on a log and a linear axis) next to its headline, classes and structure folders. The five combinations were
  extracted as `--names derived-full pattern-only final-configuration traversal-only default` into
  `data/2026-12-04/extracted`. The FedX baseline (combination 5, finished 8 Dec) is not downloaded yet.

### Changes of 2026-12-08

* `scaling.py`: `--config "NAME=COMBINATION@POINT"` takes a configuration from one point and uses it at every point,
  and `--lower-bound` plots the lower-bound speedup (`at_least`: instances only the baseline never completes count at
  the timeout) with a 95% bootstrap interval (`at_least_low`/`at_least_high`, new in `paired_speedups`). The
  endpoint-fraction axis now has `scaling-vs-traversal-only/` and `scaling-vs-default/` next to `scaling/` (against
  pattern-only), with traversal only and default from fraction 0 (combinations 3 and 4, run only there):

      python scaling.py --sweep experiments/fedshop-endpoint-fraction/data/2026-12-04 \
          --variable "Endpoint fraction" --share-axis --reference-point 1 \
          --config "traversal only=3@0" --config "final configuration=2" --baseline "traversal only" \
          --hero "final configuration" --out-dir experiments/fedshop-endpoint-fraction/output/2026-12-04/scaling-vs-traversal-only
      # default: --config "default=4@0" --baseline default --lower-bound, out-dir .../scaling-vs-default

  *Why:* the axis needs the traversal baselines, not only pattern-only. Running them once is valid: the data and
  queries are the same at every fraction (the vary script's fingerprint), and neither configuration sends a SPARQL
  request to a publisher's endpoint (`discoveredSparql` is 0 in every execution at fraction 0 and in fedshop-full;
  their SPARQL goes to the known endpoints only). Against default the lower bound is the number to read: default
  never completes 58 of the 78 instances, so the speedup over the 20 it completes (1.2-1.3× to the whole answer)
  leaves out where the gain is; the lower bound is 4.1× at fraction 0 rising to 7.0× at 0.75. Against traversal
  only every instance completes in both: 0.96× at fraction 0 rising to 1.63× at 0.75 (whole answer). Fraction 1 is
  still running; regenerate with it and `--reference-point 1` once downloaded.

* `headline.py`: when every instance has a configuration that times out (the `hard` split against the default join,
  where traversal only never finishes them), the CPU figures are left out for that group instead of failing
  (`NoUntimedInstances`). `plot_cost` no longer fails when a geometric mean lies just outside the range of the
  per-repetition values (medians do not commute): the bar is then drawn with length 0 on that side.
* `micro.py`: B4b and B4c have one row of panels per σ (their points differ in σ as well as in the knob on the x axis;
  before, all σ were drawn as one zigzag line); B2 shows σ up to 8; thousands on the x axis are written 1k, 20k;
  `_save` is now `save_figure` (renamed in `analysis.headline`).
* Pod-size and number-of-pods figures name the second configuration "final configuration" (combination 2 is
  `derived-extended-bound`); the earlier figures called it "derived full".
* Structure figures (`structure.py`, as in the section above) for more than the FedShop-full pair of baselines:
  `structure-vs-default` (final configuration against traversal only with the default join, its own figure because
  three panels overlap their axis labels), `structure-derived-full` (hero derived full against traversal only and
  pattern-only), and `structure-x<point>` per point of pod-size, number-of-pods and the endpoint-fraction axis
  (final configuration against pattern-only). Each has the access pattern (`structure.pdf`), the shape
  (`structure-shapes.pdf`) and the per-template (`structure-templates.pdf`) figure. Reason: only one structure run
  existed, so how the gain depends on the kind of query could not be compared across baselines or scale.
* SolidBench `structure/` has the shape figure only (`structure-shapes.pdf`, 15 templates: discover 1-8, short 1-7;
  the complex templates were not run and do not parse). The access-pattern figures were deleted: SolidBench templates
  hold no seed IRI (the pod is supplied as the source), so the parser labels every template class enumeration or
  backlinks, which is an artefact. The snowflake group is one template (short-3, 57× over traversal only).
* `headline.py`: new `requests.pdf` (HTTP requests per instance against the baseline for every configuration, and the
  hero's request ratio against its speedup to the whole answer) and `requests.csv`/`requests-per-instance.csv`, from the
  `httpRequests` count of the raw JSON. `cost.pdf` now has three panels: the geometric means over the instances
  where nothing times out (as before), over all instances (timed-out ones included, so speedups are lower bounds and CPU
  is measured up to the timeout), and the hero per instance over all instances (filled: a timeout). Reason: the
  untimed instances are the easy ones, so the CPU figure alone understated the saving (all instances: server CPU
  0.33-0.38× of traversal only on FedShop-full). `cost-all.csv`, `cost-per-instance-all.csv` have the numbers.
  Note: the request count falls 77% (geometric mean 0.23× for pattern-only) but it explains the time to the query's
  end (correlation of the logs 0.93-0.94) much better than the time to the whole answer (Spearman 0.46-0.58): q06, q12 and q13 send
  0.1× the requests and are not faster.
* `micro.py`: B5 is one figure, `b5.pdf` (speedup to the whole answer over pattern-only against the number of pods,
  columns the query series, rows σ, the link shapes pooled as a median with each shape a dot), instead of 8 figures
  of 9 panels. Reason: fan-out, chain and tree gave the same times at every σ and pod count (derived full 1.5-20×
  faster than pattern-only, more with more pods), so the shape panels said one thing nine times. The earlier figures
  are in `experiments/fedshop-micro/output/2026-12-07/b5-by-shape/`. B3 and B4b: single-run noise (5 executions per
  point) is the likely cause of zigzags at some points; they are not read as effects.
* `micro.py`: two paper figures, each one column wide (VLDB two-column) with two panels side by side on a shared
  log y axis, whole answer only (the per-milestone `b2-speedup` etc. have 9-12 panels each).
  `micro-selectivity-locality.pdf`: (a) B2, derived full over pattern-only against σ, one line per query series;
  (b) B3, derived full and derived full + extended blocks over pattern-only against the share of hops to another
  pod, to the whole answer (solid) and to the first result (dotted): extended blocks give the first result 12-14×
  sooner up to h = 0.75 but the whole answer only about 1.2× sooner, so the whole answer alone hides that gain. `micro-bound-composites.pdf`: (a) B4b, the bind-trickling arm over derived full against the number of seed
  documents, one line per σ (the rule's arm is about 1 everywhere, so it is left out); (b) B4c, the rule's arm
  (threshold 500) and the no-threshold arm over derived full against the seed's size, σ = 1 solid and 0.1 dashed. Speedup 1 is dashed, the faster/slower halves are tinted.
  Panel explanations go in the caption. The spread of the executions is not drawn (tried as bands and as whiskers;
  unreadable where lines lie close together): the slowest execution is within 1.4× of the fastest everywhere except
  the no-threshold configuration in B4c, which has single executions up to 12× slower than its median at 1k-10k
  values (see `b4c.csv`). Reason: the per-milestone figures were too large for the paper; a first
  four-panel `micro-condensed.pdf` (2026-12-08) was replaced because the paper is two-column. Regenerate once the
  nine new points (B2 constant and mixed at σ = 2, 4, 8; B4c σ = 0.1 at n = 250, 500, 50,000) are downloaded.

## Adding an engine

Drop another `data/query-results-raw-<engine>.json` in place and re-run. Engines
are discovered from the filenames, the tables grow a column group per engine,
and the figures grow a series. `default` is the baseline for every ratio column
when present, otherwise the alphabetically first engine. Verified end to end on
three engines.

Two caps, both of which raise rather than degrade quietly. Categorical hues come
from a fixed eight-slot order and are never cycled, so the per-metric figures
take up to 8 engines. The all-pairs forms - the arrival-curve small multiples
and the speedup scatter - cap at 3 series, because past three the palette cannot
hold separation under colour-vision deficiency; facet instead of seating a
fourth hue.

One thing to watch when a third engine arrives: `matched_timing` and
`startup_decomposition` intersect over *every* engine, so a template only counts
if all of them completed it. Adding an engine that fails somewhere new shrinks
the matched set for the comparisons that were already there - which is correct,
but it means a ratio can move without either of the original engines changing.
`instances_used` / `instances_total` is what tells you that happened.

## How agreement is decided

- **Errored runs are excluded from the comparison.** A run that errors still
  reports the partial result set it had reached, so its hash says nothing about
  correctness. Error rates are reported separately as `runs_ok` and in
  `output/tables/errors.md`.
- For each (template, instance) the *set* of result counts and the *set* of
  result hashes each engine produced across its replications are compared. Sets
  differ -> `MISMATCH`. An engine with no successful run -> `no data`.
- The `nondeterministic` column flags instances where an engine disagreed with
  *itself* across replications. A `MISMATCH` on such a row is not evidence that
  the engines compute different answers — an unordered `LIMIT` produces it too.
  Read those rows with the stable mismatches held apart.

## How the numbers are aggregated

The workload is 15 templates x 5 instances x 6 replications per engine. Those
two nestings are not the same kind of variation, so they are not collapsed the
same way. Every summary is **two-stage**:

1. **Median over the replications** of one instance. Replications of the same
   query differ by run-to-run noise, which a median absorbs.
2. **Geometric mean over the instances** of a template. Timings are
   ratio-scaled and right-skewed: an arithmetic mean is dragged by the slowest
   instance, and a second median would discard the slow instances rather than
   weigh them. The geometric mean is also the only mean that commutes with
   ratios — the geomean of the per-instance speedups equals the ratio of the
   geomeans — so the headline number and the per-query speedups cannot
   contradict each other.

Equal weight per instance at stage 2 is the point: an engine cannot shift a
template's summary by failing more often on the hard instance.

`per_template_performance` keeps the old single-stage `pooled_median` beside the
`geomean` on purpose. Where the two disagree, the template is a mixture of
instances rather than one query, and the heterogeneity tables say by how much.

## Instances of one template are not interchangeable

This is worth knowing before reading any template-level number. On
`interactive-discover-6` the five instance medians for `adaptive` are roughly
116s, 1.9s, 1.7s, 113s, 2.0s — a 66x range — and *which* instances are slow
differs per engine. Three views quantify it, in `heterogeneity.py`:

- `instance_variance.md` — `instance_share` is the fraction of log-scale
  variance lying between instances rather than between replications of one
  instance. Its median over the 33 (template, engine) pairs here is 0.85, and
  the between-instance spread exceeds the within-instance noise on 31 of them:
  more replications cannot narrow the uncertainty, because the uncertainty is
  not measurement noise.
  `spread_factor` (slowest / fastest instance) versus `run_noise_factor` (the
  spread within one instance) says the same thing in readable units.
- `instance_ratio_spread.md` — the engine comparison recomputed per instance.
  `straddles_break_even` marks the templates where the engines trade wins
  instance by instance — 12 of the 22 engine-template comparisons here — so the
  single ratio averages over a disagreement rather than reporting a direction.
- `winner_by_instance.md` — which engine is fastest on each individual
  instance, and whether the template's winner was unanimous. It is unanimous on
  2 of the 11 templates with a complete comparison.

`per_instance_time.csv` is the stage-1 frame itself, one row per
(engine, template, instance), for when a summary looks wrong and you want the
input.

## Figures

The per-metric comparisons are vertical grouped bar charts, written in two
layouts — `plot_all(df, layouts=...)` selects which are produced, both by
default:

- **`facets`** — one small-multiple panel per template, each on its own
  *linear* axis. This is the faithful bar chart: length encodes magnitude from
  zero, and per-panel scaling is what makes that possible when the workload
  spans 200ms to 180s. Magnitudes cannot be compared across panels by eye.
- **`single`** — every template on one shared *log* axis. Compact and directly
  comparable, but on a log axis the baseline is arbitrary, so bar *length* is
  not proportional to the value. Read the top edge; the figure says so on its
  face.

In both, the bar is the two-stage aggregate and the whisker spans the slowest
and fastest *instance* — not a quantile over runs. On several templates that
whisker is two orders of magnitude long, which is the most important thing on
the chart.

`per-instance/` draws every instance of every template separately, median over
replications, so a template-level bar can be checked against what it averages.
`instance-spread-time_ms` uses completed runs only, since a timeout's wall time is
the budget rather than a measurement. `instance-spread-delivered`,
`-throughput_per_s` and `-first_result_ms` use *every* run, timeouts included:
on a template no engine ever completes (`short-3`) the completed-only views have
nothing to draw, yet engines still differ in how much partial output they reach.
A hatched bar is one where no replication completed; an `x` on the baseline marks
an engine that ran the instance but has nothing positive to draw.

`heterogeneity/instance-variance-share` bars the between-instance share of
variance per template (a proportion on a fixed 0-1 scale, which is what a bar
chart is for).

Figures are written as light-theme PDF only. `plot_all(df, theme="dark")` still
renders the dark variant, suffixed `-dark`, if a slide deck needs it.

## Timing metrics

`time_ms` is wall time for the whole run. It decomposes into three phases, in
`startup_decomposition`:

| phase | column |
| --- | --- |
| start to first result | `to_first_result` |
| first to last result | `streaming_span` |
| last result to run end | `after_last_result` |

The middle phase is nearly empty in this dataset — the median gap between the
first and the last result is 1ms, so results arrive in a burst — and the time
that is not startup is spent *after* the last result (median 220ms, up to 177s).
An engine can therefore deliver every answer early and still finish late, which
`to_last_result` against the total is the only place that shows.

The phase durations are differences between aggregated absolute times rather
than aggregates of per-run differences: both the streaming span and the tail are
exactly zero on many runs, and a geometric mean cannot take a zero — dropping
those runs would systematically delete the fastest ones.
