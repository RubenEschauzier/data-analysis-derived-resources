"""SolidBench: the rerun of 2026-11-25 (engine of 2026-11-25, warm-up 1) against the run of 2026-11-18 (engine of
2026-11-16, no warm-up), per configuration; and derived full with extended blocks + bound composites against derived
full in the rerun (their overhead, as both are no-ops on SolidBench's templates).

Per query instance (name#id) jbr's query-times.csv has the mean time over the replications, the result count, and
whether it errored (timeout or crash). Compared over the instances both runs completed without error: the geometric
mean of the time ratios, the median ratio, how many got faster or slower by more than 20%, and instances whose result
count differs (a correctness check: the data is the same).

Usage: python compare_solidbench_runs.py <dir with new/combination_N and previous/combination_N>
"""
import csv
import math
import re
import statistics as st
import sys
from pathlib import Path

base = Path(sys.argv[1])


def load(run):
    configs = {}
    for comb in sorted((base / run).glob('combination_*')):
        config = re.search(r'config-solid-([a-z-]+)\.json', (comb / 'jbr-experiment.json').read_text()).group(1)
        rows = {}
        with (comb / 'query-times.csv').open() as f:
            for row in csv.DictReader(f, delimiter=';'):
                rows[f"{row['name']}#{row['id']}"] = {
                    'time': float(row['time']),
                    'results': int(float(row['results'] or 0)),
                    'error': row['error'] == 'true',
                    'requests': float(row['httpRequests'] or 0),
                    'first': float(row['timestamps'].split()[0]) if row['timestamps'] else math.nan,
                }
        configs[config] = rows
    return configs


def compare(a, b):
    """b against a, over the instances both completed."""
    both = [q for q in a if q in b and not a[q]['error'] and not b[q]['error']]
    ratios = [b[q]['time'] / a[q]['time'] for q in both if a[q]['time'] > 0]
    req = [b[q]['requests'] / a[q]['requests'] for q in both if a[q]['requests'] > 0]
    return {
        'both': len(both),
        'errors': (sum(r['error'] for r in a.values()), sum(r['error'] for r in b.values())),
        'geo': math.exp(st.mean(math.log(r) for r in ratios)),
        'median': st.median(ratios),
        'faster': sum(r < 1 / 1.2 for r in ratios),
        'slower': sum(r > 1.2 for r in ratios),
        'req': st.median(req) if req else math.nan,
        'total': (sum(a[q]['time'] for q in both) / 1000, sum(b[q]['time'] for q in both) / 1000),
        'differ': [q for q in both if a[q]['results'] != b[q]['results']],
    }


previous, new = load('previous'), load('new')
print('Rerun (2026-11-25) against the run of 2026-11-18, per configuration (ratio < 1: the rerun is faster)\n')
print(f"{'configuration':48} {'n':>3} {'errors':>9} {'geo':>5} {'median':>6} {'faster':>6} {'slower':>6} "
      f"{'requests':>8} {'total s':>15}  results differ")
for config in previous:
    c = compare(previous[config], new[config])
    print(f"{config:48} {c['both']:>3} {c['errors'][0]:>4}→{c['errors'][1]:<4} {c['geo']:>5.2f} {c['median']:>6.2f} "
          f"{c['faster']:>6} {c['slower']:>6} {c['req']:>8.2f} {c['total'][0]:>7.0f}→{c['total'][1]:<7.0f}  "
          f"{len(c['differ'])} {' '.join(c['differ'][:4])}")

print('\nRerun, every configuration against derived full (adaptive-derived-resources)\n')
ref = new['adaptive-derived-resources']
print(f"{'configuration':48} {'n':>3} {'errors':>9} {'geo':>5} {'median':>6} {'faster':>6} {'slower':>6} "
      f"{'requests':>8} {'total s':>15}  results differ")
for config, rows in new.items():
    if config == 'adaptive-derived-resources':
        continue
    c = compare(ref, rows)
    print(f"{config:48} {c['both']:>3} {c['errors'][0]:>4}→{c['errors'][1]:<4} {c['geo']:>5.2f} {c['median']:>6.2f} "
          f"{c['faster']:>6} {c['slower']:>6} {c['req']:>8.2f} {c['total'][0]:>7.0f}→{c['total'][1]:<7.0f}  "
          f"{len(c['differ'])} {' '.join(c['differ'][:4])}")

print('\nExtended blocks + bound composites against derived full, per template (geometric mean of the instance ratios)')
ext = new['adaptive-derived-resources-extended-bound']
templates = sorted({q.split('#')[0] for q in ref})
for template in templates:
    qs = [q for q in ref if q.startswith(template + '#') and not ref[q]['error'] and not ext[q]['error']]
    if qs:
        g = math.exp(st.mean(math.log(ext[q]['time'] / ref[q]['time']) for q in qs))
        print(f"  {template:28} {len(qs)} instances  {g:5.2f}  (derived full mean {st.mean(ref[q]['time'] for q in qs) / 1000:6.2f} s)")
