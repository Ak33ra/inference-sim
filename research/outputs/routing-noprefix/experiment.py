#!/usr/bin/env python3
"""Loaded routing experiment without prefix caching (setup: ROUTING_EXPERIMENT_NOPREFIX.md).

All 164 commit0 families, once each, on 8 GPT-OSS-120B B200 replicas, with Poisson root arrivals in
a seeded shuffled order. Metric: per-family root slowdown = loaded root end-to-end latency / optimal
isolated root latency (research/outputs/optrouting/data/root_e2e.csv), trimmed of warmup/drain
arrivals, summarized as median / mean / p99 over all seeds pooled.

    experiment.py calibrate [--targets 2.0 1.5]       # find the JSQ rate for each mean-slowdown target
    experiment.py run --router NAME=ROUTER.yaml --rate R  # one router at one rate, all seeds
    experiment.py --datasets commit0,oolong run ...      # mix optrouting datasets (own work/data dirs)
    experiment.py run ... --short-frac 0.5 [--tag-classes] [--reserve 2]
        # S = shortest 50% of families by optimum, L = the rest; S/L statistics. --tag-classes sends
        # each family's class as its requests' objective (DAG slo_class); --reserve N labels
        # instance_0..N-1 research.blis/tier=reserved (BLIS_RESEARCH_INSTANCE_LABELS).
    experiment.py run ... --tiers 0.2,0.5 [--tag-classes]
        # three classes: P1 = shortest 20%, P2 = next 30%, P3 = the rest. --tag-classes sends them
        # and labels instance_0-1 p1 (P1 only) and instance_2-3 p12 (P1 and P2); see TIER_LABELS.
    experiment.py run ... --tag-opt [--short-frac 0.4]
        # send each family's optimal isolated latency (s) as its objective (size-weight scorer);
        # --short-frac only adds S/L statistics.
    experiment.py --max-num-seqs 16 run ...              # cap per-replica concurrency (run name gets -seqs16)

BLIS_CATALOG and BLIS_REGISTRY must be set (source .inference-sim-env/activate). Runs are cached in
WORK/runs/<router>-r<rate>-s<seed>/; rerunning reuses finished runs.
"""
import argparse, concurrent.futures as cf, csv, json, math, pathlib, random, shutil, statistics
import os, subprocess, sys, urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "research/outputs/optrouting"))
import optimal_isolated as oi  # noqa: E402  (families, config template, runner)

OUT_DIR = [None]  # args.out, for per-run telemetry files
OPT = {}  # family id -> optimal isolated root latency (s), filled by load_families()
JSQ = REPO / "research/configs/routers/jsq.yaml"
SEEDS = [42, 43, 44, 45, 46]
TRIM = 0.10  # fraction of arrivals dropped at each end (by arrival rank)
GPUS = 8
EPP_FLAGS = ["--endpoint-selector=llm-d.ai/inference-serving=true", "--endpoint-target-ports=8000",
             "--allow-experimental-plugins=true"]
MAX_SEQS = None  # --max-num-seqs: per-replica concurrency cap (None = the template's 1024)
# --prefix (research, ROUTING_EXPERIMENT_PREFIX.md): prefix caching on, the lengthened traces and
# isolated latencies of research/outputs/optrouting/data-prefix/, and pc-prefix1-active1 as the
# baseline router (calibration and comparisons) in place of JSQ.
PREFIX = [False]
# $ROUTING_PREFIX_DATA selects another prefix dataset laid out like data-prefix/ (traces/<dataset>.jsonl.zst,
# root_e2e.csv, oolong/root_e2e.csv), e.g. data-prefix-nosys/ (no system prompt); a work dir records it.
DEFAULT_DATA_PREFIX = REPO / "research/outputs/optrouting/data-prefix"
DATA_PREFIX = pathlib.Path(os.environ.get("ROUTING_PREFIX_DATA", DEFAULT_DATA_PREFIX)).resolve()
BASE = {"name": "jsq", "config": JSQ}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def rate_tag(rate):
    return f"{rate:.6g}"


