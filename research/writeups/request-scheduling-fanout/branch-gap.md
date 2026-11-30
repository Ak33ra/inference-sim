# Clairvoyant branch priority with shared and reserved replicas

With all eight replicas shared, boosting a branch when its forecast lead reached 20 seconds changed mean family completion by **−0.04%, −0.08% and +0.06%** at 4, 8 and 16 root families/s. Reserving two replicas increased mean family completion time under FCFS by **19.5–20.4%** across those rates. Adding the same local priority to the reserved pool changed its mean by less than 0.1% at every rate. Across the four workloads, the reserved pair handled only 0.98–1.04% of requests.

The follow-up measures family slowdown for these same runs and repeats the shared and reserved comparisons at zero and five seconds. [Family slowdown and the effect of the cutoff](branch-gap-thresholds.md)

## Family and batch completion

All times are simulated seconds. Each family gets one vote in its mean, median and p99, measured from family arrival to its final completion. Those distributions pool five matched seeds on the original cohort. Batch time runs from the first root arrival to the last completion and is averaged across seeds. The doubled cohort uses one seed. [Per-seed and pooled timings](branch-gap-results.csv)

| Families | Roots/s | Policy | Family mean | Family median | Family p99 | Batch time |
| ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 189 | 4 | FCFS | 456.06 | 420.01 | 1,153.88 | 3,668.37 |
| 189 | 4 | Branch priority | 455.86 | 418.48 | 1,153.54 | 3,666.80 |
| 189 | 4 | Reserved FCFS | 544.76 | 529.92 | 1,250.57 | 3,722.37 |
| 189 | 4 | Reserved branch priority | 544.43 | 528.08 | 1,250.24 | 3,723.40 |
| 189 | 8 | FCFS | 462.49 | 427.39 | 1,161.81 | 3,659.26 |
| 189 | 8 | Branch priority | 462.12 | 426.01 | 1,162.35 | 3,658.12 |
| 189 | 8 | Reserved FCFS | 554.96 | 541.17 | 1,268.63 | 3,715.78 |
| 189 | 8 | Reserved branch priority | 555.04 | 542.27 | 1,264.72 | 3,714.52 |
| 189 | 16 | FCFS | 464.54 | 429.86 | 1,161.47 | 3,654.24 |
| 189 | 16 | Branch priority | 464.83 | 428.50 | 1,162.24 | 3,651.62 |
| 189 | 16 | Reserved FCFS | 559.38 | 546.97 | 1,272.38 | 3,709.61 |
| 189 | 16 | Reserved branch priority | 559.80 | 546.62 | 1,275.13 | 3,710.96 |
| 378 | 16 | FCFS | 799.65 | 815.42 | 1,572.85 | 4,026.19 |
| 378 | 16 | Branch priority | 799.58 | 815.45 | 1,570.91 | 4,024.03 |
| 378 | 16 | Reserved FCFS | 996.48 | 1,046.46 | 1,876.89 | 4,174.19 |
| 378 | 16 | Reserved branch priority | 997.19 | 1,048.26 | 1,879.91 | 4,174.83 |

Negative changes below mean faster completion. Each cell gives the percent change in mean family time followed by whole-batch time.

| Families | Roots/s | Add priority, all eight shared | Reserve two, FCFS | Add priority, two reserved |
| ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | −0.04% / −0.04% | +19.45% / +1.47% | −0.06% / +0.03% |
| 189 | 8 | −0.08% / −0.03% | +19.99% / +1.54% | +0.01% / −0.03% |
| 189 | 16 | +0.06% / −0.07% | +20.42% / +1.52% | +0.07% / +0.04% |
| 378 | 16 | −0.01% / −0.05% | +24.61% / +3.68% | +0.07% / +0.02% |

Across the 15 original-cohort seed/rate pairs, adding priority on shared replicas changed mean family time by −0.23% to +0.19%. These seeds vary root order and arrival timing within the same set of families.

## Where the policy changed service

