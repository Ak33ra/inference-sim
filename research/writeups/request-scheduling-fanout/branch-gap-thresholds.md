# Family slowdown and the minimum lead for clairvoyant branch priority

At 16 root families/s on the original cohort, removing the 20-second cutoff brought mean slowdown with two replicas reserved from **4.752× to 3.981×**. Shared FCFS achieved **3.798×**. Opening eligibility to more requests recovered much of the capacity lost to reservation. Prioritizing the longest branch on all eight shared replicas gave **3.803×** even with no cutoff.

Use **zero seconds with shared replicas** as the clairvoyant branch-priority comparison. This lets a one-microsecond forecast lead qualify, preserves FCFS on ties, and measures how much knowing the longest remaining branch can buy. The policy knows the future call sizes, dependencies and fixed delays. Placement, batching and cache hits still affect actual completion. For this workload, shared FCFS is a competitive baseline. [Per-seed and pooled times and slowdowns](branch-gap-slowdown.csv) · [Eligibility, placement and queue decisions](branch-gap-threshold-decisions.csv)

## Comparing the middle arrivals with Anthony’s results

The cache-off follow-up runs both reservation policies at Anthony’s arrival rate and at 16 roots/s. It also repeats the cutoff sweep with the same inputs as the cache-on runs below. [Matched cache-off comparisons](branch-gap-cache-off.md)

Anthony ran every family to completion. For the reported family metrics he sorted roots by arrival within each seed and dropped the first and last `floor(0.10 × N)`. That keeps arrivals 19–171 of 189, or 765 family observations over five seeds. The doubled replay keeps arrivals 38–341 of 378, or 304 observations on seed 42. Every policy is scored on the same family IDs for a given seed. Whole-batch makespan spans the full replay. [Anthony’s analysis](../three-tier-routing/replicate.py) · [Trimmed and full results by seed](branch-gap-slowdown.csv)

At 16 roots/s on the original cohort, shared zero-cutoff priority raised mean slowdown by **0.22%** versus shared FCFS after trimming, compared with **0.15%** across all arrivals. Reserving two replicas with zero-cutoff priority raised it by **4.57%** after trimming and **4.84%** across all arrivals. The first slowdown column below gives the full-cohort comparison. The next three use the retained families and the cache-on isolated reference.

| Policy | Minimum lead | All-arrival mean | Trimmed mean | Trimmed median | Trimmed p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Shared FCFS | — | 3.798× | 3.811× | 3.535× | 9.067× |
| Shared branch priority | 0 s | 3.803× | 3.819× | 3.531× | 9.031× |
| Reserved FCFS | 0 s | 3.983× | 3.992× | 3.773× | 10.565× |
| Reserved branch priority | 0 s | 3.981× | 3.985× | 3.764× | 10.563× |
| Reserved branch priority | 5 s | 4.585× | 4.601× | 4.406× | 11.573× |
| Reserved branch priority | 20 s | 4.752× | 4.766× | 4.445× | 11.713× |

Using Anthony’s published isolated-time denominator as well as his trim, our mean slowdowns at 16 roots/s were **3.695×** for shared FCFS, **3.703×** for shared zero-cutoff priority and **3.864×** for reserved zero-cutoff priority. In Anthony’s own lower-rate, cache-off experiment, his three-tier policy reduced mean slowdown from **2.144× to 1.960×** on the middle arrivals (8.59%) and from **2.072× to 1.909×** on all arrivals (7.89%). His reservation benefit persists under both scoring rules. [Three-tier experiment and configuration](../three-tier-routing/README.md)

The doubled trace illustrates why both populations are worth reporting. On its single seed, shared zero-cutoff priority raised p99 from 14.484× to 14.843× over all arrivals, but lowered it from 14.301× to 14.161× over the middle arrivals. Our 16 roots/s runs measure a burst followed by a long drain. In the five original-cohort FCFS runs, all roots had arrived by 10.71–12.21 s and the last family finished at 3,650–3,657 s. Trimming reproduces the arrival sampling rule while the retained families still experience that drain.