def load_prefix_families(work, datasets):
    """--prefix: WORK/families.jsonl from the committed lengthened traces, and OPT = each family's
    isolated root latency with prefix caching on (root_median_s)."""
    lines, serving = [], None
    for name in datasets:
        text = subprocess.run(["zstd", "-dc", str(DATA_PREFIX / "traces" / f"{name}.jsonl.zst")],
                              capture_output=True, text=True, check=True).stdout
        lines += [l for l in text.splitlines() if l.strip()]
        sub = DATA_PREFIX if name == "commit0" else DATA_PREFIX / name
        rows = list(csv.DictReader((sub / "root_e2e.csv").open()))
        assert not set(OPT) & {r["family"] for r in rows}, ("family id in two datasets", name)
        OPT.update({r["family"]: float(r["root_median_s"]) for r in rows})
        oi.DS = oi.DATASETS[name]
        sv = {k: v for k, v in oi.template()["serving"].items() if k != "router"}
        assert serving in (None, sv), ("datasets differ in serving", name)
        serving = sv
    assert {json.loads(l)["id"] for l in lines} == set(OPT) and len(lines) == len(OPT)
    path = work / "families.jsonl"
    if path.exists():
        assert path.read_text().splitlines() == lines, "WORK holds a different family set; use a fresh --work"
    else:
        path.write_text("\n".join(lines) + "\n")
    oi.DS = oi.DATASETS[datasets[0]]
    log(f"{len(lines)} lengthened families from {', '.join(datasets)} (prefix caching on)")


def load_families(work, datasets):
    """WORK/families.jsonl: every family of the chosen optrouting datasets, with their optima in OPT."""
    setup = work / "setup.json"  # a work dir holds runs of one setup only
    want = {"prefix": PREFIX[0]}
    if PREFIX[0] and DATA_PREFIX != DEFAULT_DATA_PREFIX.resolve():
        want["prefix_data"] = str(DATA_PREFIX)
    if setup.exists():
        assert json.loads(setup.read_text()) == want, f"{work} was set up as {setup.read_text()}; use another --work"
    else:
        setup.write_text(json.dumps(want))
    if PREFIX[0]:
        return load_prefix_families(work, datasets)
    serving = None
    lines = []
    for name in datasets:
        oi.DS = oi.DATASETS[name]
        sub = work / "datasets" / name; sub.mkdir(parents=True, exist_ok=True)
        oi.build_families(sub)
        lines += (sub / "families.jsonl").read_text().splitlines()
        rows = list(csv.DictReader((oi.DS["out"] / "root_e2e.csv").open()))
        assert not set(OPT) & {r["family"] for r in rows}, ("family id in two datasets", name)
        OPT.update({r["family"]: float(r["optimal_s"]) for r in rows})
        sv = {k: v for k, v in oi.template()["serving"].items() if k != "router"}
        assert serving in (None, sv), ("datasets differ in serving", name)  # one cluster for the mix
        serving = sv
    assert {json.loads(l)["id"] for l in lines} == set(OPT) and len(lines) == len(OPT)
    path = work / "families.jsonl"
    if path.exists():
        assert path.read_text().splitlines() == lines, "WORK holds a different family set; use a fresh --work"
    else:
        path.write_text("\n".join(lines) + "\n")
    oi.DS = oi.DATASETS[datasets[0]]  # run_one's config template: the first dataset's
    log(f"{len(lines)} families from {', '.join(datasets)}")


def short_set(frac):
    """The shortest round(frac * N) families by optimal isolated latency (ties by id): class S."""
    order = sorted(OPT, key=lambda k: (OPT[k], k))
    return set(order[:round(frac * len(order))])


def tier_classes(f1, f2):
    """P1 = the shortest round(f1 N) families by optimum, P2 = up to round(f2 N), P3 = the rest."""
    order = sorted(OPT, key=lambda k: (OPT[k], k))
    n1, n2 = round(f1 * len(order)), round(f2 * len(order))
    assert 0 < n1 < n2 < len(order), (f1, f2)
    return {k: "P1" if i < n1 else "P2" if i < n2 else "P3" for i, k in enumerate(order)}


def tier_name(classes):
    n = [sum(c == x for c in classes.values()) for x in ("P1", "P2")]
    return f"tiers{n[0]}-{n[0] + n[1]}"


# Three-tier server labels: P2 may not use p1 servers, P3 may use neither p1 nor p12 servers.
TIER_LABELS = {**{f"instance_{i}": {"research.blis/tier": "p1"} for i in (0, 1)},
               **{f"instance_{i}": {"research.blis/tier": "p12"} for i in (2, 3)}}
