# Critical-branch and family reservations with prefix caching off

With prefix caching off, Anthony’s whole-family tier reservation reduced trimmed mean family slowdown by **8.59% at 0.223837 roots/s** and increased it by **7.99% at 16 roots/s** versus shared FCFS. The direction held on all five seeds at each rate. Reserving two replicas for a unique longest branch increased mean slowdown by **7.78%** and **3.03%**, respectively. Using branch priority with all eight replicas shared changed mean slowdown by **+0.01%** and **−0.17%**.

A family’s slowdown is its elapsed time divided by its published cache-off isolated time. Family statistics below use Anthony’s arrival trim. Every batch time includes the entire replay. [Per-seed and pooled metrics](branch-gap-cache-off.csv) · [Placement and admission counts](branch-gap-cache-off-decisions.csv)

## Family slowdown and batch time at zero cutoff

Each rate uses the same 189 families and five arrival seeds, with 153 families retained per seed. All policies route to the shortest queue among eligible replicas. At zero cutoff, any branch with a unique longest forecast time can qualify for priority or a reserved replica. Reserved FCFS keeps the same routing eligibility and admits requests in arrival order.

| Roots/s | Policy | Mean family s | Mean slowdown | Median | p99 | Mean slowdown vs. FCFS | Batch s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.223837 | Shared FCFS | 346.90 | 2.144× | 2.069× | 4.494× | +0.00% | 4,072.52 |
| 0.223837 | Shared branch priority | 346.88 | 2.144× | 2.066× | 4.595× | +0.01% | 4,074.42 |
| 0.223837 | Reserved FCFS | 369.70 | 2.312× | 2.197× | 5.050× | +7.80% | 4,082.64 |
| 0.223837 | Reserved branch priority | 369.73 | 2.311× | 2.197× | 5.127× | +7.78% | 4,082.00 |
| 0.223837 | Anthony’s whole-family tiers | 369.13 | 1.960× | 1.834× | 3.608× | −8.59% | 4,132.94 |
| 4 | Shared FCFS | 530.20 | 4.247× | 3.874× | 10.697× | +0.00% | 3,752.86 |
| 4 | Shared branch priority | 530.07 | 4.253× | 3.891× | 10.782× | +0.13% | 3,754.22 |
| 4 | Reserved FCFS | 550.14 | 4.380× | 4.147× | 11.963× | +3.12% | 3,772.68 |
| 4 | Reserved branch priority | 550.15 | 4.380× | 4.168× | 11.708× | +3.13% | 3,768.35 |
| 8 | Shared FCFS | 534.58 | 4.311× | 3.973× | 10.663× | +0.00% | 3,746.59 |
| 8 | Shared branch priority | 534.53 | 4.311× | 3.958× | 10.703× | −0.01% | 3,742.18 |
| 8 | Reserved FCFS | 554.78 | 4.436× | 4.215× | 11.950× | +2.89% | 3,758.86 |
| 8 | Reserved branch priority | 555.16 | 4.438× | 4.224× | 11.988× | +2.93% | 3,760.70 |
| 16 | Shared FCFS | 537.10 | 4.354× | 4.002× | 10.635× | +0.00% | 3,737.17 |
| 16 | Shared branch priority | 536.91 | 4.347× | 3.975× | 10.751× | −0.17% | 3,737.59 |
| 16 | Reserved FCFS | 557.96 | 4.488× | 4.247× | 12.043× | +3.07% | 3,751.75 |
| 16 | Reserved branch priority | 558.04 | 4.486× | 4.255× | 11.916× | +3.03% | 3,752.69 |
| 16 | Anthony’s whole-family tiers | 579.70 | 4.702× | 4.308× | 12.148× | +7.99% | 3,745.27 |

At Anthony’s rate, the shortest 40% of families went from 2.452× mean slowdown with shared FCFS to 1.726× with his tiers. The middle 20% went from 2.205× to 2.044× and the longest 40% from 1.812× to 2.150×. The shorter families gained enough to reduce the overall mean slowdown even as trimmed mean family time rose from 346.90 to 369.13 seconds and whole-batch time rose by 60.42 seconds.

At 16 roots/s, every tier’s mean slowdown rose. For the shortest families it went from 6.244× to 6.744×, for the middle group from 4.176× to 4.229×, and for the longest from 2.583× to 2.926×. The cohort, isolated family lengths, tier assignments and membership of the trimmed sample match across the two rates.

## What changes when prefix caching is disabled?

The cache-on and cache-off columns give the change in trimmed mean slowdown versus shared FCFS with the same cache setting, using the same published isolated time for each family. The last column measures the effect of changing the local queue order while holding reservation eligibility fixed.

