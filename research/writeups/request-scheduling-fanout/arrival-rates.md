# Request scheduling at 8 and 16 root families per second

Shortest-prefix-first changed mean family makespan by less than 0.03% versus FCFS at all three rates. SPLIT increased it by 2.49% at 4/s, 2.66% at 8/s and 2.63% at 16/s. Individual families show a clearer difference between objectives. At 16/s, shortest-prefix-first reduced a family's own mean request latency while delaying its completion in 104 of 945 matched observations.

## Mean elapsed time

Times are simulated seconds. Each policy and rate pools 283,095 request observations, 11,195 sessions, 800 multi-child forks and 945 family observations across seeds 42–46. Family makespan runs from root arrival to the family's last completion. [Per-seed means and p99s](arrival-rate-seeds.csv)

| Root families/s | Policy | Request E2E | Session | Multi-child fork | Family makespan | Family change vs. FCFS |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 4 | FCFS | 3.4503 | 134.80 | 195.24 | 527.12 | — |
| 4 | Shortest prefix first | 3.4528 | 134.83 | 195.01 | 526.97 | −0.029% |
| 4 | SPLIT | 3.5332 | 137.86 | 198.81 | 540.22 | +2.485% |
| 8 | FCFS | 3.5192 | 136.81 | 197.16 | 532.12 | — |
| 8 | Shortest prefix first | 3.5212 | 136.85 | 197.24 | 532.05 | −0.013% |
| 8 | SPLIT | 3.6213 | 140.51 | 202.31 | 546.28 | +2.661% |
| 16 | FCFS | 3.5603 | 138.00 | 198.44 | 534.83 | — |
| 16 | Shortest prefix first | 3.5572 | 137.92 | 198.40 | 534.68 | −0.028% |
| 16 | SPLIT | 3.6415 | 141.09 | 203.23 | 548.89 | +2.629% |

Shortest-prefix-first finished families sooner on average in two of five seeds at 8/s and four of five at 16/s. SPLIT increased all four means in all ten new seed comparisons. Its per-seed increase in mean family makespan ranged from 2.41% to 2.83% at 8/s and from 2.20% to 2.95% at 16/s.

## Tail latency

Pooled p99 in simulated seconds. SPLIT had the lowest p99 fork duration and the highest p99 family makespan at both new rates.

| Root families/s | Policy | Request E2E | Session | Multi-child fork | Family makespan |
| ---: | --- | ---: | ---: | ---: | ---: |
| 8 | FCFS | 35.855 | 870.29 | 742.77 | 1,260.38 |
| 8 | Shortest prefix first | 35.854 | 870.76 | 744.46 | 1,264.61 |
| 8 | SPLIT | 36.975 | 900.74 | 739.10 | 1,282.73 |
| 16 | FCFS | 36.128 | 873.36 | 744.45 | 1,267.03 |
| 16 | Shortest prefix first | 36.141 | 871.94 | 744.48 | 1,266.05 |
| 16 | SPLIT | 37.178 | 903.85 | 741.88 | 1,286.96 |

## Faster requests in slower families

Each row counts family/seed pairs in which a policy reduced the family's own mean request latency and increased its makespan relative to FCFS. The denominator in each comparison is 945, with the same 189 families repeated under five seeds.

| Root families/s | Shortest prefix first | Both changes exceed 1% | SPLIT | Both changes exceed 1% |
| ---: | ---: | ---: | ---: | ---: |
| 4 | 82 | 8 | 39 | 14 |
| 8 | 82 | 8 | 35 | 11 |
| 16 | 104 | 11 | 52 | 17 |

One family/seed pair crossed the 1% threshold under shortest-prefix-first at both new rates. The Oolong family `oolong-trec_coarse-L4096k-q22000227__wnat__s0` on seed 46 has 35 requests. At 8/s its mean request latency fell 5.11% while its makespan grew 2.20%. At 16/s the corresponding changes were −3.23% and +1.97%. The last three requests on the critical path were the same in all four runs. Shortest-prefix-first added 4.19 seconds to their combined latency at 8/s and 1.98 seconds at 16/s, enough to outweigh earlier gains on the path.

## Experiment

Each rate uses the same 164 Commit0 and 25 Oolong families, once per seed. Seeds 42–46 specify family order, Poisson gaps and router ties. Only the root-family rate changes. Later requests wait for simulated dependency completions and the original tool delays. All families run to completion, including the drain after the final arrival.

FCFS and shortest-prefix-first use JSQ across eight B200 replicas. SPLIT uses JSQ across seven shortest-service-first replicas. Its eighth replica receives zero direct routes and steals the longest eligible waiting request from those seven queues. All policies serve GPT-OSS-120B MXFP4 with TP1 and prefix caching disabled. The original study describes the service-time oracle, native batching and metric definitions. [4/s experiment](README.md)

The higher rates compress the arrivals of a finite cohort. At 4/s the last family arrived 42.8–48.8 seconds into the replay. At 8/s it arrived after 21.4–24.4 seconds, and at 16/s after 10.7–12.2 seconds. Under FCFS, all 189 families were active simultaneously on every 16/s seed. The count of intervals with multiple waiting requests also grew. Each interval in the table is one second on one FCFS replica, with at least two requests waiting on average. Counts are the median across seeds. Steal counts sum all five seeds.

| Root families/s | FCFS intervals averaging ≥2 waiters | Requests stolen | Steals with multiple eligible requests | Share of steals with a choice |
| ---: | ---: | ---: | ---: | ---: |
| 4 | 95 | 48,143 | 15,404 | 32.0% |
| 8 | 104 | 46,625 | 15,206 | 32.6% |
| 16 | 132 | 46,405 | 15,186 | 32.7% |

All 30 new replays completed 56,619 requests per run and passed verification against 58,479 source dependency edges per run. The inputs, executable, service-time oracle and serving configs matched the 4/s study. Within each seed, the policies had identical root arrivals. Across rates, root arrival times scaled with the rate to microsecond rounding. Independent replay of the ten new SPLIT decision logs verified seven-way JSQ, zero direct routes to the stealer and every longest-job steal.

## The same family at three loads

The original 4/s example used the 637-request Commit0 family `commit0-c0nat4/commit0__requests__wnat__s0` on seed 44. This table follows that same family and its first ten-child fork. Each cell is shortest-prefix-first minus FCFS. A negative value means less elapsed time.

| Root families/s | Change in family's mean request latency | Change in first fork duration | Change in family makespan |
| ---: | ---: | ---: | ---: |
| 4 | −1.50% | +14.23 s | +11.33 s |
| 8 | +0.23% | +1.96 s | −6.62 s |
| 16 | −0.40% | −4.12 s | −6.32 s |

At 8/s, the family finishes earlier even though its requests take slightly longer on average and its first fork finishes later relative to spawn. At 16/s all three elapsed times decrease.

## Reproduction

From the repository root, set the catalog and registry environment variables as in the 4/s experiment. Point `base` at that study's output directory so the runner can reuse its executable and isolated service times.

```bash
base="$PWD/research/outputs/fanout-request-scheduling"
scripts="research/writeups/request-scheduling-fanout"
for rate in 8 16; do
  study="${base}-${rate}rps"
  python3 -B "$scripts/run.py" "$study" --binary "$base/blis" \
    --reuse-oracle "$base/service.json" --rate "$rate" --jobs 2
  python3 -B "$scripts/analyze.py" "$study"
done
```

Each study directory contains the native workload and engine reports, per-run verification, SPLIT decision logs, and an `analysis/` directory with pooled and per-seed statistics, queue measurements and family-level pairs.
