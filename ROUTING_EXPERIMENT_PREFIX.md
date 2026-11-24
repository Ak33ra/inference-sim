# Routing experiment under load, prefix caching on

The prefix-caching counterpart of `ROUTING_EXPERIMENT_NOPREFIX.md`: does size-weighted routing
(Preliminaries 4–5 there) still help when prefix affinity matters? Branch
`research/soft-reservation-prefix` (worktree `.worktrees/soft-reservation-prefix`), which merges
`research/optrouting-prefix-data`.

## Setup

| | |
| --- | --- |
| Cluster | As in the no-prefix experiment: 8 × B200, GPT-OSS-120B mxfp4, TP1, the commit0 serving template, with `enable_prefix_caching: true`. |
| Workload | The lengthened traces `research/outputs/optrouting/data-prefix/traces/{commit0,oolong}.jsonl.zst`: 164 commit0 + 22 Oolong families, each once, shuffled per seed (`random.Random(seed)`). Each family has its own 16k-token system prompt, and its children inherit the root's context. |
| Metric | Family slowdown = loaded root latency ÷ the family's isolated root latency with prefix caching on (`root_median_s` in `data-prefix/root_e2e.csv` and `data-prefix/oolong/root_e2e.csv`; each family alone under `pc-prefix1-active1`, median over seeds 42–46). Trim the first and last 10% of arrivals. |
| Baseline router | `research/configs/routers/pc-prefix1-active1.yaml`: prefix-cache scorer 1 + active-request scorer 1, max-score picker (see `research/outputs/optrouting/README.md`, Router). |
| Load | Poisson root arrivals at the rate where the baseline's mean slowdown, pooled over seeds 42–46, is 2.0. |
| Harness | `research/outputs/routing-noprefix/experiment.py --prefix`, driven by `psweep.py` and `reproduce_prefix.sh` (see [Reproducing](#reproducing)). Run data in `research/outputs/routing-prefix/` (gitignored), committed results in `research/outputs/routing-prefix/results/`. |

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

## Reproducing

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