TIER_ALLOWED = {"P1": None, "P2": {"p12", None}, "P3": {None}}  # tier label values each class may use


SIZE_MODES = ("remaining", "geo", "req", "tr2", "t2r", "crit", "slack", "critgeo", "crit-only")


def size_mode(v):
    """A SIZE_MODES name, or crit-<pct>-<factor>: size T if slack <= pct% of the family's isolated
    makespan, else factor * T (crit = crit-2-2). A "+fam" suffix appends the family fields the
    size-weight scorer's family-age options read: "size;f=<family index>;r=<remaining s>;t=<T s>"."""
    base = v.removesuffix("+fam")
    if base != v:
        size_mode(base)
        return v
    if v in SIZE_MODES:
        return v
    parts = v.split("-")
    try:
        ok = len(parts) == 3 and parts[0] == "crit" and float(parts[1]) >= 0 and float(parts[2]) > 0
    except ValueError:
        ok = False
    if not ok:
        raise argparse.ArgumentTypeError(f"{v!r}: want one of {', '.join(SIZE_MODES)} or crit-<pct>-<factor>")
    return v


def request_slack(work, times):
    """(family, req_id) -> slack in isolated seconds: how long the request can finish late without
    delaying its family, by the critical-path method on the parent_ids DAG with the isolated
    durations. A child's own delay after its last parent finishes (think time) is kept fixed."""
    parents = {}
    def walk(fam, calls):
        for c in calls:
            if "req_id" in c:
                parents[(fam, c["req_id"])] = c.get("parent_ids") or []
            walk(fam, c.get("requests") or [])
    for line in (work / "families.jsonl").read_text().splitlines():
        f = json.loads(line); walk(f["id"], f["requests"])
    out = {}
    for fam, v in times.items():
        req = {int(k): (st, d) for k, (st, d) in v["req"].items()}
        end = {r: st + d for r, (st, d) in req.items()}
        kids = {r: [] for r in req}
        gap = {}
        for r in req:
            ps = parents[(fam, r)]
            for p_ in ps:
                kids[p_].append(r)
            gap[r] = max(0.0, req[r][0] - max((end[p_] for p_ in ps), default=req[r][0]))
        latest_finish = {}
        for r in sorted(req, key=lambda r: (-req[r][0], -r)):  # children start after their parents
            latest_finish[r] = min((latest_finish[c] - req[c][1] - gap[c] for c in kids[r]), default=v["M"])
        out.update({(fam, r): max(0.0, latest_finish[r] - end[r]) for r in req})
    return out


def request_sizes(work, mode):
    """Per-request size in seconds (research, Preliminary 5), from WORK/request_times.json
    (isolated.py): remaining = the family's isolated time left when the request is issued, scaled
    to its optimum T; geo = sqrt(T * remaining); req = the request's own isolated duration;
    tr2 = (T * remaining^2)^(1/3) and t2r = (T^2 * remaining)^(1/3) (with alpha 3: q = 1/(T R^2), 1/(T^2 R));
    crit = T on the family's critical path (slack <= 2% of its makespan), else 2T; slack = T + the
    request's slack (request_slack), both scaled to T. crit-only applies the crit-2-3 slack
    threshold to every family with a common base size of one."""
    times = json.loads((work / "request_times.json").read_text())
    if mode == "crit-only":
        crit = (2.0, 3.0)
    elif mode in ("crit", "critgeo"):
        crit = (2.0, 2.0)
    elif mode.startswith("crit-"):
        crit = tuple(map(float, mode.split("-")[1:]))
    else:
        crit = None
    slack = request_slack(work, times) if crit or mode == "slack" else {}
    out = {}
    for fam, v in times.items():
        k = v["T"] / v["M"]
        for rid, (start, dur) in v["req"].items():
            rem = max(v["M"] - start, dur, 0.01) * k
            if crit or mode == "slack":
                sl = slack[(fam, int(rid))]
                base = math.sqrt(v["T"] * rem) if mode == "critgeo" else v["T"]  # critgeo: crit on sqrt(T R)
                if mode == "crit-only":
                    base = 1.0
                out[(fam, int(rid))] = ((base if sl <= crit[0] / 100 * v["M"] else crit[1] * base) if crit
                                        else v["T"] + sl * k)
                continue
            out[(fam, int(rid))] = {"remaining": rem, "geo": math.sqrt(v["T"] * rem), "req": max(dur, 0.01),
                                    "tr2": (v["T"] * rem * rem) ** (1 / 3), "t2r": (v["T"] * v["T"] * rem) ** (1 / 3)}[mode]
    return out