| Families | Roots/s | Cutoff | Shared priority, cache on | Shared priority, cache off | Reserved priority, cache on | Reserved priority, cache off | Priority vs. reserved FCFS, cache off |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | 0 s | −0.12% | +0.13% | +3.64% | +3.13% | +0.01% |
| 189 | 4 | 20 s | −0.26% | +0.12% | +24.06% | +21.70% | +0.03% |
| 189 | 8 | 0 s | −0.21% | −0.01% | +4.16% | +2.93% | +0.04% |
| 189 | 8 | 20 s | +0.00% | −0.05% | +24.38% | +21.55% | −0.04% |
| 189 | 16 | 0 s | +0.22% | −0.17% | +4.57% | +3.03% | −0.04% |
| 189 | 16 | 5 s | +0.16% | −0.12% | +20.71% | +16.96% | −0.05% |
| 189 | 16 | 20 s | +0.07% | −0.22% | +25.04% | +21.23% | −0.02% |
| 378 | 16 | 0 s | −0.49% | −0.19% | +2.47% | +2.94% | −1.08% |
| 378 | 16 | 5 s | −0.25% | +0.71% | +23.09% | +21.80% | −0.01% |
| 378 | 16 | 20 s | +0.12% | +0.19% | +26.48% | +25.13% | −0.10% |

On the original cohort at 16 roots/s, disabling caching raised shared FCFS from 3.695× to 4.354× mean slowdown on the same isolated reference. Giving a unique longest branch priority on shared replicas changed this mean by less than a quarter of a percent in either cache setting.

At 16 roots/s with caching off, reserved priority had mean slowdowns of 4.486×, 5.093× and 5.279× at cutoffs of 0, 5 and 20 seconds. The two reserved replicas served 11.05%, 3.46% and 1.05% of all requests, respectively. A stricter cutoff limited which requests could use those two replicas, including in the reserved FCFS control.

## Doubled cohort at 16 roots/s

This pressure check uses 378 family copies and seed 42. The 304 middle arrivals contribute to family statistics.

| Zero-cutoff policy | Mean family s | Mean slowdown | Median | p99 | Batch s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Shared FCFS | 889.45 | 7.037× | 6.845× | 15.381× | 4,080.07 |
| Shared branch priority | 890.09 | 7.024× | 6.785× | 15.530× | 4,105.48 |
| Reserved FCFS | 932.26 | 7.324× | 7.285× | 15.798× | 4,107.61 |
| Reserved branch priority | 922.68 | 7.244× | 7.171× | 15.960× | 4,110.57 |

Shared priority at zero moved 9,718 requests ahead of the local FIFO head. In 7,783 cases the displaced head started later. The same copy of the Commit0 `attrs` family finished last in all ten doubled runs, with the same 661 request finishes on its realized critical path. Under shared branch priority, 44 of those requests qualified at admission, none advanced ahead of FIFO and four were overtaken. The batch finished 25.42 seconds later even as trimmed mean slowdown fell by 0.19%.

Keeping two replicas reserved, branch priority reduced trimmed mean slowdown from 7.324× to 7.244×. Shared FCFS achieved 7.037×. This comparison uses one arrival seed.

## When did branch priority change the order of service?

With all eight replicas shared and a zero cutoff, the five 16 roots/s replays had 28,024 admissions with a choice of waiting requests. The branch oracle moved 2,239 ahead of the FIFO head. In 1,138 cases the head started later, representing 0.40% of all 283,137 admissions. The remaining reordered requests entered service at the same simulated time as the head. At 0.223837 roots/s, the corresponding counts were 5,792 choices, 407 reversals and 244 later starts. [Admission and placement counts](branch-gap-cache-off-decisions.csv)

The faster arrivals created more opportunities to reorder requests. On seed 42 at 16 roots/s with 189 families, the same 661 request finishes determined the last family's completion under all four zero-cutoff branch-study policies. Shared priority advanced one of those requests over a FIFO head and one request on that path was overtaken. Of the 765 retained family observations across seeds, 19 finished more than 5% sooner with shared branch priority and 18 finished more than 5% later. At 16 roots/s all 189 roots arrived within 10.71–12.21 seconds of the first, followed by roughly an hour of descendant execution. The arrival trim preserves this burst-and-drain workload.

## Workload and comparisons

Each replay serves GPT-OSS-120B MXFP4 on eight B200 TP1 replicas. Prefix caching is disabled. The 164 Commit0 and 25 Oolong families retain their request DAGs, token counts and tool delays. SWE-bench is excluded. A family comprises a root session and all its descendants. Its completion time runs from root arrival to the last request finish in that family. The ordinary cohort uses Poisson family arrivals with seeds 42–46. The high-pressure replay at 16 roots/s uses two separately identified copies of each family and seed 42.

