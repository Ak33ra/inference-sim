# Routing experiment under load, prefix caching on

The prefix-caching counterpart of `ROUTING_EXPERIMENT_NOPREFIX.md`: does size-weighted routing
(Preliminaries 4–5 there) still help when prefix affinity matters? Branch `research/family-priority`.
It builds on the checkpoint of `research/soft-reservation-prefix`, which merges
`research/optrouting-prefix-data`.

## Headline

Family slowdown under load (λ = 0.21797 families/s), seeds 42–46 pooled (n = 750), against the
prefix-aware baseline `pc-prefix1-active1` (mean 1.996, p99 4.051):

| Router | Mean | p99 | Short (40%) | Long (60%) | Section |
| --- | --- | --- | --- | --- | --- |
| 1/T² size weights, pw 2 | −8.4% | −20.6% | −27.4% | +5.7% | [Five-seed confirmation](#round-3-seed-43-and-five-seed-confirmation) |
| + critical-path weights (crit-2-3) | −13.0% | −25.6% | −30.1% | −0.2% | [Critical-path weights](#beyond-8-kv-aware-load-and-critical-path-weights) |
| **+ least laxity to slowdown 3** | **−14.0%** | **−29.1%** | −30.5% | −1.7% | [Family age](#family-prioritization-by-age) |

The best router is `research/outputs/routing-prefix-fam/configs/crit23-lax3-mar-a2-w1-pw2.yaml`.
To reproduce the table, see [Reproducing the headline](#reproducing-the-headline):
`research/outputs/routing-noprefix/reproduce_family.sh`, about 50 minutes, or `--check` in about 25.
T, the remaining time and the slack are clairvoyant: they come from each family's isolated run.

The [size and critical-path ablation](#size-and-critical-path-ablation) measures each signal
independently at the same router settings.

## Setup

| | |
| --- | --- |
| Cluster | As in the no-prefix experiment: 8 × B200, GPT-OSS-120B mxfp4, TP1, the commit0 serving template, with `enable_prefix_caching: true`. |
| Workload | The lengthened traces `research/outputs/optrouting/data-prefix/traces/{commit0,oolong}.jsonl.zst`: 164 commit0 + 22 Oolong families, each once, shuffled per seed (`random.Random(seed)`). Each family has its own 16k-token system prompt, and its children inherit the root's context. |
| Metric | Family slowdown = loaded root latency ÷ the family's isolated root latency with prefix caching on (`root_median_s` in `data-prefix/root_e2e.csv` and `data-prefix/oolong/root_e2e.csv`; each family alone under `pc-prefix1-active1`, median over seeds 42–46). Trim the first and last 10% of arrivals. |
| Baseline router | `research/configs/routers/pc-prefix1-active1.yaml`: prefix-cache scorer 1 + active-request scorer 1, max-score picker (see `research/outputs/optrouting/README.md`, Router). |
| Load | Poisson root arrivals at the rate where the baseline's mean slowdown, pooled over seeds 42–46, is 2.0. |
| Harness | `research/outputs/routing-noprefix/experiment.py --prefix`, driven by `psweep.py`, `reproduce_prefix.sh` and `reproduce_family.sh`. Run data stays in `research/outputs/routing-prefix*/` (gitignored). Each round's result lines and router configs are committed under `results/` and `configs/` there: `routing-prefix/` for the size weights, `routing-prefix-kv/` for KV-aware load and the critical-path weights, `routing-prefix-fam/` for family age. |

## Size-weighted router

`research-size-weight-scorer` (marginal mode) takes the active-request scorer's place, beside the
prefix-cache scorer, both at weight 1. A request x scores server i by
v_i = q_x · n_i + w · Σ_{j on i} q_j, normalised to [0, 1] like the active-request scorer. With equal
weights on every request this is exactly the active-request score, so the router is
`pc-prefix1-active1`; a control run must reproduce the baseline exactly.

Request weights q, as in the no-prefix Preliminary 5. T is the family's isolated latency (the
slowdown denominator). R is the family's isolated time left when the request is issued.
`isolated.py --prefix` derives R from one run of every family alone (12000 s apart) under the
baseline, scaled by T over that run's makespan.

## Calibration and isolated timing

`pc-prefix1-active1`, seeds 42–46 pooled (n = 750 kept families), trimmed mean slowdown:

| Rate (families/s) | 0.14 | 0.177285 | 0.1995 | 0.211631 | 0.21797 | 0.22121 | 0.224499 | 0.284288 | 0.36 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Mean slowdown | 1.485 | 1.717 | 1.875 | 1.953 | **1.996** | 2.023 | 2.022 | 2.366 | 2.768 |

**λ = 0.21797 families/s** (median 1.920, p99 4.051, max 5.417). The no-prefix JSQ rate was
0.223837 on the recorded traces: the lengthened prompts cost about as much as caching saves.

`isolated.py --prefix`: 186 families, 56,521 requests. Each family's makespan matches its
`data-prefix` latency to a median |deviation| of 0.00% (max 4.46%), and no request starts after
its family's root finishes.

## Plan

1. Calibrate the rate (baseline, seeds 42–46). In parallel, run `isolated.py --prefix`.
2. One seed (43): the baseline, the control, and q ∈ {1/T, 1/T², 1/T³, 1/R, 1/(T R), 1/(T R)^1.25,
   1/(T² R)} at w = 1, plus w = 4 for 1/T and 1/(T R).
3. Explore around the winners on seed 43, then confirm the best on seeds 42–46.

## Round 1 (seed 43, λ = 0.21797)

Baseline `pc-prefix1-active1` on seed 43: mean 2.283, median 2.141, p99 4.997, hit rate 0.968.
The control (equal weights) is identical to it on all 186 families. S = the 40% of families with
the smallest T. Overlap = the S/L co-location index (1 = independent placement).

| q | w | Mean | p99 | S | L | Overlap | Hit rate |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1/T | 1 | −2.3% | −3.4% | −5.8% | +0.2% | 0.90 | 0.968 |
| 1/T | 4 | −2.9% | −6.1% | −9.3% | +1.7% | 0.94 | 0.967 |
| 1/T² | 1 | −6.2% | −20.4% | −19.9% | +3.6% | 0.80 | 0.965 |
| 1/T³ | 1 | −4.7% | −21.3% | −25.8% | +10.2% | 0.70 | 0.955 |
| 1/R | 1 | −6.0% | −10.8% | −13.3% | −0.9% | 0.85 | 0.966 |
| 1/(T R) | 1 | −5.6% | −22.4% | −22.6% | +6.4% | 0.77 | 0.961 |
| 1/(T R) | 4 | −6.7% | −23.8% | −25.6% | +6.7% | 0.87 | 0.946 |
| 1/(T R)^1.25 | 1 | −6.7% | −11.0% | −26.9% | +7.7% | 0.79 | 0.938 |
| 1/(T² R) | 1 | −6.7% | −19.9% | −29.0% | +9.1% | 0.57 | 0.936 |

The no-prefix gains were −16.7% to −18.5% in mean on the same seed. Here they are −6% to −7%.
The p99 gains (−20% to −24%) and the S gains carry over, but L pays more, and the steeper
weights lower the cache hit rate: size weighting pulls requests off the replicas that hold their
prefix. The size scorer and the prefix-cache scorer each score in [0, 1] at weight 1, so for a child
whose parent's prefix sits on one replica, prefix affinity usually decides and size weighting
only breaks near-ties.

Round 2 therefore varies the size scorer's weight in the profile (2, 4) against prefix-cache 1. It
includes the equal-weight controls at those weights (= `pc-prefix1-active2`, `-active4`), which
separate "more weight on load" from "size weighting".

## Round 2 (seed 43): the size scorer's profile weight

pw = the size scorer's weight in the profile (prefix-cache scorer 1). Against `pc-prefix1-active1`:

| q | w | pw | Mean | p99 | S | L | Overlap | Hit rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| equal (control) | – | 2 | +6.4% | +8.4% | +9.8% | +4.0% | 0.98 | 0.950 |
| equal (control) | – | 4 | +12.9% | +10.4% | +16.7% | +10.3% | 0.99 | 0.925 |
| 1/T² | 1 | 2 | **−10.3%** | **−32.5%** | −31.7% | +4.9% | 0.59 | 0.943 |
| 1/(T R) | 1 | 2 | −9.8% | −26.4% | −33.4% | +6.9% | 0.59 | 0.937 |
| 1/(T R) | 1 | 4 | −9.4% | −30.0% | −34.7% | +8.5% | 0.70 | 0.920 |
| 1/(T R) | 4 | 2 | −1.6% | −10.0% | −37.0% | +23.5% | 0.71 | 0.906 |
| 1/R | 1 | 2 | −5.6% | −30.4% | −18.8% | +3.7% | 0.74 | 0.943 |
| 1/R | 1 | 4 | −1.2% | −14.0% | −15.7% | +9.0% | 0.79 | 0.920 |
| 1/R | 4 | 1 | −4.7% | −9.1% | −12.0% | +0.4% | 0.90 | 0.966 |
| 1/R² | 1 | 1 | −2.4% | −1.7% | −22.0% | +11.5% | 0.80 | 0.948 |

- **Load weight alone hurts.** Raising the plain active-request scorer to 2 or 4 is worse than the
  baseline (+6.4%, +12.9%): it spreads families and lowers the hit rate.
- **Size weighting needs the extra weight.** The same change with size weights gains about 4
  points over pw = 1: −10.3% for 1/T² (−6.2% at pw = 1) and −9.8% for 1/(T R) (−5.6%). Against
  the equal-weight control at the same pw, the gain is about 16%, comparable to the no-prefix gain.
- **Too much hurts.** Raising w (to 4) together with pw = 2 sends L to +23.5%, and pw = 4 gains no
  more than pw = 2.
- **1/R, the only weight with no L cost at pw = 1, gains less at higher pw.**

## Round 3 (seed 43) and five-seed confirmation

Round 3 tries pw = 3, and the steeper 1/T³ and 1/(T² R) at pw = 2. The confirmation runs the
baseline, the pw = 2 control, 1/T² pw 2, 1/(T R) pw 2 and pw 4, and two pw = 1 settings, 1/(T R)
w 4 and 1/R w 1, on seeds 42 and 44–46.

### Round 3 (seed 43)

| q | w | pw | Mean | p99 | S | L | Overlap | Hit rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1/T² | 1 | 3 | −9.0% | −32.1% | −33.8% | +8.5% | 0.63 | 0.929 |
| 1/(T R) | 1 | 3 | −9.2% | −33.6% | −32.7% | +7.5% | 0.53 | 0.930 |
| 1/T³ | 1 | 2 | −10.4% | −24.7% | −38.7% | +9.7% | 0.48 | 0.936 |
| 1/(T² R) | 1 | 2 | −8.9% | −24.7% | −40.6% | +13.6% | 0.37 | 0.928 |

None beats 1/T² at pw = 2 (−10.3%, p99 −32.5%). Steeper weights take more from L than they give
S, and pw = 3 sits between 2 and 4.

### Five seeds pooled (42–46, n = 750, λ = 0.21797)

`pc-prefix1-active1`: median / mean / p99 1.920 / 1.996 / 4.051.

| Router | Med / mean / p99 | Mean | p99 | S | L | Per-seed mean (42, 43, 44, 45, 46) |
| --- | --- | --- | --- | --- | --- | --- |
| equal weights, pw 2 (control) | 1.996 / 2.078 / 4.689 | +4.1% | +15.7% | +6.9% | +2.0% | +3.9 +6.4 +3.0 +2.8 +3.9 |
| **1/T², w 1, pw 2** | 1.768 / **1.827** / 3.219 | **−8.4%** | −20.6% | −27.4% | +5.7% | −8.9 −10.3 −7.1 −8.3 −7.3 |
| 1/(T R), w 1, pw 2 | 1.761 / 1.837 / 3.350 | −8.0% | −17.3% | −29.1% | +7.7% | −6.1 −9.8 −8.1 −7.6 −7.8 |
| **1/(T R), w 1, pw 4** | 1.766 / 1.835 / **3.062** | −8.1% | **−24.4%** | −30.6% | +8.7% | −7.8 −9.4 −8.6 −7.4 −6.7 |
| 1/(T R), w 4, pw 1 | 1.792 / 1.892 / 3.907 | −5.2% | −3.6% | −23.6% | +8.4% | −5.1 −6.7 −3.8 −6.9 −3.5 |
| 1/R, w 1, pw 1 | 1.865 / 1.919 / 3.697 | −3.8% | −8.7% | −9.1% | +0.1% | −4.3 −6.0 −2.5 −2.8 −3.2 |

- **Every size-weighted router beats the baseline on every seed.** The best, 1/T² at pw = 2, gains
  7.1–10.3% per seed.
- **The gain is about half the no-prefix one** (−8.4% against −19.9% in mean, −24% against −35%
  in p99). Against the equal-weight control at the same pw, it is −12%.
- **The trade-off is sharper.** L pays +6% to +9%, against about +1% without caching, because a
  long family pushed off a replica also loses its cached prefix.
- **1/R costs L nothing** (+0.1%) but gains only 3.8%.

## Reproducing the size-weight checkpoint

Everything above comes from one script, run from the root of this branch:

```bash
source .inference-sim-env/activate      # Go 1.27.2 on PATH; or any go >= 1.27.2
research/outputs/routing-noprefix/reproduce_prefix.sh --root research/outputs/routing-prefix-repro
```

- **Setup.** The script clones blis-catalog 0.3.0 and blis-registry v0.2.0 into
  `research/outputs/deps/`, unless `BLIS_CATALOG` and `BLIS_REGISTRY` are set. If the patched
  router fork that go.mod's `replace` points at is missing, it creates it with
  `setup_router_fork.sh`: the `inference-sim/llm-d-router` v1.0.0-blis.1 module plus
  `llm-d-router-research.patch` (the `softreserve` plugins and their registration). It then builds
  BLIS.
- **Steps.** Family files; then calibration and `isolated.py --prefix` in parallel; then the
  per-request size files; then rounds 1–3 on seed 43 (`psweep.py` groups P1, P2, P3), the five-seed
  confirmation (C) and the pooled table.
- **Cost.** About 2 hours on a 224-core machine, with at most 28 runs at once. The calibration
  takes about an hour of that, and `--rate 0.21797` skips it. Runs keep about 30 GB.
- **Outputs.** In the `--root` directory: `results.txt` (one line per run, as in the tables),
  `pooled.txt`, `data/calibration.json` and `reproduce.log`. Compare them with the committed
  `research/outputs/routing-prefix/results/`: `results.txt`, `pooled.txt`, `calibration.json`,
  `calibrate.txt` and `isolated.out`. BLIS is deterministic, so every line should match exactly.
  The lines of one round can come in a different order.
- **Resuming.** Rerunning with the same `--root` resumes: finished runs are kept and reused.
  `results.txt` is appended to, so start from a fresh root for a clean table.
- **Quick check** (about 15 minutes):
  `reproduce_prefix.sh --check --root research/outputs/routing-prefix-check`. It reruns the
  baseline and 1/T² at pw = 2 on seed 43 at 0.21797, and passes only if both result lines match the
  committed ones exactly.

The generated router configs are committed in `research/outputs/routing-prefix/configs/`.
Each is `pc-prefix1-active1.yaml` with the active-request scorer replaced by
`research-size-weight-scorer`. `psweep.py` regenerates them, with the same content.

## Beyond 8%: KV-aware load and critical-path weights

Everything here is under load: λ = 0.21797, all families sharing one 8-replica cluster. The runs used
`ROUTING_PREFIX_ROOT=research/outputs/routing-prefix-kv`, with the KV report on in every run. Their
result lines and configs are committed in `research/outputs/routing-prefix-kv/{results,configs}/`.

**Why.** The best router, 1/T² at pw = 2, has two costs under load on seed 43. Both were measured with
`BLIS_RESEARCH_KV_REPORT`, which leaves results unchanged.
- **KV.** The baseline's running requests already fill 93–99.7% of every replica's KV at peak
  (5.3 M cached blocks evicted, no preemptions). The size router balances weighted request
  counts, not KV. One replica reaches 100% and preempts 5 requests, and evictions rise to 9.5 M.
- **Critical path.** Long families' root requests, which lie on the family's critical path, slow by
  34% (1.56 → 2.09 s). Their children slow by 5%. Every request of a family carries the same weight.

**Round K (seed 43).** Every router keeps q = 1/T², w = 1 unless stated:

| Name | Change |
| --- | --- |
| `pc11-kvu1` | control: the baseline + `kv-cache-utilization-scorer` 1 |
| `size-mar-a2-w1-pw2-kvu{1,2}` | the best router + `kv-cache-utilization-scorer` 1 or 2 |
| `tok-mar-a2-w1-pw{1,2,4}` | `load: tokens`: in-flight requests counted by their prompt tokens, v = q_x·K + w·k_x·Σq_j |
| `miss{1e-05,4e-05,0.00016}-mar-a2-w1` | `missCost` c in place of the prefix-cache scorer, which is dropped: v += c·u·(q_x + w·Σq_j), with u = x's uncached prompt tokens on the replica |
| `tokmiss{1,4,16}-mar-a2-w1` | the same with `load: tokens` |
| `crit-mar-a2-w1-pw2` | critical-path weights: q quartered (size 2T) for requests with slack > 2% of the family's isolated makespan |
| `slack-mar-a2-w1-pw2` | size T + slack, so q = 1/(T + slack)² |

Slack is the critical-path float on the `parent_ids` DAG with the isolated durations. 45% of
requests have slack ≤ 2%, and every family's first request has none. Result lines now end with
peak KV in use, cached blocks evicted and preemptions. The new scorer options (`load`,
`missCost`) have mutation-checked tests in `softreserve_test.go`.

### Round K results (seed 43)

Against `pc-prefix1-active1` on seed 43 (mean 2.283, p99 4.997; peak KV in use 0.93–0.997,
5.31 M cached blocks evicted, no preemptions). The best router so far, 1/T² at pw = 2, gives
−10.3%, p99 −32.5%, S −31.7%, L +4.9%, hit rate 0.943, 9.48 M evicted and 5 preempted.

| Router | Mean | p99 | S | L | Hit rate | Peak KV max / min | Evicted | Preempted |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `pc11-kvu1` (control) | +0.3% | −9.0% | −0.1% | +0.6% | 0.966 | 0.991 / 0.678 | 5.66 M | 0 |
| best + KV utilization 1 | −6.9% | −26.0% | −23.3% | +4.8% | 0.950 | 1.000 / 0.679 | 8.25 M | 0 |
| best + KV utilization 2 | −4.8% | −22.1% | −18.7% | +5.1% | 0.947 | 0.998 / 0.668 | 8.73 M | 0 |
| tokens, pw 1 | −4.1% | −20.2% | −15.4% | +4.0% | 0.959 | 1.000 / 0.620 | 6.83 M | 8 |
| tokens, pw 2 | −8.3% | −31.9% | −29.9% | +7.1% | 0.938 | 1.000 / 0.683 | 10.21 M | 8 |
| tokens, pw 4 | −6.5% | −23.7% | −31.5% | +11.3% | 0.920 | 1.000 / 0.527 | 13.24 M | 4 |
| missCost 1e-5 (no prefix scorer) | −3.2% | −27.9% | −32.7% | +17.8% | 0.889 | 1.000 / 0.535 | 18.39 M | 8 |
| missCost 4e-5 | −9.4% | −32.8% | −36.4% | +9.7% | 0.923 | 1.000 / 0.561 | 12.71 M | 7 |
| missCost 1.6e-4 | −3.7% | −16.0% | −32.3% | +16.7% | 0.930 | 1.000 / 0.558 | 11.66 M | 16 |
| tokens + missCost 1 | −4.6% | −23.5% | −32.8% | +15.4% | 0.906 | 1.000 / 0.535 | 15.58 M | 5 |
| tokens + missCost 4 | −7.8% | −27.0% | −34.7% | +11.3% | 0.930 | 1.000 / 0.474 | 11.67 M | 8 |
| tokens + missCost 16 | −3.8% | −2.1% | −23.6% | +10.3% | 0.945 | 1.000 / 0.559 | 9.16 M | 8 |
| **crit, pw 2** | **−14.1%** | **−33.9%** | −34.5% | **+0.4%** | 0.948 | 1.000 / 0.757 | 8.67 M | 5 |
| slack, pw 2 | −10.2% | −32.7% | −30.1% | +4.0% | 0.940 | 1.000 / 0.687 | 9.96 M | 4 |

- **Critical-path weights are the gain.** Quartering q for requests with slack, keeping it for
  requests on the critical path, takes the mean from −10.3% to −14.1%. Long families no longer pay:
  +0.4% against +4.9%. S gains more too (−34.5%), since slack-carrying children of long families
  stop competing at full weight. The continuous form, q = 1/(T + slack)², gains almost nothing
  (−10.2%). The step at 2% of the makespan separates critical from non-critical requests far more
  sharply.
- **KV-aware load does not help.** Every KV variant is at or below the request-count router:
  - Adding the KV-utilization scorer costs 3–5 points. On the baseline it changes nothing but
    p99 (−9.0%).
  - Counting load in tokens gives −8.3% at best.
  - Pricing the miss in the cost (no prefix scorer) gives −9.4% at best. It has the most evictions
    and pushes L to +10–18%.
  Preemptions stay rare (4–16 requests of 45k) in every variant, so the KV pressure on
  one replica is real but not where the time goes.

Round K2 (seed 43) explores `crit`:
- **Threshold:** 0.5, 5 and 10% of the makespan.
- **Demotion factor** (the non-critical size as a multiple of T): 1.5, 3, 4 and 8.
- **pw:** 1 and 3.
- **α:** 1 and 3.

### Round K2 results (seed 43): around `crit`

`crit` = `crit-2-2` (slack cutoff 2% of the makespan, non-critical size 2T). All rows are 1/T², w = 1,
pw = 2 unless stated.

| Variant | Mean | p99 | S | L | Hit rate | Evicted | Preempted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **crit (round K)** | **−14.1%** | **−33.9%** | −34.5% | +0.4% | 0.948 | 8.67 M | 5 |
| cutoff 0.5% | −12.9% | −28.2% | −33.5% | +1.8% | 0.945 | 9.11 M | 5 |
| cutoff 5% | −13.0% | −33.9% | −32.4% | +0.7% | 0.952 | 7.97 M | 3 |
| cutoff 10% | −11.6% | −34.6% | −30.7% | +2.0% | 0.951 | 8.12 M | 6 |
| demotion 1.5× | −11.9% | −31.5% | −33.0% | +3.0% | 0.945 | 9.12 M | 11 |
| demotion 3× | −14.4% | −28.3% | −35.2% | +0.4% | 0.954 | 7.58 M | 3 |
| demotion 4× | −14.8% | −18.5% | −35.0% | −0.4% | 0.945 | 9.02 M | 5 |
| demotion 8× | −9.4% | −8.0% | −29.1% | +4.6% | 0.935 | 10.74 M | 14 |
| pw 1 | −9.9% | −25.6% | −24.9% | +0.7% | 0.966 | 5.63 M | 3 |
| pw 3 | −13.3% | −36.5% | −35.6% | +2.6% | 0.933 | 11.06 M | 10 |
| 1/T (α 1) | −5.7% | −24.7% | −16.2% | +1.7% | 0.950 | 8.20 M | 2 |
| 1/T³ (α 3) | −14.9% | −31.6% | −42.6% | +4.8% | 0.942 | 9.58 M | 10 |

The defaults (2%, 2×) are at or near the best of every axis. Stronger demotion (3×, 4×) or 1/T³
gains under a point of mean and gives up p99 or L. Confirmation on seeds 42–46: the baseline, the
pw = 2 router, crit, crit-2-3 and crit at α 3 (group C2). On seed 43, round K3 tries crit on
1/(T R) and w = 0.5, 2.

### Round K3 (seed 43)

| Variant | Mean | p99 | S | L | Hit rate | Evicted | Preempted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| crit on 1/(T R) (`critgeo`) | −12.7% | −23.6% | −36.9% | +4.5% | 0.941 | 9.78 M | 9 |
| crit, w = 0.5 | −10.9% | −27.3% | −27.9% | +1.2% | 0.950 | 8.18 M | 3 |
| crit, w = 2 | −10.2% | −19.0% | −37.1% | +8.9% | 0.930 | 11.56 M | 19 |

None beats crit at w = 1 on 1/T² (−14.1%).

### Five seeds pooled (42–46, n = 750, λ = 0.21797): critical-path weights

| Router | Med / mean / p99 | Mean | p99 | S | L | Per-seed mean (42, 43, 44, 45, 46) | Hit rate | Evicted / seed | Preempted |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `pc-prefix1-active1` | 1.920 / 1.996 / 4.051 | | | | | | 0.970 | 4.96 M | 0 |
| 1/T², pw 2 (previous best) | 1.768 / 1.827 / 3.219 | −8.4% | −20.6% | −27.4% | +5.7% | −8.9 −10.3 −7.1 −8.3 −7.3 | 0.949 | 8.48 M | 8 |
| crit (2%, 2×), pw 2 | 1.691 / 1.761 / 3.084 | −11.7% | −23.9% | −29.8% | +1.7% | −11.9 −14.1 −11.3 −11.1 −10.0 | 0.957 | 7.16 M | 6 |
| **crit-2-3 (2%, 3×), pw 2** | 1.662 / **1.737** / **3.012** | **−13.0%** | **−25.6%** | −30.1% | **−0.2%** | −13.7 −14.4 −11.5 −12.2 −12.7 | 0.958 | 7.03 M | 10 |
| crit, 1/T³, pw 2 | 1.665 / 1.756 / 3.273 | −12.0% | −19.2% | −35.3% | +5.3% | −11.5 −14.9 −11.3 −11.2 −10.6 | 0.950 | 8.25 M | 21 |

Hit rates, evictions and preemptions are over seeds 42 and 44–46, with KV reports. Seed 43 is in the
round tables. The baseline and the previous best reproduce the committed checkpoint exactly.

- **Critical-path weights take the gain from 8.4% to 13.0%** (crit-2-3), on every seed: 11.5–14.4%
  against 7.1–10.3%. p99 improves too, from −20.6% to −25.6%.
- **Long families no longer pay** (−0.2% against +5.7%). Short families gain a little more (−30.1%).
  A long family's children with slack yield to critical requests, and its root requests,
  which are critical, keep their weight.
- **The cache suffers less as well:** a hit rate of 0.958 against 0.949, and 7.0 M evictions per seed
  against 8.5 M. Fewer long requests are pushed off their replicas.
- **Caveat: slack is clairvoyant.** It comes from each family's isolated run, just as T does. A
  deployable version needs an online estimate of criticality, for example "root session or last
  open child of a fork".

## Family prioritization by age

Runs in `research/outputs/routing-prefix-fam/` (result lines and configs committed in its
`results/` and `configs/`).

The literature on prioritizing agent programs suggests that the slowdown-correct form of "earliest
family first" is age relative to size:
- **Continuum** (arXiv:2511.02230) orders by program arrival.
- **HexAGenT** (arXiv:2605.16637) and **Duru** (arXiv:2611.23558) order by projected or live slowdown.
- Slowdown-targeted EDF, and promotion in Tiresias and Autellix, do the same.

Two options in `research-size-weight-scorer` apply this on top of the best router, crit-2-3 at pw = 2.
Both multiply q_x.

- **Projected-slowdown boost** (`ageRho0` ρ₀, `ageExp` k): × max(1, ρ̂/ρ₀)^k, where
  ρ̂ = (now − a + r) / T. a is the family's arrival, which the scorer records on first sight; r is
  the family's remaining isolated time when x is issued.
- **Least laxity** (`laxityTarget` S*): × T / max(0.1 T, a + S*·T − now − r).

The clock is `hosting.Now`, which is simulated time under BLIS. The scorer refuses a real clock.
Objectives carry the family fields as `size;f=<family>;r=<s>;t=<s>` (tag mode `crit-2-3+fam`). A
control with the fields but no option must reproduce crit-2-3 exactly. Tests are in
`softreserve_test.go` (TestSizeWeightFamilyAge, mutation-checked).

Round A1 (seed 43, λ = 0.21797): the baseline, crit-2-3, the control, ρ₀ ∈ {1.5, 2.5} × k ∈ {1, 2},
and S* ∈ {2, 3, 4}.

### Round A1 results (seed 43)

The baseline reproduces the old worktree exactly (mean 2.283), and so does crit-2-3. The control
(family fields, no option) is identical to crit-2-3 on all 186 families.

| Router (all crit-2-3, pw 2) | Mean | p99 | S | L | Hit rate | Evicted | Preempted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| crit-2-3 | −14.4% | −28.3% | −35.2% | +0.4% | 0.954 | 7.58 M | 3 |
| boost ρ₀ 1.5, k 1 | −14.8% | −30.2% | −35.9% | +0.2% | 0.953 | 7.83 M | 6 |
| boost ρ₀ 1.5, k 2 | −12.9% | −26.6% | −34.3% | +2.3% | 0.945 | 9.02 M | 5 |
| boost ρ₀ 2.5, k 1 | −14.9% | −32.2% | −35.5% | −0.3% | 0.955 | 7.41 M | 2 |
| boost ρ₀ 2.5, k 2 | −15.2% | −32.5% | −35.7% | −0.6% | 0.954 | 7.56 M | 7 |
| least laxity S* 2 | −15.3% | −32.6% | −36.5% | −0.2% | 0.943 | 9.37 M | 16 |
| **least laxity S* 3** | **−15.9%** | **−33.4%** | −36.6% | **−1.3%** | 0.950 | 8.31 M | 6 |
| least laxity S* 4 | −13.5% | −33.0% | −33.5% | +0.7% | 0.947 | 8.69 M | 11 |

- **Family age helps on top of critical-path weights:** about 1.5 points of mean and 5 of p99.
- **Least laxity to S* = 3 does best.** S* = 3 is near the p99 slowdown that crit-2-3 reaches
  (3.58), as slowdown-targeted EDF suggests.
- **A boost that starts early (ρ₀ 1.5) and steeply (k = 2) hurts.**

Next: the five-seed confirmation (C3) of crit-2-3, laxity 3, laxity 2 and boost 2.5×2, on seeds 42
and 44–46. On seed 43, A2 tries S* 2.5 and 3.5, floors 0.05 T and 0.2 T, and laxity 3 combined
with boost 2.5×1.

### Round A2 (seed 43)

| Router (crit-2-3, pw 2) | Mean | p99 | S | L | Hit rate | Evicted | Preempted |
| --- | --- | --- | --- | --- | --- | --- | --- |
| least laxity S* 2.5 | −14.9% | −31.8% | −36.1% | +0.2% | 0.951 | 8.02 M | 9 |
| least laxity S* 3 (A1) | −15.9% | −33.4% | −36.6% | −1.3% | 0.950 | 8.31 M | 6 |
| least laxity S* 3.5 | −14.6% | −33.2% | −33.7% | −0.9% | 0.951 | 8.11 M | 6 |
| S* 3, floor 0.05 T | −15.9% | **−36.6%** | −36.5% | −1.2% | 0.950 | 8.35 M | 10 |
| S* 3, floor 0.2 T | −15.9% | −31.2% | −36.3% | −1.4% | 0.950 | 8.27 M | 5 |
| S* 3 + boost 2.5×1 | −15.5% | −34.5% | −35.9% | −0.8% | 0.949 | 8.42 M | 3 |

S* = 3 is the peak. The floor changes only the tail: families past their deadline get up to
1/floor. Adding the boost to laxity does not help.

### Five seeds pooled (42–46, n = 750, λ = 0.21797): family age

| Router | Med / mean / p99 | Mean | p99 | S | L | Per-seed mean (42, 43, 44, 45, 46) | Hit rate | Evicted / seed | Preempted |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `pc-prefix1-active1` | 1.920 / 1.996 / 4.051 | | | | | | 0.970 | 5.03 M | 0 |
| crit-2-3, pw 2 | 1.662 / 1.737 / 3.012 | −13.0% | −25.6% | −30.1% | −0.2% | −13.7 −14.4 −11.5 −12.2 −12.7 | 0.957 | 7.14 M | 13 |
| + boost ρ₀ 2.5, k 2 | 1.670 / 1.735 / 3.010 | −13.1% | −25.7% | −30.3% | −0.2% | −13.6 −15.2 −11.5 −12.3 −12.4 | 0.956 | 7.29 M | 22 |
| + least laxity S* 2 | 1.674 / 1.717 / 2.993 | −14.0% | −26.1% | −30.5% | −1.7% | −13.7 −15.3 −13.1 −14.3 −13.3 | 0.955 | 7.36 M | 20 |
| **+ least laxity S* 3** | 1.643 / **1.717** / **2.871** | **−14.0%** | **−29.1%** | −30.5% | **−1.7%** | −14.5 −15.9 −13.0 −13.0 −13.1 | 0.957 | 7.08 M | 16 |

crit-2-3 reproduces the old worktree's pooled numbers exactly (1.737 / 3.012).

- **Least laxity to S* = 3 beats crit-2-3 on every seed**: −13.0% to −15.9%, against −11.5% to
  −14.4%. It improves the pooled mean by a point (−14.0% against −13.0%) and p99 by 3.5 points
  (−29.1% against −25.6%). Long families gain too (−1.7%), and the cache is unchanged.
- **The projected-slowdown boost does not survive five seeds** (−13.1%, the same as crit-2-3).
- **S* = 2 matches the mean** but gains less in p99.
| + least laxity S* 3, floor 0.05 T | 1.645 / 1.717 / 2.881 | −13.9% | −28.9% | −30.5% | −1.7% | −14.5 −15.9 −13.0 −13.0 −13.1 | | | |

Group C4 confirms the floor 0.05 T row. The lower floor's p99 gain on seed 43 (−36.6%) does not carry over to the other seeds. Pooled it
equals the default floor 0.1 T. **Best router so far: crit-2-3 at pw = 2 with least laxity to
S* = 3:** −14.0% mean and −29.1% p99 against `pc-prefix1-active1`, against −8.4% / −20.6% at the
checkpoint. Caveat: T, R and slack are all clairvoyant, taken from each family's isolated run;
only the family's arrival is observed online.

## Reproducing the headline

From the root of this branch:

```bash
source .inference-sim-env/activate      # Go 1.27.2 on PATH; or any go >= 1.27.2
research/outputs/routing-noprefix/reproduce_family.sh            # seeds 42-46, about 50 minutes
research/outputs/routing-noprefix/reproduce_family.sh --check    # seed 43 only, about 25 minutes
```

- **Setup.** As for the checkpoint. The script clones blis-catalog 0.3.0 and blis-registry v0.2.0
  if `BLIS_CATALOG` and `BLIS_REGISTRY` are unset. It builds the patched router fork with
  `setup_router_fork.sh` if `research/outputs/deps/llm-d-router-v1.0.0-blis.1-research` is missing.
  The fork is `inference-sim/llm-d-router` v1.0.0-blis.1 plus `llm-d-router-research.patch`: the
  `softreserve` plugins, including the size scorer's `load`, `missCost` and family-age options and
  their tests. Then it builds BLIS.
- **Steps.**
  - The family files (the committed lengthened traces).
  - `isolated.py --prefix`, which gives each request's isolated start and duration, the input to the
    slack and remaining-time tags.
  - The `crit-2-3` and `crit-2-3+fam` tagged files.
  - `psweep.py` group BEST on seeds 42–46: the baseline, 1/T² pw 2, crit-2-3 and crit-2-3 + least
    laxity 3. These are the rows of the [headline table](#headline).
  - The pooled table.
- **Rate.** The committed 0.21797 by default. `--calibrate` recalibrates it first, which takes about
  an hour; a recalibrated rate has no committed lines to compare with.
- **Check.** Every result line is compared with the committed ones in
  `research/outputs/routing-prefix{-fam,-kv,}/results/results.txt`. BLIS is deterministic, so each
  must match exactly. The 1/T² line of seed 43 predates the KV field, so for it only the part before
  the KV field is compared. The script ends with `DONE: every result line matches the committed
  ones` or exits 1.
- **Outputs.** In `--root`, by default `research/outputs/routing-prefix-repro/`: `results.txt`,
  `pooled.txt` and `reproduce.log`. The runs keep about 6 GB. Rerunning with the same root resumes.
- **Other rounds.** Groups K, K2, K3, C2, A1, A2, C3 and C4 in `psweep.py` rerun the remaining
  tables, after `psweep.py prepare <seeds> <groups>`. Each round section names its group, and the
  `ROUTING_PREFIX_ROOT` its runs used.

## Size and critical-path ablation

This extension of `research/family-priority` at `21daee1` uses the workload, simulator,
router fork, isolated family runtimes and arrival seeds of the headline experiment. All four
cells use a prefix-cache scorer at weight 1 and a marginal load scorer at weight 2. Family age
and replica reservations are off. The policies change replica selection at request arrival.

The size signal gives a family weight proportional to 1/T², where T is its median isolated
completion time. The critical-path signal gives each call with slack above 2% of its family's
isolated makespan one ninth of its base weight. The other 25,547 of 56,521 calls keep their full
weight. Critical-only uses the same base weight for every family. The combined policy multiplies
the two weights.

Slowdown is loaded family completion time divided by T. Each seed contains the same 186 families.
Dropping the first and last 18 family arrivals leaves 150 observations per seed. Mean, median and
p99 pool those 750 observations. Batch makespan uses all 186 families and measures time between
first arrival and last completion, averaged across the five seeds.

| Routing signal | Mean slowdown | Median | p99 | Mean reduction vs equal weights | Mean reduction vs published baseline | Batch makespan (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Equal weights | 2.078 | 1.996 | 4.689 | 0.0% | −4.1% | 4,007 |
| Short-family weight | 1.827 | 1.768 | 3.219 | 12.0% | 8.4% | 4,149 |
| Critical-path weight | 1.909 | 1.790 | 4.070 | 8.1% | 4.4% | 3,980 |
| Both weights | 1.737 | 1.662 | 3.012 | 16.4% | 13.0% | 4,096 |
| Published baseline (`pc11`) | 1.996 | 1.920 | 4.051 | 3.9% | 0.0% | 4,009 |

All four ablation cells use the same balance between prefix affinity and load. The published
baseline puts weight 1 on active load, so it gives a different denominator. Adding criticality
to size weighting cuts mean slowdown by a further 4.9% relative to size alone.

Against equal weights, size alone cuts mean slowdown for the shortest 40% of families by 32.1%
and raises it for the longer 60% by 3.6%. Criticality alone cuts both groups' means by about 8.1%.
Together they cut the two groups' means by 34.6% and 2.2%, respectively. All three policies
improve mean family slowdown on all five seeds. Criticality alone also finishes the batch
earlier on every seed (0.7% earlier on average). Size alone finishes 3.6% later on average,
and the combination finishes 2.2% later.

All 25 policy/seed pairs completed all 56,521 requests. Three seed-43 replays (published baseline,
size and combined) came from the previous verified reproduction. The 20 policy/seed result lines
that already existed match Anthony's records to their published precision.

To reproduce the ablation from the repository root, use the same environment as the headline.

```bash
source .inference-sim-env/activate
research/outputs/routing-noprefix/reproduce_family.sh --factorial
```

The script checks the existing policies against the earlier result lines and all five policies
against the [pooled table](research/outputs/routing-prefix-factorial/results/pooled.csv) and
[per-seed table](research/outputs/routing-prefix-factorial/results/per-seed.csv).
It stores the replays in `research/outputs/routing-prefix-factorial-repro/` by default.

## Shortest family first with local critical-path selection

This experiment moves the scheduling decision inside each replica. Every local policy uses the
factorial experiment's `ctrl-uniform-pw2` router, the same 186 lengthened families and the same
five arrival streams. All eight B200 replicas are shared and prefix caching is on.

When a replica forms a batch, it orders the ready requests in its waiting queue. It first picks
the root family with the shortest total isolated runtime T. The size-only policy keeps FIFO
order inside that family. The hierarchical policy picks the request with the least isolated DAG
slack inside that family. Slack is computed from isolated request durations, dependencies and
recorded delays, rounded to the nearest microsecond. Lower slack wins even when every available
request is off the isolated critical path. Equal slack preserves queue order. One pair of families
has identical T and is ordered by family ID. Both policies preserve the engine's existing KV
protection, batch limits and FCFS preemption policy.

The router sees the same prefix and load signals as the FCFS control. Changed admission order
can change future cache contents, loads, child-request arrival times and placements. Family
slowdown and batch makespan use the same denominators, trim and pooling as the routing table.

| Policy | Mean slowdown | Median | p99 | Batch makespan |
| --- | ---: | ---: | ---: | ---: |
| Equal-weight router, local FCFS | 2.078× | 1.996× | 4.689× | 4,006.63 s |
| Same router, shortest family then FIFO | −0.29% | −0.35% | +1.19% | +0.04% |
| Same router, shortest family then least slack | +0.14% | −0.07% | +1.29% | +0.06% |
| Earlier size-and-criticality router, local FCFS | −16.39% | −16.74% | −35.75% | +2.23% |

Percentages are changes from the first row. Lower values are better. Each row includes 750
retained family observations. Shortest-family-first with FIFO reduced mean slowdown on each
seed. Adding least-slack selection increased mean slowdown relative to that size-only policy
on every seed, by 0.43% pooled. Compared with FCFS the hierarchical policy's per-seed mean
changes ranged from −0.34% to +1.05%.

Across five hierarchical replays the scheduler logged 574 distinct same-family head reversals
at the queue-ordering step. In 148 observations it admitted the lower-slack request on that tick
and the displaced request later. Both entered on the same tick in 201 observations, and neither
entered on that tick in 225. These counts cover observed head changes. Requests farther back in a
batch can also change order. All 56,521 requests completed in every replay, and a fresh FCFS
control on seed 43 reproduced the archived workload and per-request metrics exactly.
[Pooled outcomes](research/outputs/routing-local-admission/results/pooled.csv) ·
[Per-seed outcomes](research/outputs/routing-local-admission/results/per-seed.csv) ·
[Queue decisions](research/outputs/routing-local-admission/results/reorder-counts.csv)

To reproduce, start with a completed `reproduce_family.sh --factorial` directory. The commands
below use that script's default output location.

```bash
source .inference-sim-env/activate
scripts=research/outputs/routing-noprefix
baseline=research/outputs/routing-prefix-factorial-repro
local_runs=research/outputs/routing-local-admission-repro
python3 -I "$scripts/local_admission.py" --baseline-root "$baseline" --root "$local_runs"
python3 -I "$scripts/local_admission_report.py" --baseline-root "$baseline" --root "$local_runs" --include-router-both
```

### Higher arrival rate and replica queues

We repeated the comparison at **0.36 root families/s**, the highest rate in the prefix-on
calibration sweep, up from **0.21797/s**. The 186 families, their order and DAGs, the five
Poisson arrival seeds (42–46), and the eight single-B200 replicas serving GPT-OSS-120B were
the same. The two local policies kept the equal-weight, prefix-aware router. The final row
uses Anthony's combined routing policy and FCFS admission. Each slowdown row pools the middle
150 families by arrival per seed (750 observations). The whole-batch clock includes all 186
families and is averaged over seeds.

| Policy at 0.36 families/s | Mean family slowdown | Median | p99 | Batch makespan |
| --- | ---: | ---: | ---: | ---: |
| Equal-weight router, local FCFS | 2.840× | 2.662× | 6.622× | 3,889.19 s |
| Same router, shortest family then FIFO | −0.14% | +0.39% | −3.79% | +0.08% |
| Same router, shortest family then least slack | −0.74% | −0.30% | +1.12% | +0.03% |
| Size-and-criticality router, local FCFS | −19.28% | −17.55% | −33.18% | +5.19% |

Percentages are relative to FCFS at 0.36 families/s. Negative values are better. The
hierarchy's change in mean slowdown relative to FCFS ranged from −1.92% to +0.19% across
seeds. Its pooled mean was 0.60% lower than shortest family then FIFO, with a 5.10%
higher p99. The local hierarchy finished the full batch 1.25 s later than FCFS on average.
[Higher-load pooled outcomes](research/outputs/routing-local-admission-load/results/r0.36/pooled.csv) ·
[Per-seed outcomes](research/outputs/routing-local-admission-load/results/r0.36/per-seed.csv)

| FCFS queue pressure, pooled over 8 replicas and 5 seeds | 0.21797 families/s | 0.36 families/s |
| --- | ---: | ---: |
| Admissions with ≥2 requests waiting before batch formation | 2,398 / 280,230 (0.86%) | 5,065 / 279,390 (1.81%) |
| Admissions with more waiting than admitted | 1,129 / 280,230 (0.40%) | 3,666 / 279,390 (1.31%) |
| Maximum queue depth before an admission | 11 | 33 |
| One-second replica samples with ≥2 waiting during the retained family arrivals | 1.18% | 2.05% |

An admission is a replica scheduler step that accepts at least one request from the waiting
queue. The first three rows cover the full replay. A step may admit multiple requests, and
KV or batch limits may prevent a waiting request from entering. The last row samples the
post-step waiting gauge at one-second intervals between the first and last retained family
arrivals. Under the local hierarchy itself, 1.70% of higher-load admission steps saw at least
two requests waiting and 1.22% admitted fewer than were waiting. Two waiting requests can
also belong to different root families, in which case the shortest-family rule chooses between
them before slack is considered.
[Original-rate admissions](research/outputs/routing-local-admission-load/results/r0.21797/queue-admission-steps-pooled.csv) ·
[Higher-rate admissions](research/outputs/routing-local-admission-load/results/r0.36/queue-admission-steps-pooled.csv) ·
[Original-rate one-second samples](research/outputs/routing-local-admission-load/results/r0.21797/queue-second-samples-pooled.csv) ·
[Higher-rate one-second samples](research/outputs/routing-local-admission-load/results/r0.36/queue-second-samples-pooled.csv)

All 25 replays completed all 56,521 requests. The five freshly instrumented original-rate
FCFS controls reproduced the archived workload and per-request metrics exactly. Within a
seed, all four higher-load arms used identical family arrival times and request/token
identities. Relative to the original rate, family arrival times scaled by 0.21797/0.36 to
within one microsecond.

To reproduce the higher-load comparison and the matched queue measurements at the original
rate, use the completed factorial directory from the previous section.

```bash
source .inference-sim-env/activate
scripts=research/outputs/routing-noprefix
baseline=research/outputs/routing-prefix-factorial-repro
runs=research/outputs/routing-local-admission-load-repro
python3 -I "$scripts/local_admission.py" --baseline-root "$baseline" --root "$runs/r0.21797" \
  --rate 0.21797 --policies fcfs --queue-report
python3 -I "$scripts/local_admission_report.py" --root "$runs/r0.21797" --rate 0.21797 --policies
python3 -I "$scripts/local_admission.py" --baseline-root "$baseline" --root "$runs/r0.36" \
  --rate 0.36 --policies fcfs size hierarchical router-both --queue-report
python3 -I "$scripts/local_admission_report.py" --root "$runs/r0.36" --rate 0.36 --include-router-both
```
