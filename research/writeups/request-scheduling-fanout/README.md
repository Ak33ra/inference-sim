# Request scheduling and agent completion on Commit0 and Oolong

**Requests can get faster on average while their family finishes later.** Against FCFS, shortest-prefix-first produced this outcome in 82 of 945 matched family/seed observations. The reverse happened in 118 observations. Eight of the 82, and seven of the 118, changed by more than 1% on both metrics. Each of the 189 families appears under five arrival seeds.

This page reports four root families per second. The follow-up repeats all three policies at eight and sixteen root families per second. [Higher arrival rates](arrival-rates.md)

A separate comparison gives each replica the exact prefill and decode size of every waiting request. [Clairvoyant request SJF and family makespan](oracle-sjf.md)

With prefix caching enabled, the replica can prioritize the prompt with the fewest tokens left to compute after local cache hits. [Cache-aware SPF with JSQ](cached-spf.md)

A CAAS adaptation gives inference priority to branches with more completed turns. The comparison measures both family completion and the time to finish the entire batch. [Chain-advancing inference scheduling](caas.md)

The branch oracle uses future prompt and decode lengths to advance the longest remaining path to a join. Four matched arms isolate the effects of local priority and reserving two replicas. [Clairvoyant branch priority](branch-gap.md)

The slowdown study divides each family's loaded time by its isolated time, reports median and p99 alongside the mean, and compares branch-priority cutoffs of 0, 5 and 20 seconds. [Family slowdown and threshold results](branch-gap-thresholds.md) · [Earlier request-policy slowdowns](request-policy-slowdown.csv)

With prefix caching off, Anthony’s whole-family reservation reduced mean family slowdown at 0.223837 roots/s and increased it at 16 roots/s. Both rates use the same families, seeds and arrival trim. [Matched cache-off results](branch-gap-cache-off.md)

## Whole-cohort results

All values are simulated seconds. Each row pools the same 189 families per seed through completion. Within a column, each request, session, eligible fork or family gets one vote.

| Policy | Mean request E2E | Mean session | Mean multi-child fork | Mean family |
| --- | ---: | ---: | ---: | ---: |
| JSQ / FCFS | 3.4503 | 134.797 | 195.243 | 527.118 |
| JSQ / shortest prefix first | 3.4528 | 134.835 | 195.007 | 526.966 |
| JSQ / SPLIT with work stealing | 3.5332 | 137.861 | 198.810 | 540.220 |

FCFS had the lowest pooled mean request latency and session time. Shortest-prefix-first had the lowest pooled mean fork time and family makespan. Its mean family advantage over FCFS was 0.15 s, or 0.029%, and the ranking reversed in two of the five seeds. Its paired changes in mean family makespan ranged from −0.151% to +0.073%. The selected family below shows a larger disagreement than these workload averages.

SPLIT increased all four means on every seed. Compared with FCFS, its pooled mean request latency rose 2.40%, mean session time rose 2.27%, mean fork time rose 1.83% and mean family makespan rose 2.49%. The paired increase in mean family makespan ranged from 2.15% to 2.72%.

Each cell below shows **median / p99** in simulated seconds, pooled across all five seeds.

| Policy | Request E2E | Session | Multi-child fork | Family makespan |
| --- | ---: | ---: | ---: | ---: |
| JSQ / FCFS | 1.398 / 35.348 | 90.50 / 868.07 | 164.42 / 738.50 | 498.43 / 1,254.06 |
| JSQ / shortest prefix first | 1.400 / 35.324 | 90.48 / 866.90 | 166.51 / 738.97 | 496.14 / 1,254.46 |
| JSQ / SPLIT with work stealing | 1.451 / 36.721 | 92.42 / 887.25 | 178.63 / 740.28 | 504.77 / 1,280.13 |

![Paired changes in request latency and family makespan relative to FCFS](family-changes.png)

Each point compares the same family and arrival seed. Orange points mark changes in opposite directions. Under SPLIT, 39 observations had faster requests and a slower family, and 64 had slower requests and a faster family. Fourteen and 26 respectively changed by more than 1% on both metrics. [Per-seed statistics](seed-statistics.csv) · [Family-level paired measurements](family-pairs.csv)

## Faster requests in a slower family

The Commit0 `requests` family (`commit0-c0nat4/commit0__requests__wnat__s0`) illustrates what its mean request latency misses. On seed 44, shortest-prefix-first reduced mean latency across its 637 requests by 1.50%. The family finished 11.33 seconds later.

| Elapsed time for the same family | FCFS | Shortest prefix first |
| --- | ---: | ---: |
| Mean request E2E | 3.266 s | 3.217 s |
| Spawn to last child, first ten-child fork | 316.08 s | 330.31 s |
| Whole family | 680.93 s | 692.26 s |

The same child session, `w1_9`, finished last in both runs. The fork held up the parent for an extra 14.23 seconds under shortest-prefix-first.

## Workload and policies

