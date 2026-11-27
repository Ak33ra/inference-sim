# Clairvoyant request SJF and family makespan

Pooling five seeds at each arrival rate, clairvoyant request SJF changed mean family makespan by less than 0.04% versus FCFS on the original cohort. When a second copy of the cohort arrived at 16 families/s, SJF reduced mean request latency by 7.89% and mean family makespan by 1.38% on one matched seed. In 62 of those 378 families, requests got faster on average and the family finished later.

## The 189-family cohort

Each cell gives **mean / median / p99 family makespan** in simulated seconds, pooled across five matched arrival seeds. Each rate contributes 945 family observations per policy. The same 189 families appear in every seed. [All request, session, fork and family statistics](oracle-sjf-results.csv)

| Root families/s | FCFS | SPF | Oracle SJF | SPLIT with stealing |
| ---: | ---: | ---: | ---: | ---: |
| 4 | 527.12 / 498.43 / 1,254.06 | 526.97 / 496.14 / 1,254.46 | 527.00 / 497.18 / 1,257.15 | 540.22 / 504.77 / 1,280.13 |
| 8 | 532.12 / 502.50 / 1,260.38 | 532.05 / 502.13 / 1,264.61 | 532.26 / 503.54 / 1,264.78 | 546.28 / 519.64 / 1,282.73 |
| 16 | 534.83 / 506.62 / 1,267.03 | 534.68 / 505.85 / 1,266.05 | 534.65 / 503.67 / 1,263.90 | 548.89 / 517.38 / 1,286.96 |

Compared with FCFS, the pooled changes in mean family makespan under SJF were −0.022% at 4/s, +0.026% at 8/s and −0.033% at 16/s. The table below shows how the paired changes varied across seeds. Negative values mean earlier completion.

| Root families/s | Median paired change in mean family makespan | Seed range | Families with faster mean requests and later completion vs. FCFS |
| ---: | ---: | ---: | ---: |
| 4 | −0.017% | −0.093% to +0.054% | 105 / 945 |
| 8 | +0.017% | +0.003% to +0.073% | 96 / 945 |
| 16 | −0.031% | −0.092% to +0.018% | 92 / 945 |

## What the scheduler knows

At each replica, shortest-job-first (SJF) ranks ready requests by their isolated service time on one B200. The oracle uses the request's exact prompt and generated output lengths. It includes prefill, decode and host overhead. It measures each shape once without queueing. The rank stays fixed if the engine preempts and readmits the request. Requests with equal service times use arrival time, then request ID.

FCFS, shortest-prefix-first (SPF) and SJF all use JSQ across the same eight replicas. They share native continuous batching, chunked prefill and KV limits. SPLIT uses the same service oracle on seven donor replicas and reserves the eighth for longest-job-first stealing. All arms serve GPT-OSS-120B MXFP4 with TP1 and prefix caching disabled.

The original trace contains 164 Commit0 and 25 Oolong families, with 56,619 requests per replay. SWE-bench is excluded. Each rate uses the same five seeds, 42 through 46. A family's makespan runs from its root arrival until its last request completes across all its sessions. Each family has equal weight in the family mean. The request mean gives each request equal weight. Root arrival times match across policies for each seed. Descendant requests wait for their prerequisites and recorded tool delays.

At 16/s in the original cohort, only 26,478 of 283,116 SJF admissions across five seeds had multiple waiters. Using output length changed which request ranked first versus SPF in 11,292 of those queues, or 4.0% of all admissions. A faster burst of root arrivals still leaves much of the replay with a single eligible request per replica.

## When more requests are waiting

