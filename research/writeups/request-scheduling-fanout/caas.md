# Chain-advancing inference scheduling with JSQ

Giving deeper observed branches priority changed mean family makespan versus FCFS by +0.06%, −0.06% and +0.04% at 4, 8 and 16 roots/s in the original trace. Across those rates the changes in whole-batch makespan were −0.03%, −0.05% and −0.003%. On the doubled trace, mean family makespan fell 1.32%, while the last family finished 39.21 seconds later. The doubled result uses one matched seed.

## Family and batch completion

Family columns give mean / median / p99 in simulated seconds. The batch columns give mean elapsed time across the five matched seeds, or the observed time for the doubled cohort.

| Families | Roots/s | FCFS family | Cache-aware SPF family | CAAS family | FCFS batch | SPF batch | CAAS batch |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | 456.06 / 420.01 / 1,153.88 | 456.32 / 420.85 / 1,155.14 | 456.35 / 419.89 / 1,153.79 | 3,668.37 | 3,667.83 | 3,667.34 |
| 189 | 8 | 462.49 / 427.39 / 1,161.81 | 461.86 / 427.81 / 1,160.24 | 462.22 / 427.30 / 1,161.31 | 3,659.26 | 3,658.54 | 3,657.42 |
| 189 | 16 | 464.54 / 429.86 / 1,161.47 | 464.83 / 428.46 / 1,163.10 | 464.74 / 427.86 / 1,163.81 | 3,654.24 | 3,650.59 | 3,654.13 |
| 378 | 16 | 799.65 / 815.42 / 1,572.85 | 782.18 / 755.01 / 1,558.88 | 789.09 / 796.78 / 1,558.30 | 4,026.19 | 3,932.03 | 4,065.41 |

The changes below pair CAAS and FCFS within each seed. The range shows variation across root arrival timings and family order. The heavy replay is one matched seed.

| Families | Roots/s | Change in mean family time | Per-seed range | Change in mean batch time | Per-seed range |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | +0.06% | −0.09% to +0.22% | −0.03% | −0.11% to +0.12% |
| 189 | 8 | −0.06% | −0.12% to +0.005% | −0.05% | −0.13% to +0.06% |
| 189 | 16 | +0.04% | −0.09% to +0.31% | −0.003% | −0.08% to +0.12% |
| 378 | 16 | −1.32% | one seed | +0.97% | one seed |

## Which branches got priority?

The last two columns show how often the admitted request and the earliest entrant were each on a critical path in their own family, among the admissions where CAAS advanced a deeper chain.

| Families | Roots/s | Admissions with multiple waiters | Deeper chain ahead of FIFO | Both from same family | Admitted on path | FIFO on path |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | 15,368 / 283,106 | 9,903 | 209 (2.1%) | 27.7% | 34.8% |
| 189 | 8 | 18,693 / 283,110 | 12,795 | 289 (2.3%) | 26.8% | 29.3% |
| 189 | 16 | 19,607 / 283,122 | 13,362 | 269 (2.0%) | 28.8% | 27.2% |
| 378 | 16 | 52,094 / 113,626 | 48,031 | 475 (1.0%) | 28.8% | 26.2% |

## Why the doubled batch took longer

On seed 42 the same copy of Commit0’s `attrs` family finished last under both FCFS and CAAS. It had the same 661 requests on the critical path in both runs. Fixed delays on that path summed to 2,879.38 seconds. The inference requests on the path took 1,130.60 seconds under FCFS and 1,169.82 under CAAS, accounting for the entire 39.21-second increase in batch time. By the 25th request on the path the branch was already 62.44 seconds behind FCFS. This family had zero final-token KV allocation failures in all three arms.

At this load CAAS chose a deeper branch ahead of FIFO 48,031 times. Of those decisions, 47,556 were between families. Of the 475 within-family decisions, 22 advanced a request on a realized critical path over one off the path, 27 did the reverse, and in 426 neither request was on the path. With JSQ fixed, a replica rarely had two branches from the same family to choose between. Request mean / median / p99 were 6.27 / 2.60 / 48.96 seconds under CAAS, 6.45 / 4.03 / 48.27 under FCFS and 6.17 / 2.49 / 64.86 under cache-aware SPF.

## Adapting CAAS to inference

