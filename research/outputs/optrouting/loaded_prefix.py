#!/usr/bin/env python3
"""Loaded routing comparison with prefix caching on: families arrive as a Poisson stream onto one
8-replica cluster (GPT-OSS-120B mxfp4, B200, TP1), so families share replicas and KV caches.

For each (router, arrival rate) this runs one BLIS semi-closed replay of the same arrival-ordered
family stream and reports, per family, root end-to-end latency and root slowdown = loaded latency /
isolated latency, plus per-replica KV
figures: cache hit rate, peak blocks in use, preemptions, and evictions of cached prefix blocks
(BLIS_RESEARCH_KV_REPORT, see prefix_isolated.py).

The stream is --copies passes over the families file, shuffled with --order-seed; copy k of a
family gets id "<id>#c<k>" (its own token space, like every family). Every router and rate replays
the same order.

--families is a weka-dag JSONL file, optionally zstd-compressed: for the lengthened traces,
data-prefix/traces/<dataset>.jsonl.zst. --isolated is the matching prefix_isolated.py
root_e2e.csv, e.g. data-prefix/root_e2e.csv.

Usage: loaded_prefix.py --dataset commit0|oolong --families FILE --isolated ROOT_E2E.csv --work DIR
         --rates R [R ...] --router NAME=CONFIG|default [NAME=nocache:CONFIG ...] [--copies N] [--jobs N]
Writes WORK/runs/<router>-r<rate>/ and WORK/{families.csv,summary.csv}. Rerunning resumes.
"""
import argparse, concurrent.futures as cf, csv, json, os, pathlib, random, re, shutil, statistics as st, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # python -I leaves the script dir off sys.path
import optimal_isolated as oi
import prefix_isolated as pi


def stream(families, copies, seed, path):
    text = (subprocess.run(["zstd", "-dc", str(families)], capture_output=True, text=True, check=True).stdout
            if families.suffix == ".zst" else families.read_text())
    lines = [l for l in text.splitlines() if l.strip()]
    out = []
    for k in range(copies):
        for l in lines:
            fam = json.loads(l)
            if copies > 1:
                fam["id"] = f"{fam['id']}#c{k}"
            out.append(json.dumps(fam, separators=(",", ":")))
    random.Random(seed).shuffle(out)
    path.write_text("\n".join(out) + "\n")
    return len(out)


def run_one(work, name, cfg, cache, rate):
    out = work / "runs" / f"{name}-r{rate:g}"
    if (out / "result.json").exists():
        return out
    c = oi.template()
    c["serving"].pop("router", None)
    if cfg != "default":
        c["serving"]["router"] = {"endpoint_picker_config": str(cfg)}
    assert c["serving"]["engine"]["enable_prefix_caching"] is False, "template changed; check the serving block"
    c["serving"]["engine"]["enable_prefix_caching"] = cache
    c["trace"] = {"format": "weka-dag", "path": str(work / "stream.jsonl")}
    c["serving"]["cluster"]["replicas"] = oi.GPUS
    c["run"]["seed"] = 42
    c["run"]["arrivals"] = {"mode": "poisson", "rate_per_s": rate, "seed": 42}
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out, ignore_errors=True)
    cfg_path = out.parent / f"{out.name}.config.json"
    cfg_path.write_text(json.dumps(dict(c, output=str(out)), indent=1))
    with open(out.parent / f"{out.name}.log", "w") as fh:
        subprocess.run([str(oi.RUNNER), "run", str(cfg_path)], check=True, stdout=fh, stderr=fh)
    (out / "blis").unlink(missing_ok=True)
    wl = json.loads((out / "workload.json").read_text())
    assert wl["complete"] and wl["accounting_match"] and wl["states"]["failed"] == 0, out
    rows = [dict(zip(("instance", "total_blocks", "peak_used_blocks", "preemptions", "cached_evictions"),
                     (m[0], *map(int, m[1:])))) for m in pi.KV_LINE.findall((out / "run.log").read_text())]
    assert len(rows) == oi.GPUS, (out, "KV report missing")
    m = json.loads((out / "metrics.json").read_text())
    fams = sorted(wl["families"], key=lambda f: f["birth_us"])
    res = {"families": [{"id": f["trace_id"], "birth_s": f["birth_us"] / 1e6, "latency_s": f["makespan_us"] / 1e6}
                        for f in fams],
           "replicas": rows, "cache_hit_rate": m.get("cache_hit_rate"), "preemption_count": m.get("preemption_count"),
           "end_s": wl["end_us"] / 1e6}
    (out / "result.json").write_text(json.dumps(res, indent=1))
    for big in ("workload.json", "metrics.json"):  # tens to hundreds of MB each; result.json keeps what's used
        (out / big).unlink(missing_ok=True)
    return out