def family_tags(work, mode):
    """mode + "+fam": the objective string with the family fields (see size_mode)."""
    base = mode.removesuffix("+fam")
    sizes, rem = request_sizes(work, base), request_sizes(work, "remaining")
    times = json.loads((work / "request_times.json").read_text())
    index = {json.loads(l)["id"]: i for i, l in enumerate((work / "families.jsonl").read_text().splitlines())}
    return {k: f"{v:.4f};f={index[k[0]]};r={rem[k]:.4f};t={times[k[0]]['T']:.4f}" for k, v in sizes.items()}


def tag_calls(calls, fam, sizes):
    for c in calls:
        if "req_id" in c:
            v = sizes[(fam, c["req_id"])]
            c["slo_class"] = v if isinstance(v, str) else f"{v:.4f}"
        tag_calls(c.get("requests") or [], fam, sizes)


def families(work, seed, short=None, classes=None, opt=False, size=None):
    """WORK/families-s<seed>.jsonl: the families in a seed-shuffled order. With short (a set of
    family ids), WORK/families-s<seed>-short<n>.jsonl: the same order, each family tagged with
    slo_class S or L. With classes (family -> class), WORK/families-s<seed>-<tier_name>.jsonl."""
    path = work / f"families-s{seed}.jsonl"
    if short is not None:
        path = work / f"families-s{seed}-short{len(short)}.jsonl"
        classes = {k: "S" if k in short else "L" for k in OPT}
    elif classes is not None:
        path = work / f"families-s{seed}-{tier_name(classes)}.jsonl"
    elif opt:  # research: the family's optimal isolated latency (s) as its objective
        path = work / f"families-s{seed}-opt.jsonl"
        classes = {k: f"{OPT[k]:.4f}" for k in OPT}
    if size is not None:  # per-request sizes, with the family's base size as the fallback
        size_mode(size)
        path = work / f"families-s{seed}-size-{size}.jsonl"
        if size.removesuffix("+fam") == "crit-only":
            classes = dict.fromkeys(OPT, "1.0000")
        else:
            classes = {k: f"{v:.4f}" for k, v in OPT.items()}
    if not path.exists():  # called once per seed from main(), before any parallel run
        lines = (work / "families.jsonl").read_text().splitlines()
        random.Random(seed).shuffle(lines)
        sizes = None
        if size is not None:
            sizes = family_tags(work, size) if size.endswith("+fam") else request_sizes(work, size)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")  # concurrent writers of one file: identical content
        with tmp.open("w") as fh:
            for line in lines:
                if classes is not None:
                    family = json.loads(line)
                    if sizes is not None:
                        tag_calls(family["requests"], family["id"], sizes)
                    family["slo_class"] = classes[family["id"]]
                    json.dump(family, fh, separators=(",", ":"))
                else:
                    fh.write(line)
                fh.write("\n")
        tmp.replace(path)
    return path


def reserve_labels(n):
    return {f"instance_{i}": {"research.blis/tier": "reserved"} for i in range(n)}