At 16 root families/s, a second copy of the cohort extends the arrival burst to 378 families. The copies retain their request lengths, dependency graphs and tool delays. This pilot uses one paired seed, 42. Every policy completed all 113,238 requests. Each cell gives **mean / median / p99** in simulated seconds. [Doubled-cohort construction](queue-pressure.md#matched-load-pilot)

| Policy | Request E2E | Session | Multi-child fork | Family makespan |
| --- | ---: | ---: | ---: | ---: |
| FCFS | 6.879 / 4.118 / 51.33 | 244.62 / 163.90 / 1,376.25 | 328.87 / 285.32 / 902.18 | 868.04 / 877.94 / 1,725.58 |
| SPF | 6.817 / 2.676 / 70.92 | 240.88 / 170.19 / 1,370.36 | 323.76 / 279.29 / 798.84 | 872.46 / 830.76 / 1,721.09 |
| Oracle SJF | 6.336 / 2.531 / 73.17 | 229.71 / 146.60 / 1,391.92 | 341.23 / 257.60 / 874.61 | 856.07 / 852.87 / 1,712.75 |

SJF reduced mean request latency by 7.89% and median request latency by 38.54% versus FCFS. Request p99 rose 42.53%. Mean family makespan fell 1.38%, median fell 2.86% and p99 fell 0.74%. Compared directly with SPF, SJF cut mean family makespan by 1.88% and increased median family makespan by 2.66%. Mean time from a root spawn to its last direct child rose 3.76% under SJF versus FCFS.

Grouping these requests by isolated service time shows where the tail grew. For the shortest quarter, request p99 fell from 10.07 s under FCFS to 5.20 s under SJF. For the longest quarter, it rose from 94.62 to 199.68 s. Each quarter contains the same 28,310 requests across policies.

On the original 16/s seed 42, the SJF replica had at least two waiters on 5,376 of 56,623 admissions (9.5%). Doubling the cohort raised that share to 54,257 of 113,502 (47.8%). Of those 54,257 decisions, the service-time and prompt-length rankings chose different heads 38,986 times (71.9%). The comparison uses the queues actually seen under SJF. Requests picked in a different order can still enter the same continuous batch. [Per-seed admission checks](oracle-sjf-admissions.csv)

The simulator logged a final-token KV allocation failure on three requests under FCFS, four under SPF and one under SJF. All eight requests completed. Excluding the seven family copies with a failure in any policy gives mean family makespans of 867.44 s for FCFS, 873.01 s for SPF and 855.80 s for SJF. Shared queues allow an affected request to influence other families.

## Families that finished later

At 16 root families/s on seed 42, SJF cut mean request latency for the Oolong family `oolong-trec_coarse-L512k-q19000250__wnat__s0` from 4.662 to 4.488 s. The family finished in 78.76 s under SJF, up from 75.84 s under FCFS. The same 12 of its 26 requests formed the critical path in both runs. Their combined latency grew by 2.917 s, accounting for the entire increase in family makespan.

In the doubled replay, 62 of 378 families had a lower mean request latency and a longer makespan under SJF than under FCFS. Both changes exceeded 1% for 47 families. For example, in the second copy of the Commit0 Babel family (`commit0-c0nat1-neutral/commit0__babel__wnat__s1`), the mean across 747 requests fell from 8.90 to 8.76 s. The same 54 requests lay on the critical path. They took 182.86 s longer in total, extending family makespan from 717.14 to 900.00 s.

## Verification

The saved oracle contains all 54,098 distinct prompt/output shapes. An isolated replay on the new binary reproduced all 33 recalibration probes to the microsecond, including the smallest and largest service times. A separate 16/s seed-42 run with admission logging disabled reproduced the instrumented SJF workload report byte for byte and matched every engine metric. With the oracle disabled, the same binary reproduced the archived SPF workload report and all engine metrics apart from the build version.

For each SJF run, the audit rebuilt all eight queues from readiness, preemption and admission events. It checked the number of candidates and the selected request against the oracle at each admission. The workload verifier compared the simulated requests, token counts, dependency releases and completions against the source DAG. Each original replay had 58,479 dependency edges, and the doubled replay had 116,958. The family births and root request timestamps matched both controls exactly within each seed.

## Reproduction

Use the catalog and registry versions in the original study. Build the simulator from this branch. The study driver calls the original prompt-length policy `sjf` and the full-service policy `oracle-sjf`. To run the 16/s comparison in a fresh directory with an existing calibration, use the following commands from the repository root. Omitting `--reuse-oracle` recalibrates all shapes. [Environment and trace setup](README.md#reproduction)

```bash
study="$PWD/research/outputs/reproduce-oracle-sjf-16"
mkdir -p "$study"
go build -o "$study/blis" .
python3 -B research/writeups/request-scheduling-fanout/run.py "$study" \
  --binary "$study/blis" --rate 16 --arms fcfs sjf oracle-sjf split \
  --reuse-oracle research/outputs/fanout-request-scheduling/service.json
python3 -B research/writeups/request-scheduling-fanout/analyze.py "$study" \
  --arms fcfs sjf oracle-sjf split
```

To reconstruct the pilot input, start with the seed-42 JSONL and append the seed-43 families in file order. In the appended families, prefix each root `id` and every nested `agent_id` with `pressure-copy2/`. Compact JSON with one newline per family reproduces input SHA-256 `750f5d2290318ad2e24bb9332b7efcfaa48f385c0820fed62e95f6199b215699`. Replay that input at 16/s with seed 42 and the original service manifest.
