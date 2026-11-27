# Cache-aware shortest-prefix-first with JSQ

Against ordinary SPF with caching enabled, ranking by uncached prefill changed pooled mean family makespan by +0.02% at 4, −0.09% at 8 and −0.04% at 16 root families/s on the original 189-family cohort. In the doubled 16/s replay, the mean fell from 797.00 to 782.18 s (1.86%) on one matched seed. Both SPF variants used the same eight-way JSQ router.

## Family completion

All cells with three times give **mean / median / p99** in simulated seconds. The original cohort uses five matched seeds per rate. The doubled cohort uses one matched seed.

| Families | Root families/s | Cache-on FCFS | Cache-on ordinary SPF | Cache-aware SPF | Mean vs. cache-on FCFS |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | 456.06 / 420.01 / 1,153.88 | 456.23 / 420.08 / 1,151.90 | 456.32 / 420.85 / 1,155.14 | +0.06% |
| 189 | 8 | 462.49 / 427.39 / 1,161.81 | 462.29 / 426.35 / 1,158.85 | 461.86 / 427.81 / 1,160.24 | −0.14% |
| 189 | 16 | 464.54 / 429.86 / 1,161.47 | 465.01 / 429.25 / 1,161.44 | 464.83 / 428.46 / 1,163.10 | +0.06% |
| 378 | 16 | 799.65 / 815.42 / 1,572.85 | 797.00 / 758.84 / 1,566.37 | 782.18 / 755.01 / 1,558.88 | −2.18% |

Holding JSQ and FCFS fixed isolates the effect of enabling caching. Mean family makespan changed by −13.48%, −13.08%, −13.14% at 4, 8 and 16 families/s, respectively, and by −7.88% in the doubled cohort. The three cache-on arms above isolate the effect of queue order. [Cache-off controls](oracle-sjf-results.csv)

The paired, per-seed changes in mean family makespan versus ordinary SPF ranged from −0.05% to +0.08% at 4/s, −0.30% to +0.01% at 8/s, −0.17% to +0.07% at 16/s.

## How often cache hits changed the choice

Hit rates count locally reused prompt tokens across all eight replicas. The final column counts admissions for which cache-aware SPF and ordinary SPF would choose a different request from the same local waiting queue. It uses the queues observed on the cache-aware trajectory. An admission with a choice has at least two waiters.

| Families | Roots/s | FCFS hits | Ordinary SPF hits | Cache-aware SPF hits | Cache-aware admissions with a choice | Different from ordinary SPF |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | 46.65% | 46.55% | 46.48% | 14,560 / 283,102 (5.1%) | 3,536 / 14,560 (24.3%) |
| 189 | 8 | 46.03% | 46.07% | 46.10% | 17,810 / 283,119 (6.3%) | 4,298 / 17,810 (24.1%) |
| 189 | 16 | 46.02% | 45.83% | 46.05% | 18,056 / 283,110 (6.4%) | 4,335 / 18,056 (24.0%) |
| 378 | 16 | 27.90% | 29.37% | 30.77% | 50,381 / 113,612 (44.3%) | 6,384 / 50,381 (12.7%) |

## Request and family latency under higher pressure

| Cache-on policy, 378 families | Request mean / median / p99 | Session mean / median / p99 | Multi-child fork mean / median / p99 |
| --- | ---: | ---: | ---: |
| FCFS | 6.454 / 4.031 / 48.266 | 229.50 / 141.50 / 1,251.10 | 309.04 / 244.51 / 876.33 |
| Ordinary SPF | 6.235 / 2.546 / 65.294 | 221.44 / 145.86 / 1,246.49 | 299.99 / 240.26 / 770.22 |
| Cache-aware SPF | 6.170 / 2.491 / 64.865 | 219.04 / 145.76 / 1,228.72 | 293.14 / 233.56 / 771.26 |

Among the 378 families, 25 had a lower mean across their own requests and a later family completion with cache-aware SPF than with FCFS. Both differences exceeded 1% for 14 families.

For the 322-request Commit0 IMAPClient family (`commit0-c0nat4/commit0__imapclient__wnat__s1`), mean request latency fell from 7.17 to 4.66 s. The same 134 requests formed the critical dependency path under both policies. Their combined latency rose by 75.67 s, extending family makespan from 775.98 to 851.65 s. This family had zero final-token KV allocation failures.

## What counts as the shortest prefix

JSQ sends each request to a replica with the fewest unfinished requests. All eight replicas are eligible. Each replica starts with an empty GPU prefix cache. A request can reuse blocks resident on its assigned replica. Changing queue order can change when replicas finish work, where JSQ sends a later request, and which prefixes it finds there.