## Full-cohort family and batch outcomes at 16 roots/s

All rows include the entire cohort. Times are simulated seconds. Mean, median and p99 slowdown use each family's best observed isolated cache-on JSQ time. The final column uses the published cache-off isolated-routing time for comparison with the three-tier study. The 5-second cutoff was tested at 16 roots/s.

### 189 families, five seeds

| Policy | Minimum lead | Mean family s | Batch s | Mean slowdown | Median slowdown | p99 slowdown | Mean on published reference |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Shared FCFS | — | 464.54 | 3,654.24 | 3.798× | 3.531× | 9.044× | 3.681× |
| Shared branch priority | 20 s | 464.83 | 3,651.62 | 3.802× | 3.523× | 8.994× | 3.685× |
| Shared branch priority | 5 s | 464.99 | 3,652.61 | 3.805× | 3.520× | 9.077× | 3.687× |
| Shared branch priority | 0 s | 464.91 | 3,651.89 | 3.803× | 3.529× | 8.983× | 3.686× |
| Reserved FCFS | 20 s | 559.38 | 3,709.61 | 4.750× | 4.423× | 11.571× | 4.603× |
| Reserved FCFS | 5 s | 544.54 | 3,715.53 | 4.585× | 4.415× | 11.455× | 4.443× |
| Reserved FCFS | 0 s | 486.38 | 3,675.68 | 3.983× | 3.775× | 10.341× | 3.861× |
| Reserved branch priority | 20 s | 559.80 | 3,710.96 | 4.752× | 4.445× | 11.671× | 4.605× |
| Reserved branch priority | 5 s | 544.11 | 3,714.11 | 4.585× | 4.406× | 11.273× | 4.442× |
| Reserved branch priority | 0 s | 486.17 | 3,677.24 | 3.981× | 3.764× | 10.212× | 3.859× |

### 378 family copies, seed 42

| Policy | Minimum lead | Mean family s | Batch s | Mean slowdown | Median slowdown | p99 slowdown | Mean on published reference |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Shared FCFS | — | 799.65 | 4,026.19 | 6.877× | 6.667× | 14.484× | 6.661× |
| Shared branch priority | 20 s | 799.58 | 4,024.03 | 6.902× | 6.767× | 15.274× | 6.686× |
| Shared branch priority | 5 s | 798.91 | 4,034.88 | 6.858× | 6.653× | 14.982× | 6.643× |
| Shared branch priority | 0 s | 797.66 | 4,036.82 | 6.862× | 6.703× | 14.843× | 6.649× |
| Reserved FCFS | 20 s | 996.48 | 4,174.19 | 8.733× | 8.582× | 18.566× | 8.457× |
| Reserved FCFS | 5 s | 967.79 | 4,158.45 | 8.417× | 8.376× | 18.330× | 8.150× |
| Reserved FCFS | 0 s | 834.66 | 4,045.85 | 7.151× | 6.948× | 15.828× | 6.927× |
| Reserved branch priority | 20 s | 997.19 | 4,174.83 | 8.726× | 8.617× | 18.536× | 8.449× |
| Reserved branch priority | 5 s | 969.08 | 4,159.45 | 8.471× | 8.417× | 18.465× | 8.202× |
| Reserved branch priority | 0 s | 821.30 | 4,031.01 | 7.039× | 7.003× | 15.850× | 6.818× |

## Across arrival rates

Each cell gives the percent change in mean cache-on family slowdown. The first two comparisons use shared FCFS as the control. The third compares local queue policies while holding reserved eligibility fixed. Negative values mean faster completion relative to isolation.