def run_one(work, router, router_cfg, rate, seed, tag=None, reserve=0, tiers=None, opt=False, size=None):
    """One loaded run; returns the per-family rows (arrival order) and caches the workload. tag:
    the S family set to send as slo_class, or None; reserve: servers labelled reserved; tiers:
    a three-tier class map to send as slo_class, with TIER_LABELS on the servers."""
    out = work / "runs" / f"{router}-r{rate_tag(rate)}-s{seed}"
    wl_path = out / "workload.json"
    variant = {"router_config": str(router_cfg), "tagged_short": None if tag is None else sorted(tag),
               "reserve": reserve}
    labels = reserve_labels(reserve) if reserve else None
    if tiers is not None:
        assert tag is None and not reserve
        variant = {"router_config": str(router_cfg), "tagged_classes": tiers, "labels": TIER_LABELS}
        labels = TIER_LABELS
    if opt:
        assert tag is None and tiers is None and not reserve
        variant = {"router_config": str(router_cfg), "tagged_opt": True}
    if size is not None:
        assert tag is None and tiers is None and not reserve and not opt
        variant = {"router_config": str(router_cfg), "tagged_size": size}
    vpath = out.parent / f"{out.name}.variant.json"
    if wl_path.exists():  # a cached run must be the same variant (legacy runs: plain JSQ only)
        old = json.loads(vpath.read_text()) if vpath.exists() else {
            "router_config": str(JSQ), "tagged_short": None, "reserve": 0}
        assert old == variant, f"{out} was run as a different variant; rename the router"
    if not wl_path.exists():
        c = oi.template()
        c["trace"] = {"format": "weka-dag", "path": str(families(work, seed, tag, tiers, opt, size))}
        c["serving"]["router"]["endpoint_picker_config"] = str(router_cfg)
        if tag is not None or tiers is not None or opt or size is not None:  # header-profile-handler is an Alpha plugin; flags = BLIS's defaults + opt-in
            c["serving"]["router"]["epp_flags"] = EPP_FLAGS
        c["serving"]["cluster"]["replicas"] = GPUS
        assert c["serving"]["engine"]["enable_prefix_caching"] is False
        c["serving"]["engine"]["enable_prefix_caching"] = PREFIX[0]
        if MAX_SEQS is not None:
            c["serving"]["engine"]["max_num_seqs"] = MAX_SEQS
        c["run"]["seed"] = seed
        c["run"]["arrivals"] = {"mode": "poisson", "rate_per_s": rate, "seed": seed}
        shutil.rmtree(out, ignore_errors=True); out.parent.mkdir(parents=True, exist_ok=True)
        cfg_path = out.parent / f"{out.name}.config.json"
        cfg_path.write_text(json.dumps(dict(c, output=str(out)), indent=1))
        env = dict(os.environ)
        env.pop("BLIS_RESEARCH_INSTANCE_LABELS", None)
        if labels:
            env["BLIS_RESEARCH_INSTANCE_LABELS"] = json.dumps(labels)
        with open(out.parent / f"{out.name}.log", "w") as fh:
            subprocess.run([str(oi.RUNNER), "run", str(cfg_path)], check=True, stdout=fh, stderr=fh, env=env)
        vpath.write_text(json.dumps(variant, indent=1))
        (out / "blis").unlink(missing_ok=True)
        log(f"run {out.name} done")
    wl = json.loads(wl_path.read_text())
    assert wl["complete"] and wl["accounting_match"] and wl["states"]["failed"] == 0, out
    opt = OPT
    fams = sorted(wl["families"], key=lambda f: (f["birth_us"], f["trace_id"]))
    assert len(fams) == len(opt) and {f["trace_id"] for f in fams} == set(opt), out
    cut = math.floor(TRIM * len(fams))
    servers = {}  # family -> {instance: requests}
    for r in json.loads((out / "metrics.json").read_text())["requests"]:
        fam = urllib.parse.unquote(r["requestID"].rsplit("/", 1)[0])
        d = servers.setdefault(fam, {}); d[r["handled_by"]] = d.get(r["handled_by"], 0) + 1
    assert set(servers) == set(opt), out
    return [{"family": f["trace_id"], "seed": seed, "rank": i, "kept": cut <= i < len(fams) - cut,
             "arrival_s": f["birth_us"] / 1e6, "e2e_s": f["makespan_us"] / 1e6,
             "optimal_s": opt[f["trace_id"]], "slowdown": f["makespan_us"] / 1e6 / opt[f["trace_id"]],
             "servers": json.dumps(servers[f["trace_id"]], sort_keys=True)}
            for i, f in enumerate(fams)]