A request can qualify at routing and still encounter an empty queue. A reordered admission advances the qualifying request ahead of the local FIFO head. The last column counts cases where that FIFO request started at a later simulation time. The other reordered pairs entered the same batch step. Counts sum across the seeds at each load. [Placement, forecast and admission counts](branch-gap-decisions.csv)

| Families | Roots/s | Reserved replicas | Qualified at routing | Admissions with multiple waiters | Advanced ahead of FIFO | FIFO started later |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | 0 | 1.29% | 15,714 | 146 | 48 |
| 189 | 4 | 2 | 1.07% | 68,234 | 24 | 19 |
| 189 | 8 | 0 | 1.29% | 17,970 | 167 | 54 |
| 189 | 8 | 2 | 1.07% | 75,207 | 23 | 17 |
| 189 | 16 | 0 | 1.29% | 19,349 | 153 | 46 |
| 189 | 16 | 2 | 1.08% | 79,717 | 25 | 16 |
| 378 | 16 | 0 | 1.20% | 49,977 | 558 | 347 |
| 378 | 16 | 2 | 1.00% | 59,069 | 39 | 30 |

## Policy and workload

When a family forks, the scheduler estimates how much time each independent branch still needs to reach its next common join. Each future call contributes an isolated service time calibrated for its exact prompt and decode lengths, plus its recorded delay before release. Waiting in a replica queue earns no service credit. Once admitted, a call's estimated service falls with elapsed time, down to zero. A preemption resets that call's estimate. Completed siblings have zero remaining work. Common prefixes and the join call itself drop out of the comparison.

A request qualifies when its branch has the unique longest remaining time and leads the runner-up by **at least 20 seconds**. We chose this cutoff before the runs. The scheduler checks qualification at routing and checks it again when a replica forms a batch. A branch can gain or lose the boost while waiting. The forecast knows the trace DAG, future token lengths and fixed delays. Actual queueing, batching and replica-local cache hits are resolved by the simulation.

| Policy | Eligible replicas at routing | Local order at admission |
| --- | --- | --- |
| FCFS | JSQ over all eight | FCFS |
| Branch priority | JSQ over all eight | Qualifying requests first, FCFS within each group |
| Reserved FCFS | JSQ over all eight for qualifying requests, six for ordinary requests | FCFS |
| Reserved branch priority | Same two reserved replicas | Qualifying requests first, FCFS within each group |

Every arm uses eight B200 TP1 replicas, GPT-OSS-120B MXFP4 and prefix caching. Two replicas are reserved out of the original eight. They may idle when no qualifying request is routed there. Placement is fixed for the lifetime of each request. Only independent incoming branches compete. The 189-family trace has 612 multi-parent joins. At 452 of them, removing the common prefix leaves just one nonempty branch. The remaining 160 joins span 104 of 189 families. The implementation accepts joins with a common fork and sequential incoming paths, which covers every join in this corpus. Background work without a downstream join stays in ordinary FCFS.

