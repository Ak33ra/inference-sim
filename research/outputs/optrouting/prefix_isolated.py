#!/usr/bin/env python3
"""Isolated root-session end-to-end latency with prefix caching on.

The prefix-caching companion of optimal_isolated.py. For every commit0 or Oolong family (root
session plus its child sessions) run alone on 8 GPT-OSS-120B (mxfp4) B200 replicas (TP1), with
`enable_prefix_caching: true`:

  * root end-to-end latency and per-fork makespan, per router seed, and
  * each replica's KV-cache footprint: GPU KV blocks, the peak number in use, preemptions, and
    how many blocks still holding cached prefix content were evicted for reuse.

Defaults (the configuration behind data-prefix/):

  * Families are lengthened with lengthen_prefix.py: every child request starts with the root's
    context at its spawn (--inherit), and every request starts with a 16,384-token system prompt
    of the family's own (--system 16384). Families with a request longer than the template's
    max_model_len are dropped (three Oolong families). --no-inherit --system 0 runs the traces as
    recorded.
  * Router research/configs/routers/pc-prefix1-active1.yaml: prefix-cache scorer plus
    active-request scorer, weight 1 each. --router default uses BLIS's built-in llm-d router
    (queue 2, KV-cache-utilization 2, prefix-cache 3).

Every (family, seed) is its own BLIS run, so each family starts with an empty KV cache and a
fresh router prefix index on every replica. No optimum is searched for: with prefix caching a
child's solo time on an idle GPU is no longer a lower bound.

The KV figures come from a research-only stderr line BLIS prints when BLIS_RESEARCH_KV_REPORT is
set (researchKVReport in sim/cluster/instance.go, CachedEvictions in sim/kv/cache.go).

Usage (BLIS_CATALOG and BLIS_REGISTRY must be set; replicate_prefix.sh does that):
    prefix_isolated.py [--dataset commit0|oolong] [--work DIR] [--out DIR] [--seeds 42 43 ...] [--jobs N]
Finished runs are kept in WORK/runs/; rerunning resumes. WORK/setup.json records the router and
transform, and a rerun with different ones is refused. WORK/families.used.jsonl holds the families
as run. With the default transform on a whole dataset it must equal the committed
data-prefix/traces/<dataset>.jsonl.zst, or the run is refused.
"""
import argparse, collections, concurrent.futures as cf, csv, json, os, pathlib, re, statistics, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python -I leaves the script dir off sys.path
import optimal_isolated as oi
import lengthen_prefix as lp

HERE = oi.HERE
DATASETS = {
    "commit0": {"work": HERE / "work-prefix" / "isolated" / "commit0", "out": HERE / "data-prefix",
                "nocache": HERE / "data" / "root_e2e.csv"},
    "oolong": {"work": HERE / "work-prefix" / "isolated" / "oolong", "out": HERE / "data-prefix" / "oolong",
               "nocache": HERE / "data" / "oolong" / "root_e2e.csv"},
}
DEFAULT_ROUTER = oi.REPO / "research/configs/routers/pc-prefix1-active1.yaml"
BUILTIN = "BLIS default (llm-d built-in: queue 2, kv-cache-utilization 2, prefix-cache 3, max-score)"
KV_LINE = re.compile(r"BLIS_RESEARCH_KV instance=(\S+) total_blocks=(\d+) peak_used_blocks=(\d+) "
                     r"preemptions=(\d+) cached_evictions=(-?\d+)")
FULL_FRACTION = 0.999  # a replica whose peak in-use blocks reach this share of its blocks is "full"
PINNED = HERE / "data-prefix" / "traces"  # <dataset>.jsonl.zst: the lengthened families behind data-prefix/
PINNED_SYSTEM = 16384

ROUTER = DEFAULT_ROUTER  # --router: an EndpointPickerConfig path; None = BLIS's built-in llm-d router
PREFIX_CACHE = True  # --no-prefix-cache: a cache-off reference on the same families


def template():
    c = oi.template()
    c["serving"].pop("router", None)
    if ROUTER is not None:
        c["serving"]["router"] = {"endpoint_picker_config": str(ROUTER)}
    assert c["serving"]["engine"]["enable_prefix_caching"] is False, "template changed; check the serving block"
    c["serving"]["engine"]["enable_prefix_caching"] = PREFIX_CACHE
    return c