def activity(work, router, rate, seed, rows, reserved, series_path, groups=None):
    """Active requests per server over time: a request is active on its server from arrival to
    completion (routing is instantaneous). Time averages and peaks over the trimmed window (first
    to last kept family arrival); series_path gets the count per server at every whole second."""
    out = work / "runs" / f"{router}-r{rate_tag(rate)}-s{seed}"
    reqs = json.loads((out / "metrics.json").read_text())["requests"]
    cls = {r["family"]: r.get("class") for r in rows}
    kept = [r["arrival_s"] for r in rows if r["kept"]]
    t0, t1 = min(kept), max(kept)
    servers = sorted({r["handled_by"] for r in reqs}, key=lambda i: int(i.split("_")[1]))
    events = []  # (time, server, class, +1/-1)
    for r in reqs:
        c = cls[urllib.parse.unquote(r["requestID"].rsplit("/", 1)[0])]
        a = r["arrived_at"]; events += [(a, r["handled_by"], c, 1), (a + r["e2e_ms"] / 1e3, r["handled_by"], c, -1)]
    events.sort(key=lambda e: (e[0], e[3]))  # completions before arrivals at the same instant
    keys = [(i, c) for i in servers for c in sorted({c for _, _, c, _ in events}, key=str)]
    cur = {k: 0 for k in keys}; area = {k: 0.0 for k in keys}; peak = {i: 0 for i in servers}
    t_prev, sample, lines = 0.0, 0, ["t_s," + ",".join(servers)]
    for t, i, c, d in events:
        while sample <= t:  # whole-second samples of the state before this event
            lines.append(f"{sample}," + ",".join(str(sum(n for (j, _), n in cur.items() if j == i_))
                                                 for i_ in servers))
            sample += 1
        lo, hi = max(t_prev, t0), min(t, t1)
        if hi > lo:
            for k in keys: area[k] += cur[k] * (hi - lo)
        t_prev = t
        cur[(i, c)] += d
        if t0 <= t <= t1:
            peak[i] = max(peak[i], sum(n for (j, _), n in cur.items() if j == i))
    series_path.write_text("\n".join(lines) + "\n")
    span = t1 - t0
    mean = {i: sum(area[(j, c)] for (j, c) in keys if j == i) / span for i in servers}
    by_cls = {str(c): {i: area[(i, c)] / span for i in servers} for c in {c for _, c in keys}}
    grp = lambda d, res: statistics.fmean([v for i, v in d.items() if (i in reserved) == res])
    return {"window_s": [t0, t1], "mean_active": mean, "peak_active": peak,
            "mean_active_by_class": by_cls,
            "reserved_mean": grp(mean, True) if reserved else None, "unreserved_mean": grp(mean, False),
            **({"group_mean": {g: statistics.fmean(mean[i] for i in ids) for g, ids in groups.items()}}
               if groups else {})}


def stats(values):
    v = sorted(values)
    return {"n": len(v), "median": statistics.median(v), "mean": statistics.fmean(v),
            "p99": statistics.quantiles(v, n=100, method="inclusive")[98], "max": v[-1]}


def evaluate(work, router, router_cfg, rate, seeds, jobs, short=None, tag=False, reserve=0, tiers=None, opt=False,
             size=None):
    with cf.ThreadPoolExecutor(jobs) as ex:
        per_seed = list(ex.map(lambda s: run_one(work, router, router_cfg, rate, s,
                                                 short if tag else None, reserve,
                                                 tiers if tag else None, opt, size), seeds))
    rows = [r for rs in per_seed for r in rs]
    kept = [r["slowdown"] for r in rows if r["kept"]]
    extra = {}
    if short is not None:
        for r in rows:
            r["class"] = "S" if r["family"] in short else "L"
        reserved = set(reserve_labels(reserve))
        extra = {"short_frac_families": len(short), "tagged": tag, "reserve": reserve,
                 "short_cutoff_s": max(OPT[k] for k in short),
                 "by_class": {c: stats([r["slowdown"] for r in rows if r["kept"] and r["class"] == c])
                              for c in ("S", "L")},
                 "requests_by_class_and_server": {c: {i: sum(json.loads(r["servers"]).get(i, 0)
                                                           for r in rows if r["class"] == c)
                                                      for i in sorted({i for r in rows for i in json.loads(r["servers"])})}
                                                  for c in ("S", "L")},
                 "L_requests_on_reserved": sum(n for r in rows if r["class"] == "L"
                                               for i, n in json.loads(r["servers"]).items() if i in reserved)}
    groups = None
    if tiers is not None:
        for r in rows:
            r["class"] = tiers[r["family"]]
        tier_of = {i: l["research.blis/tier"] for i, l in TIER_LABELS.items()}
        names = sorted({i for r in rows for i in json.loads(r["servers"])}, key=lambda i: int(i.split("_")[1]))
        groups = {"p1": [i for i in names if tier_of.get(i) == "p1"],
                  "p12": [i for i in names if tier_of.get(i) == "p12"],
                  "all": [i for i in names if i not in tier_of]}
        extra = {"tiers": {c: sum(v == c for v in tiers.values()) for c in ("P1", "P2", "P3")},
                 "tagged": tag,
                 "cutoff_s": {c: max(OPT[k] for k, v in tiers.items() if v == c) for c in ("P1", "P2")},
                 "by_class": {c: stats([r["slowdown"] for r in rows if r["kept"] and r["class"] == c])
                              for c in ("P1", "P2", "P3")},
                 "requests_by_class_and_server": {c: {i: sum(json.loads(r["servers"]).get(i, 0)
                                                           for r in rows if r["class"] == c) for i in names}
                                                  for c in ("P1", "P2", "P3")},
                 "violations": sum(n for r in rows if TIER_ALLOWED[r["class"]] is not None
                                   for i, n in json.loads(r["servers"]).items()
                                   if tier_of.get(i) not in TIER_ALLOWED[r["class"]])}
    for s, rs in zip(seeds, per_seed):
        series = OUT_DIR[0] / "runs" / f"{router}-r{rate_tag(rate)}" / f"active-s{s}.csv"
        series.parent.mkdir(parents=True, exist_ok=True)
        extra.setdefault("activity", {})[s] = activity(work, router, rate, s, rs,
                                                        set(reserve_labels(reserve)), series, groups)
    return rows, {"router": router, "router_config": str(router_cfg), "rate_per_s": rate,
                  "seeds": seeds, "trim_each_end": TRIM, "pooled": stats(kept),
                  "per_seed": {s: stats([r["slowdown"] for r in rs if r["kept"]])
                               for s, rs in zip(seeds, per_seed)}, **extra}


