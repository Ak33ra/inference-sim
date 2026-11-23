# Routing experiment under load, prefix caching off

This experiment compares llm-d router configurations against JSQ on the commit0 agentic workload,
under a Poisson load chosen to give realistic queueing. The harness is
`research/outputs/routing-noprefix/experiment.py`.

## Fixed setup

| Item | Value |
| --- | --- |
| Workload | All 164 commit0 families from `traces/commit0-fanout-buckets/*/traces.jsonl.zst`, the same set as `research/outputs/optrouting/`. Each family is used exactly once per run. |
| Serving | `research/configs/semiclosed/commit0-overlap-jsq-8replicas.json`: GPT-OSS-120B (mxfp4) on 8 × B200 TP1 replicas, `ib-400g`, engine as in that file. |
| Prefix caching | Off (`enable_prefix_caching: false`). The harness asserts this. |
| Mode | Semi-closed replay (`research/scripts/semi_closed.sh`), with timing-inferred joins. Roots arrive by Poisson; child sessions and later requests follow the DAG. |
| Order | For each seed, the families are shuffled with `random.Random(seed)` before arrival times are assigned. Arrivals follow file order, and the unshuffled order would put all wide families last. |
| Arrivals | Poisson root arrivals at rate λ families/s, seeded by the same seed. The first family arrives at t = 0. One seed gives the same exponential gaps at every λ, scaled by 1/λ (common random numbers). |
| Seeds | 42, 43, 44, 45, 46. Each seed sets the shuffle, the arrival times and the router tie-breaking (`run.seed`). |
| Inputs | blis-catalog `0.3.0`, blis-registry `v0.2.0`, Go 1.27.2, the same as optrouting. |

## Metric

For family *i*:

`slowdown_i = loaded root end-to-end latency_i / optimal isolated root latency_i`

- **Numerator:** the family makespan in the loaded run, from the root's first arrival to the
  family's last completion, including joins. This is `makespan_us` in `workload.json`.
- **Denominator:** `optimal_s` from `research/outputs/optrouting/data/root_e2e.csv`, the best any
  work-conserving routing can do when the family runs alone on the 8 replicas.

**Trim.** Within each run, families are ranked by arrival time. The first and last 10%
(`floor(0.1 × 164)` = 16 at each end) are dropped as warmup and drain, which leaves 132 per seed.

**Statistics.** Median, mean and p99 of slowdown, pooled over the 5 seeds (660 values). p99 uses
`statistics.quantiles(method="inclusive")`. Per-seed statistics are kept as well, to show the
spread between seeds.

**Caveat.** For one family, `moviepy` with a 67-child fork, the optimal denominator is an upper
bound rather than proven optimal: its fork search stopped at 53.74 s against a 48.44 s bound. Its
slowdown may therefore be slightly understated.

## Load calibration

λ is tuned once under JSQ (`research/configs/routers/jsq.yaml`) and then held fixed for every
router.

- **Target:** a pooled, trimmed **mean slowdown of 2.0** under JSQ.
- **Reference point:** the λ that gives a mean of 1.5 is also found, to show how sensitive the
  load is to the target.

`experiment.py calibrate` runs an 8-point geometric grid of λ from 0.005 to 0.64 families/s. It
then bisects log λ for each target until the bracket is within 2%. It writes
`data/calibration.json`.