The original cohort contains 189 Commit0 and Oolong root families, with SWE-bench excluded. A family includes the root session and its descendants. A Poisson process releases root families at 4, 8 or 16 per second using seeds 42–46. Descendants follow their dependencies as requests complete. The pressure replay uses two separately identified copies of each family and 16 root families/s, seed 42. Work, root arrival times and starting capacity match across the four arms within each seed. [Trace construction and original baselines](cached-spf.md#workload-and-metrics)

## What set the batch finish under pressure?

The same copy of the Commit0 `attrs` family finished last in all four doubled replays. Tracing every latest prerequisite back from its finish yielded the same 661 request IDs. Their fixed inter-call delays accounted for 2,879.38 s. The sum of their request latencies was 1,130.60 s with shared FCFS, 1,128.44 s with shared branch priority, 1,278.60 s with reserved FCFS and 1,279.24 s with reserved branch priority.

The shared oracle advanced 558 requests ahead of the FIFO head. In 347 cases the FIFO request actually started later, and the other 211 entered the batch at the same simulation time. Only five of the 558 advanced requests competed with a FIFO head from the same family. On the batch-determining `attrs` path, 35 requests qualified, zero advanced over FIFO and one was overtaken. This explains the limited opportunity for a direct improvement to that path. Changes to other families could still affect it through contention. The near-zero mean change also masks variation across families. Against shared FCFS, 15 of 378 family copies finished more than 5% faster, while 22 finished more than 5% slower.

## Verification

All 48 new replays and 16 archived FCFS controls passed the source-DAG and token checks. Every original-cohort run completed 56,619 requests across 58,479 dependency edges, and each doubled run completed 113,238 requests across 116,958 edges. The analyzer matched root arrivals, source identities and engine configuration within each seed. It verified which GPU served every request, counted one admission per request plus each readmission, and checked the ranking of every recorded FIFO reversal.

An offline reconstruction compared the logged forecasts to the remaining service and delays obtained from the DAG, request completion timestamps and admission stream. For timestamp-level checks it omitted comparisons where simultaneous completions had ambiguous event order or a sibling was between admissions with an unobserved eviction time in that stream. The per-run CSV gives the number checked. A three-family routing-only control assigned 200 priority labels and reproduced every FCFS timing and engine counter. A separate 18-family FCFS control reproduced the archived simulator. On the experimental binary, 33 shape probes spanning the service-time range exactly reproduced the independent cold calibration. Cold, unique prompts gave matching isolated runtimes with prefix caching enabled.

Final-token KV allocation warnings for FCFS, shared branch priority, reserved FCFS and reserved branch priority totaled 0, 0, 10, 5 across the original cohort. The doubled cohort reported 3, 2, 2, 2 in that order. The simulator marked those requests complete. Removing the same 9 affected family copies from all four doubled arms gives mean times of 796.03 s, 796.03 s, 992.42 s, 993.08 s. The remaining families still experienced the original queues. The timing CSV includes the corresponding matched exclusion for every seed.

## Reproduction

Use Go 1.27.2 and the catalog and registry pins from the [request scheduling study](README.md#reproduction). The reserved router uses the existing header-profile patch. Prepare the pinned router workspace and build a single binary for all arms.

```bash
experiment="$PWD/research/outputs/branch-gap-reproduction"
mkdir -p "$experiment"
workspace=$(GOWORK=off bash research/writeups/three-tier-routing/replicate.sh --prepare-only)
export BLIS_CATALOG="$PWD/research/outputs/deps/blis-catalog"
export BLIS_REGISTRY="$PWD/research/outputs/deps/blis-registry"
GOWORK="$workspace" go build -o "$experiment/blis" .
driver=research/writeups/request-scheduling-fanout
arms=(fcfs branch-gap reserved-fcfs reserved-branch-gap)

# Use an existing cold FCFS service manifest, or generate it once.
python3 -B "$driver/run.py" "$experiment/calibration" --binary "$experiment/blis" \
  --arms fcfs oracle-sjf --seeds 42
manifest="$experiment/calibration/service.json"

for rate in 4 8 16; do
  python3 -B "$driver/run.py" "$experiment/189-$rate" --binary "$experiment/blis" \
    --rate "$rate" --prefix-caching --branch-gap-manifest "$manifest" \
    --branch-gap-seconds 20 --arms "${arms[@]}" --jobs 2
  python3 -B "$driver/analyze.py" "$experiment/189-$rate" --prefix-caching --arms "${arms[@]}"
done
python3 -B "$driver/run.py" "$experiment/378-16" --binary "$experiment/blis" \
  --rate 16 --seeds 42 --double-cohort --prefix-caching --branch-gap-manifest "$manifest" \
  --branch-gap-seconds 20 --arms "${arms[@]}" --jobs 2
python3 -B "$driver/analyze.py" "$experiment/378-16" --prefix-caching \
  --double-cohort --seeds 42 --arms "${arms[@]}"
```