def calibrate(args, work):
    """Bisect log(rate) under the baseline router (JSQ; pc-prefix1-active1 with --prefix) until the pooled trimmed mean slowdown hits each target."""
    seen = {}
    def mean_at(rate):
        if rate not in seen:
            seen[rate] = evaluate(work, BASE["name"], BASE["config"], rate, args.seeds, args.jobs)[1]
            log(f"{BASE['name']} rate {rate_tag(rate)}/s: mean slowdown {seen[rate]['pooled']['mean']:.4f}")
        return seen[rate]["pooled"]["mean"]
    grid = [float(rate_tag(args.lo * (args.hi / args.lo) ** (i / (args.grid - 1)))) for i in range(args.grid)]
    with cf.ThreadPoolExecutor(len(grid)) as ex:  # each point already runs its seeds in parallel
        list(ex.map(mean_at, grid))
    result = {}
    def solve(target):
        below = [r for r in grid if seen[r]["pooled"]["mean"] < target]
        above = [r for r in grid if seen[r]["pooled"]["mean"] >= target]
        assert below and above, f"target {target} not bracketed by [{args.lo}, {args.hi}]"
        lo, hi = max(below), min(above)
        while hi / lo > 1 + args.rtol:
            mid = float(rate_tag(math.sqrt(lo * hi)))
            lo, hi = (mid, hi) if mean_at(mid) < target else (lo, mid)
        best = min((lo, hi), key=lambda r: abs(seen[r]["pooled"]["mean"] - target))
        result[str(target)] = {"rate_per_s": best, "bracket": [lo, hi], **seen[best]}
    with cf.ThreadPoolExecutor(len(args.targets)) as ex:
        list(ex.map(solve, args.targets))
    out = {"targets": result, "points": [seen[r] for r in sorted(seen)]}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "calibration.json").write_text(json.dumps(out, indent=1))
    for t in args.targets:
        r = result[str(t)]
        log(f"target {t}: rate {rate_tag(r['rate_per_s'])}/s, pooled {json.dumps(r['pooled'])}")


