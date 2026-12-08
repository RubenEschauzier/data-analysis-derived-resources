# SolidBench: result arrival against traversal only

## Suggested captions

`arrival.pdf`:

> Result arrival over the workload. For each of the 62 query instances, time is relative to the time traversal only takes for that instance (1 = traversal only ends); the y-axis is the share of the reference answer delivered. Lines show the median over instances (each instance: the median over 6 replications), bands the 25th–75th percentile.

`milestones.pdf`:

> Time to (a) the first row, (b) half the answer and (c) the whole answer per query instance, against traversal only (median over 6 replications, log scales). Points below the diagonal are faster than traversal only; hollow points on the top edge did not reach the milestone in most replications.

## Median normalized arrival curve

Times are fractions of traversal only's time for the same instance; `area` is the mean share delivered over log-time from 0.01x up to that time.

| configuration   |   instances |   time_to_10% |   time_to_50% |   time_to_90% |   time_to_100% |   share_at_baseline_time |   area |
|:----------------|------------:|--------------:|--------------:|--------------:|---------------:|-------------------------:|-------:|
| traversal only  |          62 |         0.431 |         0.489 |         0.528 |          0.541 |                        1 |  0.105 |
| pattern-only    |          62 |         0.291 |         0.298 |         0.318 |          0.326 |                        1 |  0.173 |
| derived full    |          62 |         0.291 |         0.31  |         0.322 |          0.322 |                        1 |  0.171 |

## Milestones against traversal only

Ratio = configuration / traversal only per instance (below 1 is faster).

| milestone       | configuration   |   instances |   not_reached |   faster |   geomean_ratio |   median_ratio |
|:----------------|:----------------|------------:|--------------:|---------:|----------------:|---------------:|
| First row       | pattern-only    |          62 |             0 |       38 |           0.845 |          0.773 |
| First row       | derived full    |          62 |             0 |       38 |           0.801 |          0.796 |
| Half the answer | pattern-only    |          62 |             0 |       38 |           0.792 |          0.844 |
| Half the answer | derived full    |          62 |             0 |       40 |           0.748 |          0.75  |
| Whole answer    | pattern-only    |          62 |             0 |       36 |           0.781 |          0.868 |
| Whole answer    | derived full    |          62 |             0 |       39 |           0.758 |          0.806 |

Left out (empty reference answer): interactive-short-2#0, interactive-short-2#1, interactive-short-2#2, interactive-short-2#3, interactive-short-2#4, interactive-short-6#2, interactive-short-6#3, interactive-short-6#4, interactive-short-7#0, interactive-short-7#1, interactive-short-7#2, interactive-short-7#3, interactive-short-7#4.