| JSQ mean slowdown target | λ (families/s) | Pooled median / mean / p99 | Per-seed mean range |
| --- | --- | --- | --- |
| **2.0 (the experiment's load)** | **0.223837** | 1.962 / 1.997 / 3.529 | 1.875–2.118 |
| 1.5 | 0.145139 | 1.470 / 1.499 / 2.326 | 1.386–1.597 |

A 2.0× load needs a root arrival rate **1.54× higher** than 1.5× (+0.0787 families/s). Every
router runs at **λ = 0.223837 families/s**. At that rate, 164 arrivals span about 730 s on
average, which is shorter than the longest family (3,385 s isolated).

JSQ mean slowdown rises steadily with λ (pooled over seeds, trimmed; full detail in
`data/calibration.json`):

| λ (families/s) | 0.005 | 0.01 | 0.02 | 0.04 | 0.08 | 0.16 | 0.32 | 0.64 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Mean slowdown | 1.005 | 1.008 | 1.016 | 1.046 | 1.159 | 1.597 | 2.396 | 2.926 |

At 0.64/s every family arrives within about 4 minutes, so the curve flattens: with only 164
arrivals, the load can't keep building.

The JSQ reference result at the chosen rate is in `data/runs/jsq-r0.223837/`.

## Running

```bash
source .inference-sim-env/activate          # Go 1.27.2, BLIS_CATALOG, BLIS_REGISTRY
cd research/outputs/routing-noprefix
python3 -I experiment.py calibrate                                   # → data/calibration.json
python3 -I experiment.py run --router jsq=../../configs/routers/jsq.yaml --rate <λ>
python3 -I experiment.py run --router <name>=<endpoint-picker.yaml> --rate <λ>
```

- **Output of `run`:** each `run` writes `data/runs/<name>-r<λ>/families.csv` (one row per family
  and seed, with a `kept` flag for the trim) and `summary.json` (pooled and per-seed statistics).
- **Caching:** runs are cached in `work/runs/`. Rerunning reuses finished runs.
- **Parallelism:** `--jobs` sets how many runs go in parallel, 5 by default. Each run needs a few
  GB of RAM.

## Routers under test

Every router runs at λ = 0.223837 families/s with the setup above, and is compared with JSQ at
the same λ, seed and workload.

### Preliminary 1: reserved servers for short families (planned)

**Idea.** At this load nothing queues: every request joins a batch on arrival, and slowdown comes
from requests sharing a server. Short families suffer most in ratio terms, because their
denominators are small. Reserving servers for them shields them from long-family interference.

**Classes.** Each family is S (short) or L (long) by its optrouting isolated optimum
(clairvoyant). All requests of a family, root and subagents alike, carry the family's class.

**Policy.**

- 2 of the 8 servers (`instance_0`, `instance_1`) are reserved.
- **S requests:** JSQ (`active-request-scorer` + `max-score-picker`) over all 8 servers.
- **L requests:** the same JSQ over the 6 unreserved servers only.

**Deviations from the fixed setup, for speed:**

- **Workload:** commit0 + Oolong mixed (189 families, `--datasets commit0,oolong`).
- **Seed:** 42 only. Trim 10% at each end (18 families), leaving 153.

**Variants.** Families are sorted by optimum; S is the shortest *n*. The work share uses a rough
proxy (prompt tokens + 10 × output tokens) and only guides the choice.

| Variant | S families | Cutoff (optimum) | S work share | Oolong families in S |
| --- | --- | --- | --- | --- |
| `reserve2-s50` | shortest 94 of 189 (50%) | ≤ 121.7 s | ~29% | 25 of 25 |
| `reserve2-s25` | shortest 47 of 189 (25%) | ≤ 53.9 s | ~8% | 23 of 25 |

The 50% split roughly matches the reservation's 2/8 = 25% of capacity. The 25% split tests a
reservation that is mostly idle.

**Baseline.** JSQ on the same mix, seed 42 (cached run from
`data-commit0-oolong/runs/jsq-r0.223837/`): median 1.986, mean 2.044, p99 3.685 (n = 153).

**Reported per variant:** pooled median / mean / p99 slowdown, and the same for S and L
separately (with S and L as defined by that variant, also computed for the JSQ baseline). The
counts of requests each server received are a check that L never reached a reserved server.

**Implementation** (research-only, stock llm-d plugins where possible):

1. **Class on the request.** The weka-dag family line accepts an optional `slo_class` string;
   semi-closed replay sets it as `SLOClass` on each of the family's requests. The gateway already
   sends it to the router as the `x-llm-d-inference-objective` header. With no
   `InferenceObjective` manifests, every class has priority 0 and the engine scheduler stays FCFS,
   so the class changes nothing but the profile choice.
2. **Router profile by header.** `header-profile-handler` on `x-llm-d-inference-objective` picks
   scheduling profile `S` or `L`. BLIS refuses this plugin today ("its request headers are not
   produced by the simulated workload"); it is allowed on the research branch.
3. **Reserved servers.** Profile `L` adds `label-selector-filter` excluding pods labelled
   `research.blis/tier: reserved`. Pool labels in BLIS apply per role, not per server, so a
   research-only environment variable `BLIS_RESEARCH_INSTANCE_LABELS` (JSON, instance id →
   labels) adds labels to individual servers.
4. **Harness.** `experiment.py run --reserve N --short-frac F` writes a per-variant family file
   with `slo_class`, a router config, and S/L statistics.

**Validation before trusting the result.** With the class set but both profiles identical to JSQ,
the run must reproduce the JSQ baseline exactly (the header and labels alone change nothing).
In the variant runs, no L request may land on `instance_0` or `instance_1`.

Code changes live on branch `research/reserved-short`, not `main`. `header-profile-handler` is an
Alpha plugin, so tagged runs pass the router flag `--allow-experimental-plugins=true` (with BLIS's
two default flags) through `serving.router.epp_flags`, which `research/semiclosed/run.py` now
accepts.

**Results** (seed 42, commit0 + Oolong, λ = 0.223837, trimmed, n = 153; outputs in
`research/outputs/routing-noprefix/data-commit0-oolong-s42-f{0.5,0.25}/runs/`):

| Run | All: median / mean / p99 | S mean | L mean |
| --- | --- | --- | --- |
| JSQ, S/L as 50% split | 1.986 / 2.044 / 3.685 | 2.299 | 1.793 |
| Control (tags, labels, flags; JSQ in both profiles) | identical to JSQ for every family | 2.299 | 1.793 |
| `reserve2-s50` | 1.985 / 2.027 / 3.680 | 2.208 | 1.847 |
| JSQ, S/L as 25% split | 1.986 / 2.044 / 3.685 | 2.338 | 1.944 |
| `reserve2-s25` | 2.018 / 2.146 / 4.204 | 1.350 | 2.419 |

- **Validation:** the control matches JSQ exactly for all 189 families, so the class header, the
  labels and the router flags change nothing on their own. No L request reached `instance_0` or
  `instance_1` in either reservation run.
- **`reserve2-s50`:** S gains 4% and L loses 3%; overall the mean is 0.9% lower, and the median and
  p99 are unchanged. S work (~29%) slightly exceeds the reserved capacity (25%), so the reserved
  servers fill up with S traffic: each handled about 5,600 requests, against about 7,600 on each
  unreserved server.
- **`reserve2-s25`:** S nearly isolated (mean 2.34 → 1.35), but S is only ~8% of the work. L is
  squeezed onto 6 servers (1.94 → 2.42), so the overall mean (+5%) and p99 (+14%) get worse.
- One seed only: the differences for `reserve2-s50` are small enough to be within seed noise.

**Split ablation** (2 reserved servers, seeds 42–46, pooled n = 765 per split; driver
`research/outputs/routing-noprefix/ablate.sh`; per-run outputs in
`data-commit0-oolong-s<seed>-f<split>/`). S/L changes compare each class with the same families
under JSQ. Active = time-averaged active requests per server, reserved / unreserved.

| S split | S cutoff | All: median / mean / p99 | Mean vs JSQ | p99 vs JSQ | Per-seed mean change (wins) | S change | L change | Active |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| JSQ | — | 2.069 / 2.144 / 4.494 | — | — | — | — | — | — |
| 25% | ≤ 53.9 s | 2.066 / 2.205 / 4.406 | +2.8% | −2.0% | +1.5 to +5.0% (0/5) | −40.8% | +20.8% | 2.6 / 15.9 |
| 30% | ≤ 67.4 s | 1.947 / 2.104 / 4.105 | −1.9% | −8.6% | −3.7 to +0.4% (4/5) | −35.6% | +15.8% | 3.8 / 14.8 |
| 35% | ≤ 77.4 s | 1.918 / 2.041 / 3.943 | −4.8% | −12.3% | −7.8 to −3.2% (5/5) | −30.3% | +11.9% | 4.9 / 13.9 |
| **40%** | ≤ 100.3 s | **1.904 / 2.017 / 3.796** | **−6.0%** | **−15.5%** | −8.8 to −3.5% (5/5) | −23.2% | +8.4% | 6.1 / 13.1 |
| 45% | ≤ 111.4 s | 1.995 / 2.067 / 3.924 | −3.6% | −12.7% | −6.8 to −1.3% (5/5) | −10.8% | +3.8% | 8.2 / 12.0 |
| 50% | ≤ 121.7 s | 2.008 / 2.100 / 4.314 | −2.0% | −4.0% | −3.5 to −0.8% (5/5) | −5.7% | +2.6% | 9.1 / 11.7 |
| 60% | ≤ 143.6 s | 2.044 / 2.141 / 4.548 | −0.2% | +1.2% | −0.5 to +0.5% (4/5) | −0.8% | +1.0% | 10.2 / 11.3 |

- **The turn is at about 40%.** Mean, median and p99 are all best there, and 40% beats JSQ on
  every seed. Below 30%, L's loss outweighs S's gain and the reservation is worse than JSQ on
  the mean. Above 45%, S fills the reserved servers and the effect fades.
- **Active requests** count a request from arrival to completion, over the trimmed window
  (series per second in `active-s<seed>.csv`). The best split keeps the reserved servers at
  about half the active requests of the unreserved ones; at 25% they sit nearly idle, and at
  60% they are nearly level.
- No L request reached a reserved server in any run.

**Reserved-server count** (seed 42 only, coarse 10% steps then 5% around the best; same driver
with `RESERVE=1` or `RESERVE=3`, outputs in `data-commit0-oolong-s42-f<split>-k<K>/`). Mean
slowdown change against JSQ (seed 42: median 1.986, mean 2.044, p99 3.685):

| S split | 10% | 15% | 20% | 25% | 30% | 35% | 40% | 45% | 50% | 55% | 60% | 70% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 reserved | +4.6% | −0.2% | **−2.7%** | −2.2% | −2.6% | −2.1% | −1.2% | | +0.0% | | −0.1% | −0.1% |
| 2 reserved | | | | +5.0% | +0.4% | −3.2% | **−3.5%** | −1.3% | −0.9% | | −0.0% | |
| 3 reserved | +47.8% | | +29.9% | | +11.2% | | −0.7% | **−3.2%** | −2.7% | −1.2% | −0.6% | −0.0% |

Best split per reserved-server count (seed 42):

| Reserved | Best S split | Median / mean / p99 | S change | L change | Active reserved / unreserved |
| --- | --- | --- | --- | --- | --- |
| 1 | 20% | 1.941 / 1.990 / 3.454 | −40.6% | +10.0% | 2.3 / 12.0 |
| 2 | 40% | 1.941 / 1.974 / 3.300 | −19.3% | +9.8% | 6.1 / 12.0 |
| 3 | 45% | 1.902 / 1.979 / 3.367 | −23.0% | +16.9% | 6.0 / 13.1 |

- The three optima are within 1 point of each other (−2.7%, −3.5%, −3.2%), which is about the
  single-seed noise seen for 2 servers. One seed can't rank the reserved-server counts.
- The best split grows with the reservation, but less than in proportion: 20%, 40%, 45% of
  families for 12.5%, 25%, 37.5% of capacity.
- Too few S families is costly, and more so with more servers reserved: at 10% S, 3 reserved
  servers give +47.8% (L packed onto 5 servers, 25 active requests each).
- 1 reserved server has a flat optimum (−2.1% to −2.7% from 20% to 35%), so it is the least
  sensitive to the cutoff.

### Preliminary 2: three priority tiers

**Policy.** Families sorted by isolated optimum are cut into P1 (shortest F1 of families), P2 (up
to F2) and P3 (the rest). `instance_0–1` serve P1 only, `instance_2–3` serve P1 and P2, and
`instance_4–7` serve everyone. Each class runs JSQ over the servers it may use: P1 over 8, P2
over 6, P3 over 4. Router `research/configs/routers/jsq-3tier.yaml` (profiles P1/P2/P3 by the
objective header; `label-selector-filter` on `research.blis/tier` = `p1` / `p12`); harness
`experiment.py run --tiers F1,F2 --tag-classes`; driver `ablate3.sh`; outputs in
`data-commit0-oolong-s42-t<F1>-<F2>/`. No request ran on a server its class is barred from in any
run.

**Sweep** (seed 42 only; JSQ: median 1.986, mean 2.044, p99 3.685). Mean slowdown change against
JSQ, rows F1 (P1 share), columns F2 (P1 + P2 share). Coarse 10% grid, then 5% around the best:

| F1 \ F2 | 20% | 30% | 40% | 50% | 55% | 60% | 65% | 70% | 80% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10% | +60.6% | +36.9% | +22.1% | +20.0% | | +22.2% | | +22.2% | +22.3% |
| 20% | | +33.0% | +15.0% | +7.7% | | +9.2% | | +9.8% | +9.5% |
| 30% | | | +12.6% | +0.1% | | −0.1% | | +0.8% | +0.4% |
| 35% | | | | | **−4.7%** | −3.7% | −3.0% | | |
| 40% | | | | −2.2% | −4.6% | −4.4% | −3.9% | −3.8% | −3.5% |
| 45% | | | | | **−4.7%** | −3.4% | −1.8% | | |
| 50% | | | | | | −3.3% | | −0.9% | −0.7% |

| Partition (P1 / P2 / P3) | Median / mean / p99 | P1 / P2 / P3 change | Active p1 / p12 / shared |
| --- | --- | --- | --- |
| 35 / 20 / 45 | 1.883 / 1.949 / 3.683 | −32.6% / −8.9% / +26.6% | 4.2 / 9.0 / 15.5 |
| 45 / 10 / 45 | 1.818 / 1.948 / 3.691 | −24.9% / −22.5% / +25.8% | 5.6 / 6.5 / 15.2 |
| 40 / 20 / 40 | 1.974 / 1.955 / 3.408 | −22.1% / −4.8% / +19.4% | 5.6 / 9.8 / 13.6 |
| 40 / 25 / 35 | 1.967 / 1.965 / 3.253 | −19.3% / +5.7% / +12.0% | 6.0 / 11.4 / 12.4 |

- **Optimum:** a flat ridge at F2 ≈ 55–60% with F1 = 35–45%, worth −4.4% to −4.7% on the mean.
  F2 = 50% falls off (−2.2% at F1 = 40%), so the ridge is bracketed.
- **Mean against tail:** F2 = 55% gives the best mean and median, but P3 is packed onto 4 servers
  (about 15 active requests each) and p99 stays at the JSQ level. F2 = 60–65% gives up about
  0.5 points of mean for a p99 8–12% below JSQ.
- **P1 must be large:** at F1 ≤ 20% the P1-only servers sit nearly idle and every partition is
  7–60% worse than JSQ.
- **Against two tiers** (seed 42 best: −3.5% with 2 reserved servers at 40% S, −3.2% with 3 at
  45%), the three-tier best is about 1 point better: the same size as single-seed noise.

**Five seeds** (42–46, pooled n = 765; JSQ pooled: median 2.069, mean 2.144, p99 4.494) for the
three ridge candidates, against the best two-tier policy:

| Policy | Median / mean / p99 | Median vs JSQ | Mean vs JSQ | p99 vs JSQ | Per-seed mean change (42–46) | Class changes |
| --- | --- | --- | --- | --- | --- | --- |
| **3-tier 40 / 20 / 40** | **1.834 / 1.960 / 3.608** | −11.4% | **−8.6%** | **−19.7%** | −4.4, −9.9, −11.1, −8.3, −9.0 | P1 −29.6%, P2 −7.3%, P3 +18.6% |
| 3-tier 35 / 20 / 45 | 1.839 / 1.993 / 3.958 | −11.1% | −7.1% | −11.9% | −4.7, −8.4, −9.2, −6.0, −6.8 | P1 −37.3%, P2 −9.5%, P3 +25.3% |
| 3-tier 45 / 10 / 45 | 1.837 / 1.990 / 3.833 | −11.2% | −7.2% | −14.7% | −4.7, −7.6, −10.5, −5.4, −7.5 | P1 −27.8%, P2 −23.3%, P3 +24.2% |
| 2-tier, 2 reserved, 40% S | 1.904 / 2.017 / 3.796 | −8.0% | −6.0% | −15.5% | −3.5, −8.8, −5.3, −5.2, −6.6 | S −23.2%, L +8.4% |

- **3-tier 40 / 20 / 40 is the best policy tested:** best pooled mean and p99, and better than
  the two-tier policy on every seed (paired by seed, by 0.9 to 5.8 points).
- Seed 42, which the single-seed sweep used, is the weakest seed for every policy, so the sweep
  understated the effect; the ranking of partitions near the ridge was within its noise (the
  55% cuts led on seed 42 and trail over five seeds).
- Giving P3 more room (F2 = 60% rather than 55%) costs nothing in the median and buys the tail:
  P3 is the class that pays, and its share of the 4 shared servers sets the p99.

### Preliminary 3: soft reservation

**Idea.** Preliminary 1 keeps L off `instance_0–1` however idle they are. Replace that hard rule
with one that depends on the current in-flight request counts n_i (the same counts JSQ uses), so L
may borrow reserved capacity while it is cheap for S. S routing is unchanged (JSQ over all 8).

| Variant | Rule for an L request | Knob | Endpoints |
| --- | --- | --- | --- |
| **gap** | may use reserved r iff n_r + Δ ≤ min over unreserved n_u | Δ ∈ {0, 2, 4, 6, 8} | Δ = 0 ≈ JSQ; Δ = ∞ = Preliminary 1 |
| **ratio** | may use reserved r iff n_r < ρ · mean over unreserved n_u | ρ ∈ {0.3, 0.5, 0.7, 0.9} | ρ = 0 = Preliminary 1; the 40% optimum ran at ρ ≈ 0.47 |
| **penalty** | no reserved servers; L takes argmin n_i + w · s_i, s_i = in-flight S requests on i | w ∈ {0.5, 1, 2, 4, 8} | w = 0 = JSQ |

**Implementation.** Two research plugins in the local fork copy
(`pkg/epp/framework/plugins/scheduling/research/softreserve`, Alpha, added to the fork's audited set
and BLIS's `supported` set): `research-soft-reserve-filter` (modes gap and ratio, reading the
`inflight-load-producer` counts) and `research-class-penalty-scorer` (counts S requests per endpoint
from PreRequest to end of stream, by the objective header). Unit tests cover both rules and the S
count lifecycle; each was mutation-checked. Configs are generated per knob value by
`research/outputs/routing-noprefix/soft.sh` into `research/outputs/routing-noprefix/configs/`.

**Sweep.** Seed 42 only, commit0 + Oolong at λ = 0.223837, S = shortest 25%, 40% and 60% of
families. gap and ratio keep `instance_0–1` labelled reserved; penalty labels none. Each run is
compared with JSQ and with Preliminary 1 (hard reserve 2) at the same seed and split. The question
is whether a soft rule beats the hard one at 40%, and whether it flattens the split curve (the hard
rule ranged from +2.8% at 25% to −6.0% at 40%).

**Reported per run.** Median / mean / p99 slowdown vs JSQ and vs hard reserve; S and L means vs
JSQ; mean active requests on reserved / unreserved servers; share of L requests that ran on
reserved servers.

**Results** (seed 42 only; mean slowdown change against JSQ at the same seed and split; JSQ mean
2.044). All 42 runs completed; outputs in `data-commit0-oolong-s42-f<frac>/runs/<method>-<value>-s<pct>-r0.223837/`,
one line per run in `results/{gap,ratio,penalty}.txt`.

| Variant | 25% S | 40% S | 60% S |
| --- | --- | --- | --- |
| hard reserve 2 (Preliminary 1) | +5.0% | −3.4% | 0.0% |
| gap Δ = 0 / 2 / 4 / 6 / 8 | +0.1 / −0.3 / −1.7 / −2.6 / −2.6 | −0.5 / −0.5 / −1.2 / −2.5 / −3.5 | −0.3 / +0.3 / 0.0 / 0.0 / 0.0 |
| ratio ρ = 0.9 / 0.7 / 0.5 / 0.3 | −0.2 / −2.2 / −3.9 / −4.6 | −0.2 / −1.0 / −2.9 / −4.8 | 0.0 / −0.3 / −0.2 / −0.5 |
| penalty w = 0.5 / 1 / 2 / 4 / 8 | −0.9 / −2.3 / −4.0 / −6.2 / −7.2 | −1.6 / −3.3 / −5.4 / −7.2 / −8.3 | −1.9 / −3.7 / −6.2 / −8.1 / −9.5 |

- penalty is best at every split and monotone in w up to 8 (not yet peaked). At w = 4–8: p99 −12%
  to −17%, S −21% to −34%, L +4% to +13% against JSQ.
- gap and ratio repair the hard rule at 25% (up to −9.1% against hard) but add ≤ 1.4 points at 40%
  and nothing at 60%, where S alone keeps `instance_0–1` near the unreserved count (L used them for
  0.2–6% of its requests). Tighter settings (small ρ, large Δ) are better.
- Controls: gap Δ = 0 is within 0.5% of JSQ at every split; ratio ρ = 0.9 converges to JSQ.
- Single seed: differences under ~1–2 points are within seed noise.
- Where penalty puts S (w = 8; overlap index Σ S_i·L_i / (ΣS·ΣL/8), 1 = S placed independently of
  L): 25% → 0.96 (≈ 4.6 S in flight cluster-wide; no S servers form, L just steers around the few
  servers holding S), 40% → 0.90 (one S-heavy server; 0.72 at w = 4), 60% → 0.68 (about three
  mostly-S servers, two mostly-L, three mixed). The reserve sizes itself to the S load, which a fixed
  2-server reservation cannot: idle at 25%, saturated by S at 60%.
- Hard-reserve baselines quoted here are seed 42 alone (+5.0 / −3.4 / 0.0%); the 5-seed pooled
  figures in Preliminary 1 differ (+2.8 / −6.0 / −0.2%).

### Preliminary 4: penalty follow-ups

Branch `research/soft-reservation` (worktree `.worktrees/soft-reservation`, which now holds the
research changes; run data in its own `research/outputs/routing-noprefix/`). Seed 42; mean slowdown
compared with JSQ, and with the hard reservation where one exists, at seed 42. Baselines are read from
the main checkout's run data.

New scorer `research-size-weight-scorer` (fork `.../scheduling/research/softreserve`): each request
carries a size weight q (larger for smaller families), from its objective header, either a class
weight or the family's optimal isolated latency T with q = (T_ref / T)^α (T_ref = 122.4 s, the median
optimum). For a new request x with weight q_x, endpoint i scores
- relative: v = n_i + w · Σ_j max(0, q_j − q_x), where x avoids co-residents smaller than itself. With
  classes {S: 2, L: 1} this is exactly the penalty scorer.
- marginal: v = q_x · n_i + w · Σ_j q_j, the myopic slowdown cost of placing x on i under PS: x is
  slowed by the n_i co-residents, and each co-resident j is slowed in proportion to 1/T_j.

Harness: `experiment.py run --tag-opt` sends each family's optimum as its objective. Driver:
`soft2.py`.

| Group | Runs |
| --- | --- |
| A. penalty weight | w ∈ {16, 32, 128 (≈ lexicographic)} × S ∈ {25, 40, 60}% |
| B. penalty split | w ∈ {8, 32} × S ∈ {50, 70, 80}% |
| C. soft three tiers | relative, q = {P1: 3, P2: 2, P3: 1}, partitions 40/20/40, 35/20/45, 45/10/45 × w ∈ {4, 16} |
| D. continuous size | relative α ∈ {0.5, 1} × w ∈ {1, 4, 16}; marginal α ∈ {0.5, 1} × w ∈ {1, 4} |
| Controls | JSQ in the worktree must reproduce the main checkout's JSQ exactly; size-weight relative {S: 2, L: 1}, w = 8, S = 40% must reproduce penalty w = 8 exactly |

**Results** (seed 42; all 33 runs completed; one line per run in `research/outputs/routing-noprefix/results/soft2.txt`,
run outputs in `data-commit0-oolong-s42-soft2/`). Both controls hold: JSQ in the worktree and
size-weight {S: 2, L: 1} w = 8 reproduce the main checkout's JSQ and penalty w = 8 runs exactly
(placement and latency of all 189 families). Mean slowdown change against JSQ (2.044); p99 in brackets.

Penalty, by S share and w (w = 8 at 25/40/60% from Preliminary 3):

| S share | w = 8 | 16 | 32 | 128 |
| --- | --- | --- | --- | --- |
| 25% | −7.2 | −7.6 | −7.5 | −7.5 |
| 40% | −8.3 | −8.5 | −8.6 | −8.4 |
| 50% | −8.7 | | −8.9 | |
| 60% | −9.5 | −10.7 | −11.5 | −11.4 |
| 70% | −9.5 | | −12.3 (p99 −5.9) | |
| 80% | −9.3 | | −12.5 (p99 −16.5) | |

Gains flatten past w ≈ 16–32. Large S shares gain more on the mean, but L pays +16% to +29% and S
and L segregate almost completely (overlap 0.14–0.36 at 60–80%, w = 32).

Soft three tiers (relative, q = {3, 2, 1}); the hard three-tier run at the same partition, for comparison:

| Partition | w = 4 | w = 16 | hard (vs JSQ) |
| --- | --- | --- | --- |
| 40/20/40 | −11.5 (p99 −13.7), P3 +12% | −13.2 (p99 −7.3), P3 +23% | −4.4 |
| 35/20/45 | −10.8 (p99 −12.2), P3 +13% | −11.4 (p99 −1.3), P3 +22% | −4.7 |
| 45/10/45 | −10.2 (p99 −7.9), P3 +15% | −10.5 (p99 +2.4), P3 +26% | −4.7 |

Continuous size weight q = (T_ref / T)^α (no split; S/L columns use a 40% reporting cut):

| Mode | α | w = 1 | w = 4 | w = 16 |
| --- | --- | --- | --- | --- |
| relative | 0.5 | −4.4 (p99 −10.6) | −8.7 (−18.0) | −8.6 (−11.7) |
| relative | 1 | −8.9 (−16.6) | −11.2 (−21.9) | −11.1 (−18.8) |
| marginal | 0.5 | −4.0 (−8.7) | −4.9 (−11.4) | |
| marginal | 1 | −11.4 (−23.0), L −0.5% | **−12.9 (−25.3)**, L +0.3% | |

- Best overall: marginal, α = 1, w = 4. Mean −12.9%, p99 −25.3%, S −28.6%, L +0.3%. w = 1, the
  unweighted myopic cost, gives −11.4% with every class faster than JSQ (L −0.5%).
- The size weights reach class-split-level mean gains without taxing long families (L −0.5% to
  +6%), and with the best tails of any router so far. S and L stay mixed (overlap 0.9–1.0): the gain
  comes from choosing each request's placement by its slowdown cost, not from segregating servers.
- α = 1 (q ∝ 1/T, the slowdown metric's own weighting) clearly beats α = 0.5.
- The class splits (penalty at large S shares, soft tiers at w = 16) match or slightly beat that
  mean, but only by charging L or P3 15–29% and giving back most of the tail gain.

**Five seeds** (42–46 pooled, n = 765; `soft2.py --seeds 43 44 45 46 best`, then `soft2.py pool` →
`results/soft2-pooled.txt`). JSQ pooled: median 2.069, mean 2.144, p99 4.494. "Hard" is the
matching hard reservation pooled over the same seeds: three tiers at the same partition, or
reserve-2 at 40% S for the size routers. Class changes are against JSQ for the same families (the
size routers use a 40% S/L reporting cut).

| Router | Median / mean / p99 | Mean vs JSQ | p99 vs JSQ | vs hard (hard vs JSQ) | Classes | Per-seed mean vs JSQ |
| --- | --- | --- | --- | --- | --- | --- |
| soft tiers 40/20/40, w = 16 | 1.643 / 1.830 / 3.883 | **−14.7%** | −13.6% | −6.6% (−8.6%) | P1 −40%, P2 −18%, P3 +22% | −13.2 −14.8 −14.1 −13.0 −17.6 |
| soft tiers 35/20/45, w = 16 | 1.673 / 1.848 / 3.755 | −13.8% | −16.4% | −7.3% (−7.1%) | P1 −42%, P2 −22%, P3 +20% | −11.4 −15.0 −13.3 −12.6 −16.2 |
| **size marginal α = 1, w = 4** | 1.816 / 1.858 / 3.138 | −13.4% | **−30.2%** | −7.9% (−6.0%) | S −29%, L −0.1% | −12.9 −13.0 −13.2 −12.4 −15.1 |
| soft tiers 45/10/45, w = 16 | 1.619 / 1.860 / 3.939 | −13.3% | −12.3% | −6.5% (−7.2%) | P1 −39%, P2 −22%, P3 +24% | −10.5 −15.2 −12.7 −11.0 −16.3 |
| soft tiers 40/20/40, w = 4 | 1.771 / 1.874 / 3.394 | −12.6% | −24.5% | −4.4% (−8.6%) | P1 −31%, P2 −13%, P3 +12% | −11.5 −13.3 −11.9 −12.3 −13.9 |
| penalty w = 32, 70% S | 1.751 / 1.877 / 3.560 | −12.5% | −20.8% | n/a | S −23%, L +21% | −12.3 −9.2 −14.5 −8.3 −17.5 |
| soft tiers 35/20/45, w = 4 | 1.767 / 1.882 / 3.423 | −12.2% | −23.8% | −5.6% (−7.1%) | P1 −32%, P2 −16%, P3 +11% | −10.8 −13.0 −11.6 −11.3 −14.2 |
| soft tiers 45/10/45, w = 4 | 1.745 / 1.885 / 3.516 | −12.1% | −21.8% | −5.2% (−7.2%) | P1 −30%, P2 −16%, P3 +13% | −10.2 −12.6 −11.6 −10.9 −14.6 |
| size relative α = 1, w = 4 | 1.840 / 1.897 / 3.344 | −11.5% | −25.6% | −5.9% (−6.0%) | S −29%, L +2.7% | −11.2 −11.9 −10.5 −11.2 −12.7 |
| size marginal α = 1, w = 1 | 1.869 / 1.901 / 3.214 | −11.4% | −28.5% | −5.8% (−6.0%) | S −24%, L −1.2% | −11.4 −11.3 −11.1 −10.9 −12.1 |

- Every router beats JSQ on every seed, and every soft router beats its hard counterpart on every
  seed (by 0.9 to 10.0 points of mean).
- Seed 42 stays the weakest seed for the tiered routers. The size routers are the most stable: size
  marginal w = 4 spans −12.4% to −15.1% across seeds.
- Two kinds of winner:
  - Soft tiers at w = 16: the best mean (−14.7% at 40/20/40) and median (−21%). P3 pays +20% to
    +24%, and the p99 gain is only −12% to −16%.
  - Size marginal α = 1, w = 4: a mean within 1.3 points of that, the best p99 of any router
    (−30%), and long families unchanged (L −0.1%). It needs no partition or reserved servers, only
    each family's size.

### Preliminary 5: weighting strategies

Seed 43 first; promising settings then go to all five seeds. Baselines at seed 43: size marginal
α = 1, w = 4 −13.0% (w = 1 −11.3%); soft tiers 40/20/40, w = 16 −14.8% (w = 4 −13.3%).

- Per-request objectives: a DAG call may carry its own `slo_class`, which overrides its family's
  (`sim/workload/semiclosed`, tested and mutation-checked).
- `isolated.py`: one JSQ run of the 189 families, each alone (12000 s apart), giving every
  request's isolated start and duration. Isolated root makespans match optrouting's recorded JSQ
  isolated latency (median deviation 0.00%, max 3.6%).
- `experiment.py run --tag-size MODE` sends per-request sizes. Isolated times are scaled by T / M
  (optimum / isolated makespan). The modes:
  - `remaining` (R): the family's time left when the request is issued.
  - `geo`: sqrt(T·R); with α = 2, q = 1 / (T·R), a WSPT-style index.
  - `req`: the request's own duration, with no family information.

| Strategy | Runs (group `W`, 19) |
| --- | --- |
| Steeper family-size weight | marginal α ∈ {1.5, 2} × w ∈ {1, 4}; α = 1 × w ∈ {8, 16} |
| Remaining time | marginal α = 1, w ∈ {1, 4}; relative α = 1, w = 4 |
| sqrt(T·R) | marginal α ∈ {1, 2} × w ∈ {1, 4} |
| Request size only | marginal α = 1, w ∈ {1, 4} |
| Tiers in the marginal cost | 40/20/40, q = {3, 2, 1} or {9, 3, 1}, w ∈ {1, 4} |

**Round 1** (seed 43, all marginal unless noted; JSQ mean 2.238). Mean / p99 change against JSQ; S/L
use a 40% reporting cut.

| Weight q | w = 1 | w = 4 | other |
| --- | --- | --- | --- |
| 1/T (family size; baseline) | −11.3 / −28.2 | −13.0 / −31.0 | w = 8: −12.2; w = 16: −10.4 |
| 1/T^1.5 | −15.1 / −34.9 | −15.5 / −37.1 | |
| 1/T^2 | −16.7 / −36.0 | −16.1 / −34.2 | |
| 1/R (remaining) | −14.0 / −31.9 | −15.4 / −37.0 | relative w = 4: −11.7 / −27.7 |
| 1/sqrt(T R) | −12.7 / −30.2 | −15.1 / −33.2 | |
| **1/(T R)** | **−18.5 / −39.7** (S −42%, L −2.9%) | −17.8 / −38.3 | |
| 1/d (request's own duration) | +1.9 / +2.5 | +4.2 / +15.4 | |
| tiers {3, 2, 1} | −4.2 / −11.3 | −6.1 / −16.9 | |
| tiers {9, 3, 1} | −10.8 / −29.2 | −12.2 / −30.8 | |

(Seed-43 soft tiers 40/20/40, relative, w = 16: −14.8 / −25.8.)

- 1/(T·R) is a WSPT-style index: family weight 1/T over remaining work R. It is best on mean and
  tail, and makes long families slightly faster too.
- Steeper weights help; once they are steep, w = 1 beats w = 4.
- The request's own duration is worse than JSQ: the gain needs family-level size.
- Tier weights do poorly in the marginal cost; coarse classes lose the size signal.

**Round 2** (seed 43, marginal, w = 1 unless noted). Mean / p99 change against JSQ.

| Weight q | Mean | p99 | S / L |
| --- | --- | --- | --- |
| 1/(T R)^1.25 | **−19.5** | −39.8 | −44% / −2.8% |
| 1/(T² R) | **−19.6** | −39.1 | −47% / −1.2% |
| 1/(T R)^1.5 | −19.1 | −39.8 | −46% / −1.0% |
| 1/(T R²) | −18.9 | −39.7 | −46% / −0.6% |
| 1/(T R)^2 | −18.6 | −36.5 | −49% / +1.7% |
| 1/(T R) (round 1) | −18.5 | −39.7 | −42% / −2.9% |
| 1/(T R), w = 0.5 / 0.25 | −16.5 / −13.9 | −36.1 / −31.8 | |
| 1/R^1.5, 1/R^2, 1/R^3 | −16.8, −18.2, −18.4 | −35.8, −37.1, −35.9 | |
| 1/T^3 | −18.0 | −38.0 | −45% / +0.2% |
| 1/T^2, w = 0.5 | −15.0 | −34.3 | |

On this seed, steep weights that combine size and remaining time sit at about −19% to −19.6% (p99 about −40%), within
noise of each other; w below 1 hurts. Next: all five seeds for 1/(T R), 1/(T R)^1.25, 1/(T² R),
1/T^3 and 1/T^2 (`soft2.py --seeds 42 44 45 46 best2`).

**Five seeds** for the weighting winners (42–46 pooled, n = 765; JSQ 2.069 / 2.144 / 4.494; hard =
reserve-2 at 40% S, pooled −6.0%). Full table, with the earlier routers, in `results/soft2-pooled.txt`.

| Router (marginal, w = 1) | Median / mean / p99 | Mean vs JSQ | p99 vs JSQ | S / L vs JSQ | Per-seed mean vs JSQ |
| --- | --- | --- | --- | --- | --- |
| q = 1/(T R)^1.25 | 1.628 / 1.717 / 2.964 | **−19.9%** | −34.0% | −44% / −0.2% | −18.8 −19.5 −19.9 −17.4 −23.3 |
| q = 1/(T² R) | 1.621 / 1.719 / 3.049 | −19.8% | −32.1% | −46% / +1.9% | −18.7 −19.6 −19.9 −17.7 −22.9 |
| **q = 1/(T R)** | 1.655 / 1.733 / 2.920 | −19.2% | **−35.0%** | −41% / −1.3% | −18.6 −18.5 −19.3 −17.2 −22.0 |
| q = 1/T³ | 1.629 / 1.746 / 3.084 | −18.6% | −31.4% | −45% / +3.5% | −17.4 −18.0 −18.4 −16.8 −21.8 |
| q = 1/T² | 1.704 / 1.766 / 3.016 | −17.6% | −32.9% | −40% / +0.6% | −17.0 −16.7 −17.6 −16.4 −20.1 |
| (Preliminary 4) q = 1/T, w = 4 | 1.816 / 1.858 / 3.138 | −13.4% | −30.2% | −29% / −0.1% | −12.9 −13.0 −13.2 −12.4 −15.1 |
| (Preliminary 4) soft tiers 40/20/40, w = 16 | 1.643 / 1.830 / 3.883 | −14.7% | −13.6% | P1 −40% / P3 +22% | −13.2 −14.8 −14.1 −13.0 −17.6 |

- Every weighting beats JSQ by at least 16% on every seed. Seed 42, the weakest seed for every
  earlier router, gives −17% to −19%.
- q = 1/(T·R), the WSPT-style index (weight 1/T over remaining work R), is the most balanced: the best tail
  (p99 −35%), long families slightly faster, mean within 0.7 points of the steeper variants.
- Family size alone (1/T², 1/T³) gets within 1–2 points of that. It needs no per-request timing,
  only each family's isolated optimum.

**Ablation: drop x's own term** (seed 43; scorer mode `others`, v = Σ_j q_j; group `X`).

| Weight q | Marginal, w = 1 (mean / p99) | Others only (mean / p99) | S / L, others only |
| --- | --- | --- | --- |
| 1/(T R) | −18.5 / −39.7 | −7.7 / −19.4 | −27% / +5.3% |
| 1/T² | −16.7 / −36.0 | −7.2 / −16.4 | −25% / +4.9% |

Without q_x · n_i the router loses more than half its gain. Every request, short or long, steers away from
heavy co-residents and ignores how crowded the server is. So short requests, whose own slowdown is
the costliest, land on crowded long-request servers. The own term keeps short requests near
JSQ while long ones avoid them.