The workload contains 164 Commit0 and 25 Oolong families, 2,239 sessions and 56,619 requests. It includes 160 multi-child forks in 104 of the families. Each seed shuffles all 189 families once and specifies their Poisson start times. Later requests become eligible when their prerequisites finish and their recorded tool delays expire. The experiment retains every family through completion, including the first arrivals and the final drain.

Eight B200s each serve one GPT-OSS-120B MXFP4 replica with TP1, prefix caching disabled, a 16,384-token batch limit and a 1,024-sequence limit. The three arms use native chunked prefill and continuous batching. Seeds 42 through 46 share the same input and root start times across policies.

The final Poisson rate is four root families per second, a mean interarrival gap of 250 ms. We chose it using FCFS queue occupancy on seed 42. At one family per second, 32 one-second replica intervals averaged at least two waiting requests. At four families per second, 95 did, and the busiest interval averaged 18.94 waiters. These counts cover the whole finite replay through drain. They describe a burst of arriving families followed by continued execution of their descendants.

| Policy | New request placement | Which waiting request goes next |
| --- | --- | --- |
| FCFS | JSQ across eight replicas | The oldest queued request on that replica |
| Shortest prefix first | Same eight-way JSQ | The request with the fewest input tokens on that replica |
| Request SPLIT with work stealing | JSQ across seven replicas | Each of the seven prefers the request with the shortest isolated service time. The eighth takes the longest waiting request across those seven queues when it can admit work. |

A request becomes eligible for stealing after preparation and before its first admission. A steal keeps the request's original arrival and preparation. SPLIT ranks requests by the simulated service time of each input/output-length pair served alone. This gives it advance knowledge of output length. Shortest prefix first needs only the input length at admission.

JSQ counts unfinished requests at each eligible destination. A steal releases the donor's routing credit immediately. The embedded router closes its record of the donor assignment at transfer, while the simulator continues the same client request on the stealer. Native preemption and KV limits apply to all three policies. A preempted request resumes on its owner.

## Queue decisions and completion checks

The five SPLIT runs routed zero arrivals directly to the stealer. It took 48,143 requests, 17.0% of all requests. It could choose between multiple eligible requests on 15,404 steals (32.0%). The largest candidate set contained 38 requests. Independent audit replay checked every route against the seven donor loads, every steal against the available candidates, and every request's final owner against the engine metrics.

| Seed | Requests stolen | Steals with multiple candidates | Preemptions FCFS / shortest prefix / SPLIT |
| --- | ---: | ---: | ---: |
| 42 | 9,485 | 3,105 | 6 / 8 / 64 |
| 43 | 10,012 | 3,256 | 5 / 3 / 68 |
| 44 | 9,355 | 2,882 | 2 / 12 / 61 |
| 45 | 9,533 | 3,012 | 1 / 1 / 55 |
| 46 | 9,758 | 3,149 | 2 / 9 / 70 |

Each of the 15 runs completed 56,619 requests, 708,018,694 logical input tokens and 9,709,807 output tokens. All runs passed source-DAG verification for 58,479 dependency edges and their recorded delays. Root arrivals matched exactly within every seed. In the FCFS runs the last family arrived after 42.8–48.8 seconds and the workload drained after 3,740–3,764 seconds. The SPLIT result measures the combined effect of routing to seven donors, prioritizing by service time and moving requests to the eighth GPU.

## Metrics

Request E2E runs from request arrival to client-visible completion. Session elapsed time runs from the first request's arrival to the last request's completion in that session. Fork time runs from a root spawn request's completion to its last direct child's completion, for spawns with at least two children. Family makespan runs from the family's arrival until its last request finishes. A request-weighted mean gives families with more requests more weight. The family mean gives each family one vote. We compute p99 by linear interpolation between adjacent sorted observations.

## Reproduction

From the repository root, use Go 1.27.2, Python 3.11 or newer and zstd. Set `BLIS_CATALOG` to a checkout of blis-catalog `0.3.0` and `BLIS_REGISTRY` to blis-registry `v0.2.0`.

```bash
study="$PWD/research/outputs/fanout-request-scheduling"
mkdir -p "$study"
go build -o "$study/blis" .
python3 -B research/writeups/request-scheduling-fanout/run.py "$study" --binary "$study/blis" --jobs 2
python3 -B research/writeups/request-scheduling-fanout/analyze.py "$study"
```

The runner reconstructs the cohort from the tracked compressed traces and calibrates exact service times for all 54,098 distinct request shapes. Each run retains the original configuration, command lines, workload, engine metrics and native DAG verification. The analyzer checks paired arrivals, request and token conservation, and the policy actually enabled in each saved command.

The recorded experiment reused an oracle calibrated on branch commit `5fbc762`. The runner matched every request identity and shape, checked the engine configuration, and reproduced 33 isolated service times spanning the observed range on `47511d1`. Both seed-42 controls reproduced the stock branch's entire workload report and every request metric. The simulator version was the only differing field in the engine metrics file.