| Families | Roots/s | Minimum lead | Shared branch priority vs. shared FCFS | Reserved FCFS vs. shared FCFS | Reserved branch priority vs. reserved FCFS |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 189 | 4 | 20 s | -0.14% | +24.28% | -0.01% |
| 189 | 4 | 0 s | +0.01% | +4.36% | -0.27% |
| 189 | 8 | 20 s | -0.02% | +24.61% | +0.01% |
| 189 | 8 | 0 s | -0.26% | +4.79% | -0.41% |
| 189 | 16 | 20 s | +0.12% | +25.07% | +0.05% |
| 189 | 16 | 5 s | +0.19% | +20.73% | -0.01% |
| 189 | 16 | 0 s | +0.15% | +4.89% | -0.05% |
| 378 | 16 | 20 s | +0.37% | +27.00% | -0.09% |
| 378 | 16 | 5 s | -0.28% | +22.41% | +0.64% |
| 378 | 16 | 0 s | -0.21% | +4.00% | -1.58% |

## Where the cutoff mattered

On the 189-family trace at 16 roots/s, lowering the cutoff from 20 seconds to zero increased routing boosts with shared replicas from 3,643 to 24,176 across five seeds. It increased FIFO reversals from 153 to 1,520. In 528 of those 1,520 cases, the displaced head actually started at a later simulated time. The fraction of boosted requests whose branch ultimately finished last at its join was 84.7% at 20 seconds, 87.8% at 5 seconds and 76.5% at zero. These fractions use the completion order under each policy, which the policy can itself change.

With hard reservations the same threshold also gates access to the two protected replicas. Those two served 1.03%, 3.40% and 11.23% of all requests at 20, 5 and 0 seconds respectively. At zero the matched reserved FCFS control and reserved branch priority had mean slowdown of 3.983× and 3.981×. Most of the recovery came from letting more requests use the reserved pair.

On the doubled trace, the same Commit0 `attrs` family finished last in every run, along the same 661-request path. Shared priority at zero moved 9,023 requests ahead of FIFO, compared with 558 at 20 seconds. In 6,992 of those 9,023 cases the displaced request started later. Of the 44 eligible requests on the batch-determining path at zero, none overtook a FIFO head. Ten requests on that path were overtaken. Mean slowdown changed from 6.877× for shared FCFS to 6.862×, while p99 rose from 14.484× to 14.843× and the batch finished 10.63 seconds later. The pressure result describes one arrival seed.

## Earlier request policies

Several policies shortened the mean family time in seconds while increasing mean and p99 slowdown. These matched replays at 16 roots/s use 378 family copies and seed 42. Slowdown uses the cache-matched isolated reference in each group. Every earlier measured arm has per-seed and pooled statistics for 4, 8 and 16 roots/s in the CSV. [Request-policy slowdown](request-policy-slowdown.csv)

| Prefix caching | Policy | Mean family s | Whole batch s | Mean slowdown | Median slowdown | p99 slowdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Off | FCFS | 868.04 | 4,080.07 | 7.21× | 6.96× | 15.86× |
| Off | Shortest prefix first | 872.46 | 4,019.07 | 8.71× | 6.43× | 46.69× |
| Off | Clairvoyant request SJF | 856.07 | 4,064.19 | 7.52× | 6.49× | 25.27× |
| On | FCFS | 799.65 | 4,026.19 | 6.88× | 6.67× | 14.48× |
| On | Shortest prefix first | 797.00 | 3,949.09 | 8.17× | 6.15× | 45.17× |
| On | Cache-aware shortest prefix first | 782.18 | 3,932.03 | 7.47× | 6.10× | 37.09× |
| On | CAAS adaptation | 789.09 | 4,065.41 | 7.01× | 6.32× | 21.77× |

## Measuring slowdown

For each family and arrival seed, divide the time from root arrival to the last descendant completion by that family's isolated completion time. A 3× slowdown means that the family took three times as long under load. Each family contributes once per seed. Mean, median and p99 are computed over those ratios. A mean in seconds weights a second saved on a short family the same as one saved on a long family. Mean slowdown gives the short family more weight for that same second.