def run_one(work, idx, seed):
    """One family alone on 8 replicas with a cold cache. Returns the run directory."""
    out = work / "runs" / f"{idx:04d}-s{seed}"
    if (out / "workload.json").exists() and (out / "kv.json").exists():
        return out
    c = template()
    c["trace"] = {"format": "weka-dag", "path": str(work / "fam" / f"{idx:04d}.jsonl")}
    c["serving"]["cluster"]["replicas"] = oi.GPUS
    c["run"]["seed"] = seed
    c["run"]["arrivals"] = {"mode": "fixed", "interval_s": oi.FAMILY_SPACING_S, "seed": 42}
    oi.run_blis(c, out)
    rows = [dict(zip(("instance", "total_blocks", "peak_used_blocks", "preemptions", "cached_evictions"),
                     (m[0], *map(int, m[1:])))) for m in KV_LINE.findall((out / "run.log").read_text())]
    assert len(rows) == oi.GPUS and len({r["instance"] for r in rows}) == oi.GPUS, (out, "KV report missing", rows)
    assert all(r["cached_evictions"] >= 0 for r in rows), (out, "KV store has no eviction counter")
    metrics = json.loads((out / "metrics.json").read_text())
    (out / "kv.json").write_text(json.dumps({"replicas": rows, "prefix_cache": metrics.get("prefix_cache"),
                                             "cache_hit_rate": metrics.get("cache_hit_rate")}, indent=1))
    return out