The cache-off grid repeats every measured cache-on setting. The 0- and 20-second cutoffs run at 4, 8 and 16 roots/s. The 5-second cutoff runs at 16/s. The doubled cohort runs all three cutoffs at 16/s. For a direct comparison with Anthony's experiment, the zero-cutoff policies also run at 0.223837 roots/s. At that rate and at 16/s we compare Anthony's three-tier policy on the original cohort. It assigns the shortest 40% of whole families access to all eight replicas, the middle 20% to six replicas, and the longest 40% to four replicas. Our two-replica reservation gives requests on an eligible branch access to all eight and other requests access to six. A zero cutoff admits any unique longest forecast branch to the priority group. A tie for the longest branch gets no boost. Each local priority class uses FCFS. [Branch oracle and controls](branch-gap.md#policy-and-workload) · [Three-tier reservation](../three-tier-routing/README.md)

Slowdown is each family's loaded completion time divided by its published cache-off isolated routing time, `optimal_s`. We use this same denominator for both loaded cache settings in the paired CSV. The main tables use Anthony's arrival trim. Each policy runs the full workload, then we exclude the first and last `floor(0.10 × N)` roots by arrival order within each seed before computing family statistics. This retains 153 of 189 families per seed (765 observations total) or 304 of 378 copies in the doubled replay. Both copies use their original family's isolated time. Mean, median and linearly interpolated p99 are calculated over the pooled per-family ratios. Batch time always spans the first root arrival to the last family completion and is averaged across seeds. The CSV also reports family statistics on all arrivals. [Isolated reference](../../outputs/optrouting/README.md) · [Cache-on results and denominators](branch-gap-thresholds.md#measuring-slowdown)

## Verification

The 160 distinct policy/seed runs comprise 141 new simulations and 19 archived comparisons. Each completed 56,619 requests and 58,479 dependency edges on the original trace, or 113,238 requests and 116,958 edges on the doubled trace. We verified zero prefix-cache hits, the request identities and source token counts, the root arrivals by seed, branch priority decisions, and eligibility for each routed request. The corresponding cache-on/off runs used the same service manifest and input traces. After resolving router config paths, the only change in serving settings was the cache flag. The experimental binary reproduced every request’s placement and simulated completion time in seven cache-off FCFS comparisons, including all five of Anthony’s original arrival seeds.

The simulator recorded 42 final-token KV allocation warnings across the original-cohort runs and 27 on the doubled cohort. It counted those requests as complete. Excluding the same 20 affected observations from the doubled cohort’s middle arrivals gives 7.044× for FCFS, 7.043× for shared zero-cutoff priority and 7.278× for reserved zero-cutoff priority. Every family still contributes to queue contention in this sensitivity check. The metrics CSV includes the matched exclusion count and resulting mean for each cutoff, policy, seed and population.

## Reproduction

Prepare the eight-replica environment, pinned catalog and registry, router and cold-service manifest. The setup defines the `experiment` and `manifest` variables below. [Branch-priority setup](branch-gap.md#reproduction)

The study runner disables prefix caching by default. For 189 families at 16 roots/s, run the following commands.

```bash
driver=research/writeups/request-scheduling-fanout
arms=(fcfs branch-gap reserved-fcfs reserved-branch-gap)
for gap in 0 5 20; do
  study="$experiment/cache-off/gap-$gap/189-16"
  python3 -B "$driver/run.py" "$study" --binary "$experiment/blis" \
    --rate 16 --branch-gap-manifest "$manifest" --branch-gap-seconds "$gap" \
    --arms "${arms[@]}" --seeds 42 43 44 45 46 --jobs 2
  python3 -B "$driver/analyze.py" "$study" --arms "${arms[@]}" --seeds 42 43 44 45 46
done
```

Use separate directories for each setting. For 4 or 8 roots/s use the 0- and 20-second cutoffs. For the doubled 16 roots/s runs, pass `--double-cohort --seeds 42` to both commands. Use `--rate 0.223837 --branch-gap-seconds 0` for the low-rate comparison. The native analyzer emits per-seed results and pooled data in `analysis/family_slowdown.csv`. Anthony’s runner uses the same five seeds at each specified rate.

```bash
for rate in 0.223837 16; do
  bash research/writeups/three-tier-routing/replicate.sh \
    --out "$experiment/family-tier-$rate" --rate "$rate" --jobs 2
done
```