The primary denominator for the cache-on runs is the fastest of five isolated FCFS replays of that family. Every replay starts with empty caches on eight B200 replicas, uses JSQ, retains the recorded tool delays and lets siblings compete within the family. The seeds vary JSQ tie-breaking. The best observed time is an empirical reference. The second denominator is the cache-off `optimal_s` from Anthony’s original routing study, which optimized fork placement in isolation. Using it reproduces the original metric, including its routing approximation on a few forks. [Cache-on isolated times for every family and seed](isolated-jsq-cache-on.csv) · [Published isolated-routing method](../../outputs/optrouting/README.md#how-exact-the-optimum-is)

The main sample includes all 189 families under each of five arrival seeds, or 945 observations per policy and rate. For the 378-family replay, each copy uses the isolated time of its original family and contributes its own loaded time. The CSV also reproduces Anthony’s arrival-rank trim, removing the first and last 18 families per 189-family seed or 37 per doubled seed. Whole-batch time is first root birth to last family completion, averaged over seeds. The percentiles pool family observations before interpolation.

## Verification

The 66 new loaded replays passed source-DAG accounting and token checks. The original comparison supplied 48 already verified 20-second replays and 16 FCFS controls. Each comparison holds the family IDs, exact root arrival timestamps, work, cache setting and eight-replica capacity fixed within a seed. Each original-cohort run completed 56,619 requests, each doubled run 113,238. An independent reconstruction checked placement, admission choices and remaining-work forecasts against the simulator event stream, using the [timestamp exclusions from the original verification](branch-gap.md#verification).

All 945 isolated replays passed family-level accounting and used the same engine settings as loaded FCFS. Across families the median ratio of the published to cache-on isolated time was 1.024, with a range of 0.971–1.179. Reapplying the published denominator and middle-arrival trim to the collaborator's original 765 observations reproduced mean slowdown **2.144×** for JSQ and **1.960×** for the three-tier policy. That experiment ran cache-off at 0.223837 roots/s and classified whole families by isolated duration. [Three-tier reservation results](../three-tier-routing/README.md)

Across unique policy/seed runs there were 27 final-token KV allocation warnings on the original cohort and 21 on the doubled cohort. The simulator counted those requests as completed. Excluding the same 18 affected family copies across all ten doubled arms gives mean slowdowns of 6.937× for shared FCFS, 6.927× for shared priority at zero, and 7.110× for reserved priority at zero. Other families still experienced the original queues. The decision CSV records the warning counts by run.

## Reproduction

Use the binary, environment variables and service manifest from the [branch-priority setup](branch-gap.md#reproduction). Supply the cutoff explicitly to reproduce the historical 20-second arm or the 5-second sensitivity. The CLI default is now zero. For example, the following commands run and analyze the five-seed 16 roots/s case.

```bash
driver=research/writeups/request-scheduling-fanout
arms=(fcfs branch-gap reserved-fcfs reserved-branch-gap)
for gap in 0 5 20; do
  study="$experiment/gap-$gap/189-16"
  python3 -B "$driver/run.py" "$study" --binary "$experiment/blis" \
    --prefix-caching --rate 16 --branch-gap-manifest "$manifest" \
    --branch-gap-seconds "$gap" --arms "${arms[@]}" --jobs 2
  python3 -B "$driver/analyze.py" "$study" --prefix-caching --arms "${arms[@]}"
done
```

Use rates 4 and 8 for their zero- and 20-second comparisons. For the doubled 16/s cohort, pass `--double-cohort --seeds 42` to both commands. The analyzer writes `analysis/family_slowdown.csv` alongside the raw measurements. Running `python3 -B "$driver/family_slowdown.py" "$study"` adds the same file to an already verified study. To reconstruct the checked-in cache-on denominators from the original cohort, run the following command and compare the resulting CSV to the reference.

```bash
python3 -B "$driver/isolated_family_reference.py" "$experiment/isolated" \
  --input "$experiment/gap-0/189-16/runs/fcfs-s42/input.jsonl" \
  --binary "$experiment/blis" --jobs 2
cmp "$experiment/isolated/isolated-jsq-cache-on.csv" "$driver/isolated-jsq-cache-on.csv"
```