Feng et al. use Chain-Advancing Action Scheduling (CAAS) to decide which pending tool action gets the next environment execution slot. They use the number of inference turns a trajectory has already completed as a proxy for how long the trajectory might run. Their objective is elapsed time until every sample in a batch has finished. [Paper, §4.2](https://arxiv.org/html/2611.16661v1#S4.SS2) · [AlphaXiv overview](https://www.alphaxiv.org/overview/2611.16661v1)

Our trace provides dependencies and delays between inference calls. It has no measured count of shared tool slots or separate tool service and wait times. We apply the priority rule at each replica's inference admission queue, where the simulator models contention. JSQ still places each request on one of eight replicas. All policies start with empty, replica-local prefix caches and use native continuous batching.

A request entering a replica queue gets a fixed priority key. The replica processes earlier 30-second entry bands first. Within a band it prefers the branch with more completed inference turns, then the smaller mean duration of those turns rounded up to whole seconds, then earlier queue entry. These are the paper's replay bucket widths. Root requests have zero completed turns. At a new admission after preemption, the request keeps its ancestry and receives a new queue-entry time and sequence. Native FCFS places preempted requests back at the head. [Paper, Appendix A.2](https://arxiv.org/html/2611.16661v1#A1.SS2)

At a fork, each child inherits the completed history of the branch that released it. At a join, it inherits one prerequisite chain with the greatest completed depth. Ties go to the latest prerequisite event, then request ID. Completion adds that call's observed arrival-to-completion time. A dependency on a parent's send inherits the history available at send. This rule uses information available when the next request is released. A long branch can still be close to finishing.

## Workload and interpretation

The original replay contains 164 Commit0 and 25 Oolong families, 2,239 sessions, and 56,619 requests. It excludes SWE-bench. Each Poisson root arrival rate uses the same five seeds, 42–46. The pressure test appends a separately identified copy of every family, continuing at 16 roots/s on seed 42. All three arms use GPT-OSS-120B MXFP4, eight B200 TP1 replicas, the same routing configuration and the same root arrivals. Descendants become ready according to each run's actual completions and the trace's fixed delays. [Matched workload](cached-spf.md#workload-and-metrics)

Family makespan runs from a family's arrival to its final request completion. Every family gets one vote. Batch makespan runs from the first family's arrival to the last completion in the cohort. Each seed contributes one batch. Family, request, session and fork distributions pool the same objects across seeds. P99 uses linear interpolation. [Per-seed and pooled results](caas-results.csv)

For every admission where greater depth moved a request ahead of the earliest queue entrant, the simulator records both IDs and their priority keys. The verifier reconstructs both histories from the event DAG. After the replay it starts at each family's final request completions and traces the dependencies that released them, including all ties. These retrospective labels indicate whether either request's finish fell on a realized family critical path. They characterize the CAAS run and cannot tell us how long an alternative choice would have taken. Some requests admitted in the same batch also start at the same simulated time. [Admission counts and path membership](caas-admissions.csv)

## Verification

The 16 CAAS replays and 32 matching saved controls completed all requests and passed independent source-DAG and token checks. The original runs each contained 58,479 dependency edges and the doubled run had 116,958. The verifier compared the reported ancestry against all issued requests, and checked every streamed depth-over-FIFO pair against both entry keys and the independently reconstructed histories.

Across the original cohort the simulator reported 0, 0, 0 final-token KV allocation failures for FCFS, cache-aware SPF and CAAS respectively. The doubled replay reported 3, 2, 2. Every affected request was marked complete. Excluding all 6 family copies with an affected request under any arm gives mean family times of 794.08 s, 776.53 s, 783.60 s, in the same order. Other families still shared those queues.

An 18-family cache-on FCFS replay matched the archived simulator on all timings and engine counters except build metadata. The final build reproduced the entire doubled CAAS workload report, decision stream and measured engine metrics. A one-slot test verified that a deeper branch arriving later can finish ahead of FIFO. Independent fork/join tests covered tied paths, send edges and differing depths at joins.

## Reproduction

Use the catalog, registry and source data from the [study setup](README.md#reproduction). From the repository root, the following commands reproduce the doubled replay in a fresh directory.

```bash
study="$PWD/research/outputs/reproduce-caas-double"
mkdir -p "$study"
go build -o "$study/blis" .
python3 -B research/writeups/request-scheduling-fanout/run.py "$study" \
  --binary "$study/blis" --rate 16 --double-cohort --seeds 42 \
  --arms fcfs cached-spf caas --prefix-caching
python3 -B research/writeups/request-scheduling-fanout/analyze.py "$study" \
  --double-cohort --seeds 42 --arms fcfs cached-spf caas --prefix-caching
```

For the 189-family study, omit `--double-cohort` and `--seeds 42` from both commands and use a fresh directory for each rate. The CLI flag is `blis replay --scheduler fcfs --research-caas`. The study driver also passes `--research-caas-decisions` to retain every depth-over-FIFO selection for verification.
