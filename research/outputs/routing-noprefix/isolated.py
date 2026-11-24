#!/usr/bin/env python3
"""Per-request isolated timing for the remaining-time size weights (ROUTING_EXPERIMENT_NOPREFIX.md,
Preliminary 5).

One run of all 189 commit0 + Oolong families under JSQ, each alone on the 8 replicas (fixed arrivals
12000 s apart, as in optrouting's vacuum runs). Writes WORK/request_times.json:
    {family: {"T": optimal_s, "M": isolated JSQ root makespan (s),
              "req": {req_id: [start_s, e2e_s]}}}   (start relative to the family's birth)
and checks M against optrouting's recorded JSQ isolated latency (jsq_median_s).

    isolated.py [--prefix] [--work DIR]
--prefix: prefix caching on, the data-prefix lengthened traces and pc-prefix1-active1; M is checked
against data-prefix's root_median_s (per-family runs, empty cache). Families never share cache
content (each has its own system prompt), so a family's predecessors only leave stale cache.
"""
import csv, json, pathlib, sys, urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
args, sys.argv = sys.argv[1:], sys.argv[:1]
import experiment as e  # noqa: E402
oi = e.oi
prefix = "--prefix" in args
work = pathlib.Path(args[args.index("--work") + 1]).resolve() if "--work" in args else HERE / "work-commit0-oolong"
work.mkdir(parents=True, exist_ok=True)
if prefix:
    e.PREFIX[0] = True
    e.BASE.update(name="pc11", config=e.REPO / "research/configs/routers/pc-prefix1-active1.yaml")
e.load_families(work, ["commit0", "oolong"])
out = work / f"isolated-{e.BASE['name']}-s42"
if not (out / "workload.json").exists():
    c = oi.template()
    c["trace"] = {"format": "weka-dag", "path": str(work / "families.jsonl")}
    c["serving"]["router"]["endpoint_picker_config"] = str(e.BASE["config"])
    assert c["serving"]["engine"]["enable_prefix_caching"] is False
    c["serving"]["engine"]["enable_prefix_caching"] = prefix
    c["serving"]["cluster"]["replicas"] = e.GPUS
    c["run"]["seed"] = 42
    c["run"]["arrivals"] = {"mode": "fixed", "interval_s": oi.FAMILY_SPACING_S, "seed": 42}
    oi.run_blis(c, out)
wl = json.loads((out / "workload.json").read_text())
assert wl["complete"] and wl["accounting_match"] and wl["states"]["failed"] == 0
birth = {f["trace_id"]: f["birth_us"] / 1e6 for f in wl["families"]}
times = {f["trace_id"]: {"T": e.OPT[f["trace_id"]], "M": f["makespan_us"] / 1e6, "req": {}} for f in wl["families"]}
for r in json.loads((out / "metrics.json").read_text())["requests"]:
    fam, rid = r["requestID"].rsplit("/", 1)
    fam = urllib.parse.unquote(fam)
    times[fam]["req"][rid] = [r["arrived_at"] - birth[fam], r["e2e_ms"] / 1e3]
assert set(times) == set(e.OPT)

jsq_iso = {}
for ds in ("commit0", "oolong"):
    if prefix:
        jsq_iso.update(e.OPT)  # data-prefix root_median_s under pc-prefix1-active1
        break
    for row in csv.DictReader((oi.DATASETS[ds]["out"] / "root_e2e.csv").open()):
        jsq_iso[row["family"]] = float(row["jsq_median_s"])
dev = sorted(abs(times[k]["M"] / jsq_iso[k] - 1) for k in times)
print(f"{len(times)} families, {sum(len(v['req']) for v in times.values())} requests; isolated makespan vs "
      f"{'data-prefix isolated (pc-prefix1-active1)' if prefix else 'optrouting JSQ isolated'}: median |dev| {100 * dev[len(dev) // 2]:.2f}%, max {100 * dev[-1]:.2f}%")
late = [(k, rid) for k, v in times.items() for rid, (s, d) in v["req"].items() if s > v["M"] + 1e-6]
print(f"requests starting after their family's root makespan: {len(late)}")
(work / "request_times.json").write_text(json.dumps(times))
