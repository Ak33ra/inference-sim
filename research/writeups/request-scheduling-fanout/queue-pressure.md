# When can shortest-prefix-first change an admission?

Doubling the cohort at the same 16 root families/s increased the share of FCFS admissions with a strictly shorter prompt waiting from 6.9% to 43.6% on seed 42. Under that load, shortest-prefix-first reduced median request latency by 35.0% and increased p99 by 38.1%. Mean request latency fell 0.90% while mean family makespan rose 0.51%.

At 16 root families/s, all 189 families were active together on every seed. The last root arrived after 10.7–12.2 simulated seconds. The FCFS runs continued for roughly 3,740 seconds as dependencies and tool delays released more requests. Starting those same roots sooner leaves little room to increase the peak number of active families.

Across the five seeds, just 706 of 149,464 one-second FCFS replica intervals (0.47%) averaged at least two waiting requests. That time-based measure includes the drain and can miss short queues around admissions. The admission counts below measure those opportunities directly. The small mean family difference also hides gains and losses. Shortest-prefix-first sped up 165 of 945 matched family/seed observations by more than 1% and slowed down 144 by more than 1%. [Five-seed comparison](arrival-rates.md)

## Matched load pilot

Both FCFS and shortest-prefix-first use JSQ across eight B200 replicas, GPT-OSS-120B MXFP4, TP1, native batching and disabled prefix caching. The original cohort contains the 164 Commit0 and 25 Oolong families. The doubled cohort appends a second copy of each family, with distinct IDs and the same requests, dependencies and tool delays. The first cohort retains its original seed-42 order and root arrivals. The second follows the seed-43 family order. The Poisson process continues at 16/s throughout, with seed 42 for both policies. This is one paired load diagnostic.

The probe records when a request finishes preparation and enters a replica's waiting queue. At each successful admission it records the actual request, the queue length and the shortest waiting prompt. The queue length includes the request being admitted. Batch admissions count in order, so two requests admitted in the same step can both start at the same simulated time. Queue wait runs from the end of preparation to first admission. End-to-end request latency also includes preparation and model execution.

| FCFS admission decisions | 189 families | 378 families |
| --- | ---: | ---: |
| Total admissions, including readmissions after preemption | 56,628 | 113,590 |
| At least two requests waiting | 5,898 (10.4%) | 54,365 (47.9%) |
| A strictly shorter prompt was waiting | 3,913 (6.9%) | 49,508 (43.6%) |
| That shortest prompt waited until a later step | 2,994 (5.3%) | 46,937 (41.3%) |
| Maximum queue length seen at admission | 23 | 104 |

Under FCFS, mean queue wait grew from 44 ms to 1.86 s as the cohort doubled. Under shortest-prefix-first it grew from 30 ms to 1.62 s. With 189 families, shortest-prefix-first cut p99 queue wait from 707 ms to 338 ms. With 378 families, it raised p99 queue wait from 9.33 s to 33.05 s.

## What finished sooner?

All times below are simulated seconds for the 378-family cohort. Each row summarizes the same objects under both policies. The two copies reached a peak of 378 active families, and the last root arrived at 21.62 s. [Counts and elapsed times for all four runs](queue-pressure.csv)

| Elapsed time | FCFS mean | SPF mean | FCFS median | SPF median | FCFS p99 | SPF p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Request | 6.879 | 6.817 | 4.118 | 2.676 | 51.33 | 70.92 |
| Session | 244.62 | 240.88 | 163.90 | 170.19 | 1,376.25 | 1,370.36 |
| Multi-child fork | 328.87 | 323.76 | 285.32 | 279.29 | 902.18 | 798.84 |
| Family makespan | 868.04 | 872.46 | 877.94 | 830.76 | 1,725.58 | 1,721.09 |

The longest prompts account for part of the request-tail increase. Among requests in the top quarter by prompt length (at least 17,944 tokens), p99 end-to-end latency rose from 71.28 s to 193.03 s. In the bottom quarter (at most 4,525 tokens), p99 fell from 16.82 s to 15.04 s.

## Verification and limits

The instrumented 189-family controls reproduced both archived workload reports byte for byte and all engine metrics except build metadata. The doubled runs shared root arrival timestamps, completed all 113,238 requests each and passed verification against all 116,958 source dependency edges. Independent replay reconstructed each replica's queue from readiness, preemption and admission events. It checked the candidate count, shortest waiting prompt and actual selection at every admission in all four runs.

The doubled FCFS run recorded three final-token KV allocation failures and shortest-prefix-first recorded four. The simulator marked those requests complete. Both original controls recorded zero. Excluding the six family copies containing an affected request leaves mean makespan at 867.22 s for FCFS and 872.53 s for shortest-prefix-first. Shared-queue effects could still reach other families. The latency differences at the higher load describe this seed.