def placement(run, fid):
    """Where the router put the family: {(family, child agent id): replica of the child's first
    request}, plus replicas_used and busiest_share (share of the family's requests on its busiest replica)."""
    reqs = json.loads((run / "metrics.json").read_text())["requests"]
    by = collections.Counter(r["handled_by"] for r in reqs)
    out = {"replicas_used": len(by), "busiest_share": max(by.values()) / sum(by.values())}
    for r in sorted(reqs, key=lambda r: r["arrived_at"]):  # metrics session_id is "<family>/<agent id>"
        assert r["session_id"].startswith(fid + "/"), (run, r["session_id"])
        out.setdefault((fid, r["session_id"][len(fid) + 1:]), r["handled_by"])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", choices=sorted(DATASETS), default="commit0")
    ap.add_argument("--work", type=pathlib.Path)
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--seeds", type=int, nargs="+", default=[42, 43, 44, 45, 46])
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 4),
                    help="parallel single-family 8-replica runs")
    ap.add_argument("--only", metavar="REGEX", help="only families whose id matches (needs a fresh --work)")
    ap.add_argument("--router", default=str(DEFAULT_ROUTER),
                    help="EndpointPickerConfig to route with, or 'default' for BLIS's built-in router "
                         "(default: %(default)s)")
    ap.add_argument("--inherit", action=argparse.BooleanOptionalAction, default=True,
                    help="child requests start with the root's context at the spawn (default: on)")
    ap.add_argument("--system", type=int, default=16384, metavar="TOKENS",
                    help="shared system-prompt tokens prepended to every request of a family (default: 16384)")
    ap.add_argument("--no-prefix-cache", action="store_true", help="turn prefix caching off (a reference run)")
    a = ap.parse_args()
    global ROUTER, PREFIX_CACHE
    ROUTER = None if a.router == "default" else pathlib.Path(a.router).resolve()
    PREFIX_CACHE = not a.no_prefix_cache
    if a.system % lp.BLOCK:
        sys.exit("--system must be a multiple of 64")
    oi.DS = oi.DATASETS[a.dataset]
    ds = DATASETS[a.dataset]
    a.work = (a.work or ds["work"]).resolve(); a.out = (a.out or ds["out"]).resolve()
    for v in ("BLIS_CATALOG", "BLIS_REGISTRY"):
        if not os.environ.get(v): sys.exit(f"{v} is not set (see README.md)")
    os.environ["BLIS_RESEARCH_KV_REPORT"] = "1"
    os.environ.setdefault("GOTMPDIR", str(a.work / "gotmp"))  # concurrent links overflow a small /tmp
    (a.work / "gotmp").mkdir(parents=True, exist_ok=True)
    max_len = oi.template()["serving"]["engine"]["max_model_len"]
    setup = {"dataset": a.dataset, "router": str(ROUTER.relative_to(oi.REPO)) if ROUTER else BUILTIN,
             "prefix_caching": PREFIX_CACHE, "inherit": a.inherit, "system_tokens": a.system,
             "max_model_len": max_len, "only": a.only}
    sp = a.work / "setup.json"
    if sp.exists() and json.loads(sp.read_text()) != setup:
        sys.exit(f"{a.work} was run with a different setup ({sp}); use a fresh --work")
    sp.write_text(json.dumps(setup, indent=1))

    bucket = oi.build_families(a.work, a.only)
    families, dropped = {}, []
    for line in open(a.work / "families.jsonl"):
        if not line.strip(): continue
        fam = json.loads(line)
        if a.inherit or a.system:
            lp.transform(fam, a.inherit, a.system // lp.BLOCK)
        if lp.overlong(fam, max_len):
            dropped.append(fam["id"]); continue
        families[fam["id"]] = fam
    if dropped:
        oi.log(f"dropped {len(dropped)} families with a request over max_model_len {max_len}: {dropped}")
    bucket = {f: b for f, b in bucket.items() if f in families}
    index = {fid: i for i, fid in enumerate(families)}
    (a.work / "fam").mkdir(exist_ok=True)
    used = []
    for fid, i in index.items():
        line = json.dumps(families[fid], separators=(",", ":")) + "\n"
        used.append(line)
        p = a.work / "fam" / f"{i:04d}.jsonl"
        if not p.exists(): p.write_text(line)
        elif p.read_text() != line:  # same flags, changed transform or sources: old runs don't apply
            sys.exit(f"{p} differs from family {fid} as now built; use a fresh --work")
    (a.work / "families.used.jsonl").write_text("".join(used))
    pinned = PINNED / f"{a.dataset}.jsonl.zst"
    if a.inherit and a.system == PINNED_SYSTEM and not a.only and pinned.exists():
        committed = subprocess.run(["zstd", "-dc", str(pinned)], capture_output=True, text=True, check=True).stdout
        if committed != "".join(used):
            sys.exit(f"the lengthened families differ from {pinned}: the transform or the "
                     f"source traces changed. Regenerate that file (see README.md) if the change is intended.")
    (a.work / "index.json").write_text(json.dumps(index, indent=1))
    forks = {}
    for fid, fam in families.items():
        _, _, by_spawn = oi.forks_of(fam)
        for sp_req, kids in by_spawn.items():
            forks[(fid, sp_req)] = kids
    oi.log(f"{len(forks)} forks across {len(families)} families; {len(families) * len(a.seeds)} runs")

    todo = [(fid, s) for fid in families for s in a.seeds]
    runs, done = {}, 0
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        futs = {ex.submit(run_one, a.work, index[fid], s): (fid, s) for fid, s in todo}
        for fut in cf.as_completed(futs):
            runs[futs[fut]] = fut.result(); done += 1
            if done % 25 == 0 or done == len(todo): oi.log(f"{done}/{len(todo)} runs done")
    # the data/ no-cache optimum is only comparable when the families are unchanged
    nocache_path = ds["nocache"] if not (a.inherit or a.system) else None
    report(a, bucket, families, forks, runs, setup, dropped, nocache_path)


def report(a, bucket, families, forks, runs, setup, dropped, nocache_path):
    a.out.mkdir(parents=True, exist_ok=True)
    med = statistics.median
    seeds = sorted(a.seeds)
    obs = {k: oi.observed(p / "workload.json") for k, p in runs.items()}
    kv = {k: json.loads((p / "kv.json").read_text()) for k, p in runs.items()}
    place = {k: placement(p, k[0]) for k, p in runs.items()}
    nocache = {}
    if nocache_path and nocache_path.exists():
        nocache = {r["family"]: float(r["optimal_s"]) for r in csv.DictReader(open(nocache_path))}

    fork_rows = []
    for f in sorted(forks):
        v = [obs[(f[0], s)][0][f] for s in seeds]
        used = [len({place[(f[0], s)][(f[0], k)] for k in forks[f]}) for s in seeds]
        fork_rows.append({"family": f[0], "spawn_request": f[1], "children": len(forks[f]),
                          "makespan_median_s": round(med(v), 3), "makespan_min_s": round(min(v), 3),
                          "makespan_max_s": round(max(v), 3),
                          "child_replicas_used_median": med(used), "child_replicas_used_max": max(used)})
    kv_rows, fam_rows = [], []
    order = [b for b, _ in oi.DS["sources"]]
    for fid in sorted(families, key=lambda x: (order.index(bucket[x]), x)):
        fk = [f for f in forks if f[0] == fid]
        lat = [obs[(fid, s)][1][fid] for s in seeds]
        reps = [(s, r) for s in seeds for r in kv[(fid, s)]["replicas"]]
        for s, r in reps:
            kv_rows.append({"family": fid, "seed": s, **r,
                            "peak_used_fraction": round(r["peak_used_blocks"] / r["total_blocks"], 5)})
        totals = {r["total_blocks"] for _, r in reps}
        assert len(totals) == 1, (fid, "replicas differ in KV blocks", totals)
        total = totals.pop()
        peak = max(r["peak_used_blocks"] for _, r in reps)
        pre = [sum(r["preemptions"] for r in kv[(fid, s)]["replicas"]) for s in seeds]
        ev = [sum(r["cached_evictions"] for r in kv[(fid, s)]["replicas"]) for s in seeds]
        hit = [kv[(fid, s)]["cache_hit_rate"] for s in seeds]
        share = [place[(fid, s)]["busiest_share"] for s in seeds]
        nrep = [place[(fid, s)]["replicas_used"] for s in seeds]
        row = {"family": fid, "bucket": bucket[fid],
               "child_sessions": sum(len(forks[f]) for f in fk), "forks": len(fk),
               "widest_fork": max((len(forks[f]) for f in fk), default=0),
               "root_median_s": round(med(lat), 3), "root_min_s": round(min(lat), 3),
               "root_max_s": round(max(lat), 3)}
        if nocache:
            row["nocache_optimal_s"] = nocache[fid]
            row["vs_nocache_optimal_pct"] = round(100 * (row["root_median_s"] / nocache[fid] - 1), 3)
        row.update({
               "cache_hit_rate_median": round(med(hit), 4) if all(h is not None for h in hit) else "",
               "replicas_used_median": med(nrep), "busiest_replica_request_share_median": round(med(share), 4),
               "kv_total_blocks": total, "kv_peak_used_blocks": peak,
               "kv_peak_used_fraction": round(peak / total, 5), "kv_full": peak / total >= FULL_FRACTION,
               "preemptions_max": max(pre), "cached_evictions_max": max(ev),
               "seeds_with_cached_evictions": sum(e > 0 for e in ev)})
        fam_rows.append(row)
    for name, rows in (("root_e2e.csv", fam_rows), ("forks.csv", fork_rows), ("kv.csv", kv_rows)):
        with open(a.out / name, "w", newline="") as fh:
            w = csv.DictWriter(fh, rows[0].keys()); w.writeheader(); w.writerows(rows)
    flagged = lambda pred: sorted(r["family"] for r in fam_rows if pred(r))
    by_bucket = {}
    for b in order:
        rs = [r for r in fam_rows if r["bucket"] == b]
        if not rs: continue
        by_bucket[b] = {"families": len(rs),
                        "median_root_s": round(med(r["root_median_s"] for r in rs), 3),
                        "median_cache_hit_rate": round(med(r["cache_hit_rate_median"] for r in rs), 4),
                        "max_kv_peak_used_fraction": max(r["kv_peak_used_fraction"] for r in rs)}
        if nocache:
            vs = [r["vs_nocache_optimal_pct"] for r in rs]
            by_bucket[b].update(median_vs_nocache_optimal_pct=round(med(vs), 3),
                                max_vs_nocache_optimal_pct=round(max(vs), 3))
    summary = {**setup, "families": len(fam_rows), "forks": len(fork_rows), "seeds": seeds, "gpus": oi.GPUS,
               "families_dropped_over_max_model_len": dropped,
               "kv_total_blocks": fam_rows[0]["kv_total_blocks"],
               "max_kv_peak_used_fraction": max(r["kv_peak_used_fraction"] for r in fam_rows),
               "families_kv_full": flagged(lambda r: r["kv_full"]),
               "families_with_preemptions": flagged(lambda r: r["preemptions_max"] > 0),
               "families_with_cached_evictions": flagged(lambda r: r["cached_evictions_max"] > 0),
               "max_root_latency_spread_s": round(max(r["root_max_s"] - r["root_min_s"] for r in fam_rows), 3),
               "by_bucket": by_bucket}
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
