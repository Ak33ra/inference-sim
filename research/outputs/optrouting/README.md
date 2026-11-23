# Optimal isolated root-session latency (commit0 and Oolong, 8 × B200)

For every commit0 and Oolong agentic family, this directory gives the root session's end-to-end
latency when the family runs **alone** on 8 GPT-OSS-120B (mxfp4) B200 replicas (TP1). The latency
is reported under three routings:

- **Optimal**: the best work-conserving routing, or a tight bracket around it where it can't be
  proven (see [How exact the optimum is](#how-exact-the-optimum-is)).
- **JSQ**: the stock llm-d router config, `research/configs/routers/jsq.yaml`.
- **Least-token**: the stock llm-d router config, `research/configs/routers/least-token.yaml`.

The optimal value is the denominator of the root-session slowdown metric: loaded latency divided
by optimal isolated latency.

## Contents

| Path | What it is |
| --- | --- |
| `optimal_isolated.py` | The whole pipeline: extract families, isolated runs, fork search, report. |
| `replicate.sh` | Driver: clones the pinned catalog and registry if needed, then runs the pipeline. |
| `data/` | Commit0 results (164 families), produced by `./replicate.sh`. |
| `data/oolong/` | Oolong results (25 families), produced by `./replicate.sh --dataset oolong`. |
| `work/`, `work/oolong/` | Scratch and checkpoints (gitignored; safe to delete once the data exists). |
| `prefix_isolated.py`, `replicate_prefix.sh` | Prefix caching on, lengthened traces, `pc-prefix1-active1` router: see [Prefix caching on](#prefix-caching-on-data-prefix). |
| `lengthen_prefix.py` | The trace transform `prefix_isolated.py` applies: children inherit the root's context, plus a 16k-token system prompt. |
| `loaded_prefix.py` | Loaded routing comparison with prefix caching on: Poisson family arrivals onto one cluster. |
| `data-prefix/`, `data-prefix/oolong/` | Isolated results with prefix caching on; scratch in `work-prefix/` (gitignored). |
| `data-prefix/traces/` | The lengthened traces those results were run on (zstd JSONL). |
| `data-prefix/loaded/` | Summaries of the loaded comparison that chose the router. |

Each data directory holds:

| File | What it is |
| --- | --- |
| `root_e2e.csv` | One row per family: optimal, lower bound, JSQ and least-token root latency. |
| `forks.csv` | One row per fork: lower bound, optimal and how it was proven, JSQ and least-token fork makespan. |
| `partitions.json` | The best pinned routing: `{family: {spawn request: [[children on GPU 1], ...]}}`. |
| `summary.json` | Counts, seeds, consistency checks, per-bucket excess over optimal. |

## Datasets

| `--dataset` | Families | Source | Serving template |
| --- | --- | --- | --- |
| `commit0` (default) | 164 | `traces/commit0-fanout-buckets/*/traces.jsonl.zst`, ids starting `commit0` | `research/configs/semiclosed/commit0-overlap-jsq-8replicas.json` |
| `oolong` | 25 | `natural-oolong-fanout.jsonl.zst` (repo root) | `research/configs/semiclosed/natural-oolong-8nodes.json` |

Both templates set the same serving: GPT-OSS-120B mxfp4, one B200 per replica, TP1, prefix
caching off. The script copies the serving block and replaces the trace, router, replica count,
seed and arrivals.

## Definitions

- **Family**: one trace line. A family is a root session plus child (subagent) sessions, nested
  one level deep. Requests within a session form a chain.
- **Root end-to-end latency**: from the root's first request to the family's last completion,
  which equals the family makespan. It includes the time spent waiting for child sessions at
  joins. In one commit0 family (`c0nat4/graphene_s2`), the root's last request spawns a child that
  is never joined. There the latency runs until that child finishes.
- **Fork**: the child sessions spawned by one root request. The fork makespan runs from the spawn
  request's completion to the last child's completion.
- **Bucket**: for commit0, the source directory (`w00-04`, …, `w65-69`), named by peak fork width.
  The commit0 router-grid experiment used the 6 families in `w25-29` and `w30-34`. Oolong has a
  single bucket, `oolong`.
- **Excess**: `jsq_excess_pct = 100 × (JSQ median / optimal − 1)`, and the same for least-token.

## Method

1. **Structure check.** For every fork, the root's next request after the spawn is the join of
   every child, so the root is idle while the fork runs. The exception is a terminal fork, which
   is never joined. The script asserts this, plus one-level nesting and one spawn per child. Both
   datasets pass.
2. **Isolated runs.** All families run in one BLIS semi-closed run on 8 replicas, arriving 12,000 s
   apart; the longest commit0 family takes about 3,400 s. This is done for each router and each
   seed (default 42–46). The seed only changes router tie-breaking. The script asserts that no two
   families overlap.
3. **Fork routing.** Because the root is idle during a fork, pinning children to GPUs makes the
   GPUs independent. Each GPU's subset of children is simulated as its own single-replica run,
   keeping each child's recorded offset after the spawn. The search works like this:
   - **Lower bound:** the slowest child run alone on an idle GPU. No routing can beat it.
   - **Greedy assignment:** a longest-first greedy places each child on the GPU where it finishes
     earliest.
   - **Local search:** move/swap local search runs on any fork the greedy leaves above the bound.
   - **Exhaustive search:** a fork that is still above the bound, and has at most 12 children, has
     every split of its children across all 8 GPUs enumerated and scored.
4. **Family latency.** Routing can't change root requests, which run one at a time, so

   `optimal = observed root latency − Σ over forks (observed fork − best fork)`
   `optimal_lower_bound = observed root latency − Σ over forks (observed fork − fork lower bound)`.

   This is computed from every isolated run, and `optimal_spread_s` records how much the results
   disagree; it should be 0.

## How exact the optimum is

`forks.csv` labels each fork in its `proof` column:

| `proof` | Meaning |
| --- | --- |
| `lower_bound` | The best routing equals the lower bound. It's optimal over all work-conserving routings, including per-request routing. |
| `exhaustive_pinned` | No pinning of whole child sessions to GPUs does better. A routing that moves a session between GPUs mid-chain might, by up to `optimal_s − lower_bound_s`. |
| `none` | The best pinned routing found by greedy and local search. The true optimum lies between `lower_bound_s` and `optimal_s`. |

The lower bound can't be reached when a fork has more children than GPUs and its children are
short: some children must then share a GPU, and the shared GPU finishes after the slowest child
would alone.

In `root_e2e.csv`, a family's optimum is exact when `forks_not_at_bound` is 0. Otherwise the true
optimum lies between `optimal_lower_bound_s` and `optimal_s`. `summary.json` reports
`forks_by_proof`, `families_optimal_equals_lower_bound` and `max_optimal_minus_lower_bound_s`.

Every lower bound relies on one assumption that isn't verified here: batching a request with
others never makes it finish earlier than running it alone. The exhaustive search relies on the
same assumption, since it only enumerates splits that use all 8 GPUs.

## Oolong results

These are from `./replicate.sh --dataset oolong` on seeds 42–46, which took 5.5 minutes on a
24-core machine.

- **Proofs:** of the 67 forks, 61 reach the lower bound, 3 are `exhaustive_pinned` and 3 are
  `none`; the last three have 20, 39 and 44 short children.
- **Exactness:** for 20 of the 25 families the optimum is exact. For the other 5, the gap between
  the best routing found and the lower bound is 0.03–1.03 s, which is at most about 4% of the
  family's latency.
- **Agreement:** `max_optimal_spread_s` is 0.0 across all 10 isolated runs, and re-simulating 100
  cached subsets matched exactly.
- **Excess over optimal:** median 1.48% for JSQ (max 9.19%) and 1.54% for least-token (max 5.62%).
  The Oolong children are short, around a second each, so a single placement decision is likely a
  larger share of each fork than it is in commit0.

## Prefix caching on (`data-prefix/`)

`data-prefix/` is the prefix-caching counterpart of `data/`: each family's root end-to-end latency
when it runs alone on the same 8 replicas, with `enable_prefix_caching: true`. It is the
denominator for root slowdown in prefix-caching experiments. Three things differ from `data/`:

- **Lengthened traces.** The families are transformed so that prefix caching matters (see
  [below](#lengthened-traces)), and three Oolong families are dropped.
- **A router, not an optimum.** With prefix caching, a child routed to the replica that holds its
  parent's prefix can beat its own solo time on an idle GPU, so the lower bound in
  [Method](#method) no longer holds and no optimum is searched for. The reference is the
  `pc-prefix1-active1` router, chosen as described [below](#router).
- **Per-run isolation.** Each (family, seed) is its own BLIS run, so every family starts with an
  empty KV cache and an empty router prefix index. Seeds are 42–46.

### Lengthened traces

On the recorded traces, prefix caching barely changes latency. A commit0 child shares about 640
tokens with its siblings and one block with the root; an Oolong child shares a ~400-token template
and then reads its own document. On 11 sample families the best router with caching on was only
4% (commit0) and 5% (Oolong) faster than JSQ with caching off.

`lengthen_prefix.py` changes only `in` and `hash_ids`; ids, timings, outputs and the fork
structure stay as recorded:

- **Inherit** (`--inherit`, on by default): every request of a child session starts with the
  root's prompt at the spawn request, followed by the child's own blocks. Blocks the request
  already shares with that prompt (commit0 children repeat the root's first block) aren't
  repeated. A few commit0 children compact their context mid-session and restart with fresh
  blocks; they keep the inherited context at the head. Over the datasets a child inherits a median
  of 18.9k tokens in commit0 (p90 36.9k) and 14.9k in Oolong (p90 60.2k). The root's output at the
  spawn is not included.
- **System prompt** (`--system 16384`, the default): every request of a family, root and
  children, starts with 16,384 tokens of a system prompt. Each family has its own, so families
  never share cache content.
- **Drop**: a family with any request whose prompt plus output exceeds the template's
  `max_model_len` (131,072) is dropped, since BLIS fails such a request. That removes three Oolong
  families, `trec_coarse-L4096k-q22000227` s0 and s2 and `trec_coarse-L512k-q19000255` s1, and
  no commit0 family. `summary.json` lists them.

commit0's prompt tokens grow from 667 M to 2.58 G. With these traces, the best router on the 11
sample families is 20% (commit0) and 17% (Oolong) faster than cache-off JSQ.
`--no-inherit --system 0` runs the traces as recorded.

**The lengthened traces are committed** as `data-prefix/traces/commit0.jsonl.zst` (164 families)
and `data-prefix/traces/oolong.jsonl.zst` (22 families). Use them directly as the input of other
prefix-caching experiments: they are weka-dag JSONL, one family per line, and each family keeps
its recorded id.

| File | sha256 of the decompressed JSONL |
| --- | --- |
| `commit0.jsonl.zst` | `10f6678057d8036e88dd3fe2dab71627bf85aac214c727177fa97878f68cd9a5` |
| `oolong.jsonl.zst` | `a5dfa9df059e02c9f9a2e118b8164c3efc4d6d3ebdd21e4c22f30de572500c0b` |

They are derived from the source traces in this repo:
- `traces/commit0-fanout-buckets/*/traces.jsonl.zst`, filtered to ids starting `commit0`.
- `natural-oolong-fanout.jsonl.zst`, whose sha256 is
  `d028b68214415f1b48262482dbad4e9f1116383950045535ef3238a3e1491de2`.

They are exactly the `WORK/families.used.jsonl` that `prefix_isolated.py` writes with the default
transform, compressed with `zstd -19`. A default run on a whole dataset checks this and refuses to
continue if the two differ. If you change the transform or the source traces on purpose,
regenerate them:

```bash
rm -rf work-prefix/isolated/commit0         # its runs were made from the old families
./replicate_prefix.sh --dataset commit0   # refused, after writing work-prefix/isolated/commit0/families.used.jsonl
zstd -19 -f work-prefix/isolated/commit0/families.used.jsonl -o data-prefix/traces/commit0.jsonl.zst
./replicate_prefix.sh --dataset commit0   # now runs
```

The check runs before any simulation, so a refused run costs seconds. Check a copy with
`zstd -dc data-prefix/traces/commit0.jsonl.zst | sha256sum`.

### Router

`research/configs/routers/pc-prefix1-active1.yaml` scores replicas with the prefix-cache scorer
and the active-request scorer at weight 1 each, then picks the maximum. The active-request
scorer uses the router's own in-flight request counts, which are current at every decision. JSQ
(`jsq.yaml`) is the active-request scorer alone, so the two differ only by prefix affinity.

It was chosen in two steps, both on the lengthened traces.

**Isolated, 11 families, 17 routers, 5 seeds** (6 commit0 families, one from each of `w00-04`,
`w05-09`, `w10-14`, `w20-24`, `w25-29` and `w30-34`, and 5 Oolong families). This is the geometric
mean of root latency against cache-off JSQ:

| Router | commit0 | Oolong |
| --- | --- | --- |
| `pc-prefix1-active1`, `-active2`, `-active4`, `inflight-load` | −19.7% to −19.9% | −17.0% to −17.1% |
| `jsq` | −18.8% | −13.6% |
| BLIS default | +14.7% | +25.2% |
| `pc-prefix2-active1`, `pc-prefix4-active1` | +14.7% | +4.8%, +34.1% |

The default router (queue 2, KV-cache-utilization 2, prefix-cache 3) packs each commit0 family
onto one replica. Its children all fit in the running batch, so the queue scorer sees no waiting
requests and prefix affinity wins. Weighting prefix affinity at twice the active-request count or
more does the same once the prefixes are long. Of the router configs in this table, only
`pc-prefix1-active1.yaml` is kept. The `-active2`/`-active4` and `prefix2`/`prefix4` variants
differ only in the two weights, and `inflight-load` is `examples/llm-d/inflight-load.yaml`.

**Loaded.** `loaded_prefix.py` replays a Poisson stream of families onto one 8-replica cluster:
- **commit0:** all 164 families.
- **Oolong:** the 22 families × 10 copies.

Slowdown is loaded root latency divided by the family's `data-prefix/` latency. The first and
last 10% of arrivals are excluded. Mean slowdown, with the prompt cache hit rate in brackets:

| Families/s | commit0 JSQ | commit0 `pc-prefix1-active1` | Families/s | Oolong JSQ | Oolong `pc-prefix1-active1` |
| --- | --- | --- | --- | --- | --- |
| 0.0175 | 1.03 (0.91) | 1.02 (0.97) | 0.05 | 1.18 (0.59) | 1.08 (0.66) |
| 0.07 | 1.16 (0.90) | 1.12 (0.96) | 0.1 | 1.38 (0.59) | 1.27 (0.66) |
| 0.14 | 1.89 (0.81) | 1.36 (0.98) | 0.2 | 2.23 (0.58) | 1.93 (0.68) |
| 0.2 | 2.69 (0.77) | 1.66 (0.98) | 0.3 | 5.03 (0.55) | 3.49 (0.69) |

`pc-prefix1-active1` has the lowest mean slowdown at every load in both datasets.
`pc-prefix1-active2` and `inflight-load` are within 3% of it below saturation, which covers every
commit0 load and Oolong up to 0.2 families/s.

- **Why JSQ falls behind under load:** it spreads every family over all replicas, so each replica
  holds every family's prefixes. As families accumulate, those prefixes are evicted and
  recomputed. On commit0, JSQ evicts 2.5–11× more cached blocks than `pc-prefix1-active1`, with no
  preemptions.
- **Oolong saturates from 0.6 families/s** for every router.
- **The full sweep** (6 routers, including the default and cache-off JSQ, at every load) is in
  `data-prefix/loaded/{commit0,oolong}_summary.csv`.

### Files

`data-prefix/` (commit0) and `data-prefix/oolong/` hold:

| File | What it is |
| --- | --- |
| `root_e2e.csv` | One row per family: root latency (median/min/max over seeds), prompt cache hit rate, placement, and the KV footprint. |
| `forks.csv` | One row per fork: fork makespan (median/min/max), and how many replicas its children's first requests used. |
| `kv.csv` | One row per (family, seed, replica): GPU KV blocks, peak blocks in use, preemptions, cached blocks evicted. |
| `summary.json` | The setup (router, transform, `max_model_len`), dropped families, families whose KV cache filled, preempted or evicted, and per-bucket medians. |

`data-prefix/traces/` holds the lengthened input traces, `commit0.jsonl.zst` and
`oolong.jsonl.zst` (see [Lengthened traces](#lengthened-traces)).

`data-prefix/loaded/` holds the loaded sweep's `summary.csv` per dataset:
- **Latency:** mean, median, p90 and max slowdown, and mean root latency.
- **Cache:** hit rate and cached-block evictions.
- **KV:** preemptions and peak KV in use.

Its slowdowns use the `data-prefix/` latencies.

The KV columns:

- `kv_peak_used_*`: the peak number of blocks held by running requests. Blocks that are free but
  still cached don't count, so this is vLLM's `kv_cache_usage_perc`.
- `kv_full`: the peak reached 99.9% of the replica's 81,191 blocks (1.30 M tokens).
- `cached_evictions_max`: the number of blocks still holding cached prefix content that were
  reused for new content, summed over replicas, maximum over seeds. In a loaded run this is
  cumulative and includes content of families that have finished.

These figures come from a research-only stderr line that BLIS prints when
`BLIS_RESEARCH_KV_REPORT` is set (`researchKVReport` in `sim/cluster/instance.go`, and
`CachedEvictions` in `sim/kv/cache.go`). Stdout is unchanged. `prefix_isolated.py` and
`loaded_prefix.py` set the variable and require the line.

### Results

The run took 3 minutes (commit0) and under 1 minute (Oolong), with 60 and 30 parallel runs on a
224-core machine:

- **KV capacity:** no family fills a replica, preempts or evicts cached content on any seed. The
  highest peak in use is 12% (commit0, the `w65-69` family) and 20% (Oolong).
- **Placement:**
  - **Wide forks:** every fork with 8 or more children spreads them over all 8 replicas (46 in
    commit0, 29 in Oolong).
  - **Narrow families:** 74 of the 153 commit0 families with children run on a single replica;
    each of them spawns only one child at a time. Oolong families use a median of 8 replicas.
- **Cache hit rate:** median 97% (commit0) and 60% (Oolong).
- **Determinism across seeds:** 127 of 164 commit0 families have the same root latency on every
  seed, and the largest spread is 2.5 s. Oolong's largest is 4.3 s.

### Replicating `data-prefix/`

The requirements are those of [Replicating](#replicating), plus this branch's BLIS with the KV
report:

```bash
cd research/outputs/optrouting
./replicate_prefix.sh                     # commit0 → data-prefix/
./replicate_prefix.sh --dataset oolong    # oolong → data-prefix/oolong/
./replicate_prefix.sh --router default --no-inherit --system 0 --work /tmp/w --out /tmp/d  # as recorded, BLIS default router
```

Options are listed by `python3 prefix_isolated.py --help`:

- **`--router`:** `default` selects BLIS's built-in router.
- **`--inherit`/`--no-inherit` and `--system`:** the transform.
- **`--no-prefix-cache`:** a cache-off reference.
- **`--seeds`, `--jobs` and `--only`:** as in `optimal_isolated.py`.

Finished runs are kept in `WORK/runs/` (default `work-prefix/isolated/<dataset>/`), and rerunning
resumes. `WORK/setup.json` records the router and transform, and a rerun with a different setup
is refused. `WORK/families.used.jsonl` holds the families as run. With the default transform on a
whole dataset, it must match `data-prefix/traces/<dataset>.jsonl.zst`.

The loaded comparison reads the committed traces and isolated latencies, so it doesn't need the
isolated runs first:

```bash
R=../../configs/routers
python3 loaded_prefix.py --dataset commit0 --families data-prefix/traces/commit0.jsonl.zst \
  --isolated data-prefix/root_e2e.csv --work work-prefix/loaded/commit0 \
  --rates 0.0175 0.035 0.07 0.1 0.14 0.2 --router jsq=$R/jsq.yaml --router pc-prefix1-active1=$R/pc-prefix1-active1.yaml
python3 loaded_prefix.py --dataset oolong --families data-prefix/traces/oolong.jsonl.zst \
  --isolated data-prefix/oolong/root_e2e.csv --work work-prefix/loaded/oolong --copies 10 \
  --rates 0.05 0.1 0.15 0.2 0.3 --router jsq=$R/jsq.yaml --router pc-prefix1-active1=$R/pc-prefix1-active1.yaml
```

Add `--router NAME=nocache:CONFIG` for a cache-off reference and `--router NAME=default` for BLIS's
built-in router. With 24 runs in parallel (`--jobs`), a commit0 batch took about 17 minutes and an
Oolong batch about 8.

## Replicating

You need:

- the repo, with `traces/commit0-fanout-buckets/` and `natural-oolong-fanout.jsonl.zst`;
- Go (the version `go.mod` requires), since `research/scripts/semi_closed.sh` builds `blis`;
- Python 3.10 or newer;
- the `zstd` CLI;
- `git` and network access for the first-run clone.

```bash
cd research/outputs/optrouting
./replicate.sh                                   # commit0: 164 families, seeds 42-46 → data/
./replicate.sh --jobs 12 --vacuum-jobs 4 --verify 300
./replicate.sh --dataset oolong --vacuum-jobs 10 # oolong: 25 families → data/oolong/
```

`replicate.sh` uses `BLIS_CATALOG` and `BLIS_REGISTRY` if they're set. Otherwise it clones
blis-catalog `0.3.0` and blis-registry `v0.2.0` into `research/outputs/deps/`.

Options are listed by `python3 optimal_isolated.py --help`:

- **`--dataset`:** `commit0` (default) or `oolong`. This also sets the default `--work` and
  `--out`.
- **`--seeds`:** router seeds for the isolated runs.
- **`--jobs`:** parallel single-replica subset batches. Each needs up to about 4 GB of RAM. The
  default is `min(cores / 3, RAM / 4 GB)`.
- **`--vacuum-jobs`:** parallel 8-replica isolated runs, default 3. A commit0 run needs about 5–6 GB
  of RAM, and running more than RAM allows makes the machine swap to a crawl. Oolong runs are
  small, so all 10 can run at once.
- **`--verify N`:** re-simulates N random cached subsets from scratch and asserts they match.
- **`--only REGEX`:** restricts the run to matching family ids, which needs a fresh `--work`. It's
  useful for a quick check. For example, `--only 'c0nat3/commit0__dulwich__wnat__s0$' --seeds 42 --work /tmp/w --out /tmp/d`
  gives an optimal of 110.38 s and a fork bound of 53.59 s in about 2 minutes.

**Resuming.** The pipeline is resumable. Finished isolated runs are kept in `WORK/vacuum/`, and
every simulated subset is saved to `WORK/cache.json` as soon as its batch finishes. After an
interruption, rerun the same command. Only isolated runs without a `workload.json` and uncached
subsets are redone. The cache is only valid for the same BLIS build, catalog and registry, so
delete the work directory if any of those change.

**Cost.**

- **Commit0:** most of the work is the fork search, with well over 10,000 subset simulations,
  dominated by the largest forks (up to 67 children). A 300-subset batch takes a single-threaded
  BLIS process about 2–3 minutes. On a 24-core, 30 GB machine, the isolated runs took tens of
  minutes per round, and the search took several hours. Since batches run in parallel, more
  `--jobs` (given the RAM) scales roughly linearly.
- **Oolong:** about 5 minutes in total.