All three policies have prefix caching enabled. FCFS keeps queue order. Ordinary SPF sorts waiting requests by full prompt length. Cache-aware SPF sorts by the number of prefill tokens left to compute after local cache hits. For a request preempted during decode, this includes generated history that needs recomputation. The replica refreshes these sizes before each native batch formation. Equal sizes use arrival time, then request ID. The engine reserves blocks and records hits at admission. A fully cached prompt must still recompute its last block if it ends on a block boundary.

One decision in the doubled cohort shows how the rankings differ. At 5.138 s, the replica saw 3,520 reusable tokens in a 3,789-token Commit0 Marshmallow prompt. Its remaining 269 tokens put it ahead of a cold 1,145-token Mimesis prompt. Ordinary SPF would choose Mimesis from that queue.

## Workload and metrics

The workload contains 164 Commit0 and 25 Oolong families with 2,239 sessions and 56,619 requests. SWE-bench is excluded. Every request has trace-recorded 64-token prefix block identities. The replay preserves equality of those blocks within each family and uses request-specific tokens for the uncovered suffix. Distinct families, including the two copies in the doubled replay, have separate hash namespaces. For this model and configuration, the simulator resolves the v2 runner with contiguous 16-token KV blocks and zero bounded-replay tokens.

The three arms serve GPT-OSS-120B MXFP4 on eight B200 TP1 replicas, with native chunked prefill, continuous batching, the original KV limits and tool delays. At each of 4, 8 and 16 root families/s, the original cohort runs on seeds 42 through 46. The higher-pressure replay adds a second copy of each family, maintaining 16 roots/s and seed 42. Within each seed and rate, every policy receives the same root arrivals. Descendant arrivals follow simulated completions and the original dependency delays. [Doubled-cohort construction](queue-pressure.md#matched-load-pilot)

Family makespan measures elapsed time from family arrival to its last request completing. Each family contributes once to the family mean. Request latency measures arrival to client-visible completion. Each pool of five seeds contains 945 family observations across the same 189 families. Medians and p99s use pooled observations with linearly interpolated p99. Cache hit percentages divide first-admission local prompt-hit tokens by all logical prompt tokens. [All means, medians and p99s](cached-spf-results.csv) · [Cache hits and scheduling decisions by seed](cached-spf-admissions.csv)

## Verification and reproduction

Across the 15 original-cohort replays per policy, the simulator recorded 0 final-token KV allocation failures under FCFS, 1 under ordinary SPF and 0 under cache-aware SPF. The doubled run recorded 3, 0 and 2, respectively. All requests completed. Excluding the 4 doubled-cohort family copies that contained an affected request under any policy gives mean makespans of 796.40 s for FCFS, 793.68 s for ordinary SPF and 778.86 s for cache-aware SPF. Shared queues can transmit effects to other families. In the original cohort the corresponding change in mean family makespan versus ordinary SPF is −0.04% at 16/s after dropping 1 affected family/seed observation.

Every replay was checked against the source requests, prompt and generated token counts, family birth times, root arrivals and dependency releases. Engine counters account for each logical prompt token as locally reused or locally computed. The admission audit records the candidate sizes from the scheduling step, then checks the winner at each successful admission with multiple waiters. It also checks all request IDs, readmissions and scheduling delays against the final metrics. Changing the order within one batch can leave the requests with the same start time.

On an 18-family, 422-request replay, the release build reproduced the instrumented build's workload report byte for byte and all measured engine metrics. The stock cache-on SPF control also reproduced the archived simulator's results on this input. In a separate four-request test with one available batch slot, ordinary SPF admitted a cold 257-token prompt first. Both cache-aware builds admitted a 513-token prompt with one uncached token first.

Use the environment in the original reproduction instructions. The study driver calls ordinary SPF `sjf` and cache-aware SPF `cached-spf`. To reproduce the 16/s experiment in a fresh directory, run the following commands from the repository root. [Environment setup](README.md#reproduction)

```bash
study="$PWD/research/outputs/reproduce-cached-spf-16"
mkdir -p "$study"
go build -o "$study/blis" .
python3 -B research/writeups/request-scheduling-fanout/run.py "$study" \
  --binary "$study/blis" --rate 16 --arms fcfs sjf cached-spf --prefix-caching
python3 -B research/writeups/request-scheduling-fanout/analyze.py "$study" \
  --arms fcfs sjf cached-spf --prefix-caching
```