def summarize(work, runs, iso, trim):
    fam_rows, sum_rows = [], []
    for (name, rate), out in sorted(runs.items()):
        r = json.loads((out / "result.json").read_text())
        fs = r["families"]
        n = len(fs)
        for i, f in enumerate(fs):
            base = iso[re.sub(r"#c\d+$", "", f["id"])]
            fam_rows.append({"router": name, "rate": rate, "family": f["id"], "arrival_rank": i,
                             "birth_s": round(f["birth_s"], 3), "latency_s": round(f["latency_s"], 3),
                             "isolated_s": base, "slowdown": round(f["latency_s"] / base, 4)})
        mid = [f for i, f in enumerate(fs) if trim * n <= i < (1 - trim) * n]
        sd = sorted(f["latency_s"] / iso[re.sub(r"#c\d+$", "", f["id"])] for f in mid)
        reps = r["replicas"]
        sum_rows.append({
            "router": name, "rate_per_s": rate, "families": n, "measured_families": len(sd),
            "mean_slowdown": round(st.mean(sd), 3), "median_slowdown": round(st.median(sd), 3),
            "p90_slowdown": round(sd[int(0.9 * (len(sd) - 1))], 3), "max_slowdown": round(sd[-1], 3),
            "mean_root_latency_s": round(st.mean(f["latency_s"] for f in mid), 2),
            "cache_hit_rate": round(r["cache_hit_rate"], 4) if r["cache_hit_rate"] is not None else "",
            "cached_evictions": sum(x["cached_evictions"] for x in reps),
            "preemptions": sum(x["preemptions"] for x in reps),
            "peak_kv_fraction_max": round(max(x["peak_used_blocks"] / x["total_blocks"] for x in reps), 4),
            "peak_kv_fraction_min": round(min(x["peak_used_blocks"] / x["total_blocks"] for x in reps), 4),
            "kv_total_blocks_per_replica": reps[0]["total_blocks"], "makespan_s": round(r["end_s"], 1)})
    for fname, rows in (("families.csv", fam_rows), ("summary.csv", sum_rows)):
        with open(work / fname, "w", newline="") as fh:
            w = csv.DictWriter(fh, rows[0].keys()); w.writeheader(); w.writerows(rows)
    return sum_rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", choices=sorted(oi.DATASETS), required=True)
    ap.add_argument("--families", type=pathlib.Path, required=True)
    ap.add_argument("--isolated", type=pathlib.Path, required=True, help="root_e2e.csv from prefix_isolated.py")
    ap.add_argument("--work", type=pathlib.Path, required=True)
    ap.add_argument("--rates", type=float, nargs="+", required=True, help="family arrivals per second")
    ap.add_argument("--router", action="append", required=True, metavar="NAME=[nocache:]CONFIG|default")
    ap.add_argument("--copies", type=int, default=1)
    ap.add_argument("--order-seed", type=int, default=7)
    ap.add_argument("--trim", type=float, default=0.1, help="drop this share of the earliest and latest "
                    "arrivals from the summary (warm-up and drain)")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    oi.DS = oi.DATASETS[a.dataset]
    a.work = a.work.resolve()
    for v in ("BLIS_CATALOG", "BLIS_REGISTRY"):
        if not os.environ.get(v): sys.exit(f"{v} is not set")
    os.environ["BLIS_RESEARCH_KV_REPORT"] = "1"
    (a.work / "gotmp").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("GOTMPDIR", str(a.work / "gotmp"))
    if not (a.work / "stream.jsonl").exists():
        oi.log(f"{stream(a.families, a.copies, a.order_seed, a.work / 'stream.jsonl')} families in the stream")
    iso = {r["family"]: float(r["root_median_s"]) for r in csv.DictReader(open(a.isolated))}
    todo = []
    for spec in a.router:
        name, cfg = spec.split("=", 1)
        cache = not cfg.startswith("nocache:")
        cfg = cfg.removeprefix("nocache:")
        cfg = cfg if cfg == "default" else pathlib.Path(cfg).resolve()
        todo += [(name, cfg, cache, r) for r in a.rates]
    runs = {}
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        futs = {ex.submit(run_one, a.work, *t): t for t in todo}
        for fut in cf.as_completed(futs):
            t = futs[fut]; runs[(t[0], t[3])] = fut.result(); oi.log(f"{t[0]} rate {t[3]:g} done")
    for row in summarize(a.work, runs, iso, a.trim):
        print(json.dumps(row))


if __name__ == "__main__":
    main()