def run(args, work):
    name, cfg = args.router.split("=", 1)
    cfg = pathlib.Path(cfg).resolve()
    if MAX_SEQS is not None:
        name = f"{name}-seqs{MAX_SEQS}"  # own cache and output directories per cap
    short = short_set(args.short_frac) if args.short_frac is not None else None
    tiers = tier_classes(*args.tiers) if args.tiers else None
    if short is not None and tiers is not None:
        sys.exit("give --short-frac or --tiers, not both")
    if (args.tag_classes and short is None and tiers is None) or (args.reserve and short is None):
        sys.exit("--tag-classes needs --short-frac or --tiers; --reserve needs --short-frac")
    if (args.tag_opt or args.tag_size) and (args.tag_classes or args.reserve or (args.tag_opt and args.tag_size)):
        sys.exit("--tag-opt / --tag-size send sizes as the objective; they exclude each other, --tag-classes and --reserve")
    rows, summary = evaluate(work, name, cfg, args.rate, args.seeds, args.jobs, short,
                             args.tag_classes, args.reserve, tiers, args.tag_opt, args.tag_size)
    d = args.out / "runs" / f"{name}-r{rate_tag(args.rate)}"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "families.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    (d / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary["pooled"]))
    for k in ("short_cutoff_s", "cutoff_s", "tiers", "by_class", "L_requests_on_reserved", "violations", "activity"):
        if k in summary:
            print(k, json.dumps(summary[k]))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--datasets", default="commit0", type=lambda v: v.split(","),
                   help=f"comma-separated optrouting datasets to mix, from {sorted(oi.DATASETS)}; "
                        "their serving setups must match")
    p.add_argument("--work", type=pathlib.Path, help="default: work/ for commit0, else work-<datasets>/")
    p.add_argument("--out", type=pathlib.Path, help="default: data/ for commit0, else data-<datasets>/")
    p.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    p.add_argument("--jobs", type=int, default=len(SEEDS), help="parallel runs per rate point")
    p.add_argument("--prefix", action="store_true",
                   help="prefix caching on, data-prefix traces and latencies, pc-prefix1-active1 baseline")
    p.add_argument("--max-num-seqs", type=int, help="per-replica max_num_seqs for `run` (default: template, 1024)")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrate")
    c.add_argument("--targets", type=float, nargs="+", default=[2.0, 1.5])
    c.add_argument("--lo", type=float, default=0.005); c.add_argument("--hi", type=float, default=0.64)
    c.add_argument("--grid", type=int, default=8)
    c.add_argument("--rtol", type=float, default=0.02, help="stop when the rate bracket is this tight")
    r = sub.add_parser("run")
    r.add_argument("--router", required=True, help="NAME=path/to/endpoint-picker.yaml")
    r.add_argument("--rate", type=float, required=True, help="root families per second")
    r.add_argument("--short-frac", type=float, help="class S = this fraction of families, shortest by optimum")
    r.add_argument("--tag-classes", action="store_true", help="send each family's class as its objective")
    r.add_argument("--tag-opt", action="store_true",
                   help="send each family's optimal isolated latency (s) as its objective")
    r.add_argument("--tag-size", type=size_mode,
                   help="send each request's size (s) as its objective: remaining, geo or req (needs isolated.py)")
    r.add_argument("--reserve", type=int, default=0, help="label instance_0..N-1 reserved")
    r.add_argument("--tiers", type=lambda v: tuple(float(x) for x in v.split(",")),
                   help="F1,F2: P1 = shortest F1 of families, P2 = up to F2, P3 = the rest")
    args = p.parse_args()
    if isinstance(args.datasets, str): args.datasets = args.datasets.split(",")
    bad = set(args.datasets) - set(oi.DATASETS)
    if bad or len(set(args.datasets)) != len(args.datasets): p.error(f"bad --datasets {args.datasets}")
    if args.prefix:
        PREFIX[0] = True
        os.environ["BLIS_RESEARCH_KV_REPORT"] = "1"  # per-replica KV line in run.log; stdout unchanged
        BASE.update(name="pc11", config=REPO / "research/configs/routers/pc-prefix1-active1.yaml")
    tag = "" if args.datasets == ["commit0"] else "-" + "-".join(args.datasets)
    tag = tag + ("-prefix" if args.prefix else "")
    work = (args.work or HERE / f"work{tag}").resolve(); work.mkdir(parents=True, exist_ok=True)
    args.out = (args.out or HERE / f"data{tag}").resolve()
    OUT_DIR[0] = args.out
    global MAX_SEQS
    MAX_SEQS = args.max_num_seqs
    assert MAX_SEQS is None or args.cmd == "run", "--max-num-seqs applies to run only"
    load_families(work, args.datasets)
    for s in args.seeds:
        families(work, s)
        if args.cmd == "run" and getattr(args, "tag_opt", False):
            families(work, s, opt=True)
        if args.cmd == "run" and getattr(args, "tag_size", None):
            families(work, s, size=args.tag_size)
        if args.cmd == "run" and args.tag_classes:
            if args.tiers:
                families(work, s, classes=tier_classes(*args.tiers))
            else:
                families(work, s, short_set(args.short_frac))
    (calibrate if args.cmd == "calibrate" else run)(args, work)


if __name__ == "__main__":
    main()
