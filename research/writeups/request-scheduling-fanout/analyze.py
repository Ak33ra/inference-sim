"""Verify and compare the request scheduling study offline.

Usage: python3 research/writeups/request-scheduling-fanout/analyze.py STUDY_DIR
Outputs are written to STUDY_DIR/analysis. No simulator is launched.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

from verify_caas import analyze as verify_caas
from verify_branch_gap import verify_forecasts
from verify_steals import verify_audit
import family_slowdown

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from research.semiclosed.verify_dag import verify
import branch_gap

POLICIES = ("fcfs", "sjf", "split", "oracle-sjf", "cached-spf", "caas", *sorted(branch_gap.POLICIES))
SEEDS = range(42, 47)
KINDS = ("request", "session", "fork", "family")
STATISTICS = ("mean_s", "p50_s", "p99_s")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def distribution(values):
    values = sorted(values)
    require(bool(values) and all(math.isfinite(v) and v >= 0 for v in values), "invalid elapsed times")
    index = (len(values) - 1) * .99
    low = math.floor(index)
    high = math.ceil(index)
    return {"count": len(values), "mean_s": statistics.fmean(values),
            "p50_s": statistics.median(values),
            "p99_s": values[low] + (values[high] - values[low]) * (index - low)}


def change(value, baseline):
    require(baseline > 0, "zero baseline elapsed time")
    return 100 * (value / baseline - 1)


def elapsed_objects(workload):
    requests = {r["request_id"]: r for r in workload["requests"]}
    sessions = {(s["trace_id"], s["session_id"]): s for s in workload["sessions"]}
    objects = {kind: {} for kind in KINDS}
    for request in requests.values():
        key = (request["trace_id"], request["session_id"], request["step"])
        objects["request"][key] = request["e2e_us"] / 1e6
    for key, session in sessions.items():
        objects["session"][key] = (session["completion_us"] - session["arrival_us"]) / 1e6
    for family in workload["families"]:
        objects["family"][(family["trace_id"],)] = family["makespan_us"] / 1e6

    # Same root-spawn grouping as research/policy_study/analysis.py:fork_rows.
    children, child_spawn = defaultdict(set), {}
    for request in requests.values():
        family, child = request["trace_id"], request["session_id"]
        if child == family:
            continue
        for dependency in request["prerequisites"]:
            parent = requests[dependency["request_id"]]
            if parent["session_id"] != family:
                continue
            key = family, parent["request_id"]
            previous = child_spawn.setdefault((family, child), key)
            require(previous == key, "child has multiple root spawns")
            children[key].add(child)
    for (family, spawn), child_ids in children.items():
        if len(child_ids) >= 2:
            finish = max(sessions[family, child]["completion_us"] for child in child_ids)
            objects["fork"][(family, spawn)] = (finish - requests[spawn]["completion_us"]) / 1e6
    return objects


def queue_evidence(metrics, workload):
    series = metrics["server_series"]
    engines = series["engines"]
    width = series["interval_s"]
    require(width > 0 and len(engines) == 8, "expected positive series interval and eight engines")
    last_birth = max(f["birth_us"] for f in workload["families"]) / 1e6
    end = workload["end_us"] / 1e6
    windows = {"full_complete_bins": (0, math.floor(end / width)),
               "central_root_arrivals": (math.ceil(.1 * last_birth / width),
                                         math.floor(.9 * last_birth / width))}
    rows = []
    for window, (start, stop) in windows.items():
        require(stop > start, f"no complete bins for {window}")
        values = []
        for engine in engines:
            bins = engine["num_requests_waiting"]
            require(len(bins) >= stop, "queue series is shorter than window")
            require(all(v >= 0 and math.isfinite(v) for v in bins), "invalid queue gauge")
            values.extend(bins[start:stop])
        rows.append({"window": window, "start_s": start * width, "end_s": stop * width,
                     "bin_width_s": width, "engine_bins": len(values),
                     "time_weighted_mean_waiting_per_engine": statistics.fmean(values),
                     "waiting_request_seconds": sum(values) * width,
                     "engine_bins_mean_waiting_ge_2": sum(v >= 2 for v in values),
                     "engine_bins_mean_waiting_gt_0": sum(v > 0 for v in values),
                     "max_engine_bin_mean_waiting": max(values)})
    return rows


def read_run(study, policy, seed, prefix_caching=False, family_count=189):
    path = study / "runs" / f"{policy}-s{seed}"
    input_path = path / "input.jsonl"
    if not input_path.exists():
        input_path = study / "input.jsonl"
    verification = verify(input_path, path / "workload.json", path / "metrics.json")
    workload = json.loads((path / "workload.json").read_text())
    metrics = json.loads((path / "metrics.json").read_text())
    config = json.loads((path / "config.resolved.json").read_text())
    saved_verification = path / "verification.json"
    if saved_verification.exists():
        require(json.loads(saved_verification.read_text())["verified"] is True, "saved verification failed")
    require(verification["source_totals"]["families"] == family_count, f"expected the full {family_count}-family cohort")
    for field in ("cancelled_requests", "context_overflow_requests", "failed_requests"):
        require(metrics.get(field, 0) == 0, f"nonzero {field}")
    serving = config["serving"]
    require(serving["scheduler"]["name"] == ("sjf" if policy in ("sjf", "oracle-sjf", "cached-spf") else "fcfs"),
            "wrong native scheduler")
    commands = json.loads((path / "commands.json").read_text())
    replays = [command for command in commands if "replay" in command]
    require(len(replays) == 1, "expected one saved replay command")
    require(("--research-caas" in replays[0]) == (policy == "caas"), "CAAS flag differs from policy label")
    branch_enabled = policy in branch_gap.POLICIES
    reserved = policy in branch_gap.RESERVED
    replay = replays[0]
    require(("--research-branch-gap-manifest" in replay) == branch_enabled,
            "branch-gap manifest flag differs from policy label")
    require(("--research-branch-gap-priority" in replay) == (policy in branch_gap.PRIORITY),
            "branch-gap priority flag differs from policy label")
    if branch_enabled:
        settings = json.loads((study / "settings.json").read_text())
        threshold = replay[replay.index("--research-branch-gap-threshold-us") + 1]
        require(int(threshold) == settings["branch_gap_threshold_us"], "branch-gap threshold differs")
        manifest_hash = hashlib.sha256((study / "branch-gap-service.json").read_bytes()).hexdigest()
        require(manifest_hash == settings["branch_gap_manifest_sha256"], "branch-gap manifest changed")
        calibration = json.loads((study / "branch-gap-calibration.json").read_text())
        require(calibration["source_sha256"] == manifest_hash and
                calibration["binary_sha256"] == settings["binary_sha256"] and calibration["probe_shapes"],
                "branch-gap calibration provenance differs")
    if branch_enabled or any(p in replay for p in branch_gap.ENV_KEYS):
        expected_env = list(branch_gap.replay_environment((), policy))
        require(replay[:len(expected_env)] == expected_env, "incorrect per-arm research environment")
        assignments = [arg for arg in replay if any(arg.startswith(k + "=") for k in branch_gap.ENV_KEYS)]
        require(len(assignments) == (2 if reserved else 0), "research environment leaked between arms")
    router_path = Path(__file__).resolve().parents[2] / "configs/routers" / ("jsq-3tier.yaml" if reserved else "jsq.yaml")
    if reserved:
        require("--allow-experimental-plugins=true" in serving["router"].get("epp_flags", []),
                "reserved router lacks experimental plugin opt-in")
    expected_router_hash = hashlib.sha256(router_path.read_bytes()).hexdigest()
    require(serving["router"]["sha256"] == expected_router_hash, "unexpected router for study arm")
    require(hashlib.sha256((path / "router.yaml").read_bytes()).hexdigest() == expected_router_hash,
            "saved router differs from resolved router")
    split_enabled = "--research-local-split-service-manifest" in replays[0]
    require(split_enabled == (policy == "split"), "local SPLIT flag differs from policy label")
    require(("--research-request-sjf-service-manifest" in replays[0]) == (policy == "oracle-sjf"),
            "oracle request SJF flag differs from policy label")
    require(("--research-cache-aware-spf" in replays[0]) == (policy == "cached-spf"),
            "cache-aware SPF flag differs from policy label")
    require(serving["cluster"]["replicas"] == 8 and serving["cluster"]["tp"] == 1,
            "expected eight TP1 replicas")
    require(serving["engine"]["enable_prefix_caching"] is prefix_caching, "prefix caching differs from study")
    if not prefix_caching:
        require(metrics["cache_hit_rate"] == 0, "nonzero cache hit rate")
    require(workload["arrivals"]["seed"] == seed, "wrong root-arrival seed")
    roots = {r["request_id"]: r["arrival_us"] for r in workload["requests"] if not r["prerequisites"]}
    births = {f["trace_id"]: f["birth_us"] for f in workload["families"]}
    require(serving["cluster"]["hardware"] == "b200" and serving["model"] == "gpt-oss-120b"
            and serving["engine"]["quantization"] == "mxfp4", "unexpected study hardware/model")
    hardware = {"model": serving["model"], "cluster": serving["cluster"], "engine": serving["engine"]}
    source_rows = sorted((r["request_id"], r["trace_id"], r["session_id"], r["step"],
                          r["start_ms"], r["end_ms"], r["prompt_tokens"], r["output_tokens"],
                          r["delay_us"], r["prerequisites"]) for r in workload["requests"])
    family_requests = defaultdict(list)
    for request in workload["requests"]:
        family_requests[(request["trace_id"],)].append(request["e2e_us"] / 1e6)
    audit = {"policy": policy, "seed": seed, "source_totals": verification["source_totals"],
             "dependency_edges": verification["dependency_edges"], "hardware": hardware,
             "scheduler": serving["scheduler"], "local_split_enabled": split_enabled,
             "router_sha256": serving["router"]["sha256"], "simulation_seed": config["run"]["seed"],
             "logical_source_sha256": hashlib.sha256(json.dumps(source_rows, sort_keys=True).encode()).hexdigest(),
             "input_sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
             "root_requests": len(roots), "root_arrivals_sha256": hashlib.sha256(
                 json.dumps(sorted(roots.items())).encode()).hexdigest(),
             "arrivals": workload["arrivals"], "preemptions": metrics["preemption_count"],
             "verified": True, "prefix_caching": prefix_caching}
    audit["batch_makespan_s"] = (max(f["completion_us"] for f in workload["families"]) - min(births.values())) / 1e6
    if prefix_caching:
        engines = metrics["server_series"]["engines"]
        hits = sum(sum(e["prompt_tokens_local_cache_hit"]) for e in engines)
        computed = sum(sum(e["prompt_tokens_local_compute"]) for e in engines)
        total = verification["source_totals"]["prompt_tokens"]
        require(hits + computed == total, "local prefix hits and compute differ from source prompt tokens")
        require(math.isclose(hits / total, metrics["cache_hit_rate"]), "prompt hit rate differs from engine")
        audit.update(prompt_tokens_local_cache_hit=hits, prompt_tokens_local_compute=computed,
                     prompt_token_hit_rate=hits / total)
    objects = elapsed_objects(workload)
    audit["multi_child_forks"] = len(objects["fork"])
    audit["families_with_multi_child_forks"] = len({key[0] for key in objects["fork"]})
    if policy == "split":
        decisions = json.loads((path / "steals.json").read_bytes())
        oracle = json.loads((study / "service.json").read_bytes())
        evidence = verify_audit(decisions, oracle, workload, metrics)
        require(evidence["native_jsq_loads_verified"] and evidence["renderer_fifo_verified"],
                "SPLIT lacks routing or preparation evidence")
        audit["work_stealing"] = evidence
    if policy == "caas":
        with (path / "caas-decisions.jsonl").open() as stream:
            decisions = [json.loads(line) for line in stream]
        evidence, _ = verify_caas(workload, decisions)
        require(evidence["histories_checked"] == len(workload["requests"]) and not evidence["history_mismatches"],
                "CAAS history differs from previously completed inference turns")
        require(evidence["stream_count_check"]["matches"] and not evidence["witness_key_checks"]["mismatches"],
                "CAAS depth-over-FIFO decisions do not match the reported keys and counts")
        actual = evidence["reported_admissions_summary"]
        require(actual["admissions"] == len(workload["requests"]) + metrics["preemption_count"],
                "CAAS admission count differs from requests plus readmissions")
        audit["caas"] = evidence
    if branch_enabled:
        decisions = path / "branch-decisions.jsonl"
        shapes = json.loads((study / "branch-gap-service.json").read_bytes())["shapes"]
        audit["branch_gap"] = {
            **branch_gap.verify_placements(workload, metrics, reserved),
            **branch_gap.verify_admissions(decisions, workload, metrics, policy in branch_gap.PRIORITY),
            **verify_forecasts(workload, decisions, shapes, int(threshold))}
    return {"objects": objects, "roots": roots, "births": births,
            "audit": audit, "queue": queue_evidence(metrics, workload),
            "family_mean_request": {k: statistics.fmean(v) for k, v in family_requests.items()}}


def write_csv(path, rows):
    require(bool(rows), f"no rows for {path}")
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def analyze(study, policies=("fcfs", "sjf", "split"), prefix_caching=False, seeds=SEEDS, family_count=189):
    require(bool(seeds) and len(set(seeds)) == len(seeds), "specify distinct seeds")
    require(len(policies) >= 2 and policies[0] == "fcfs" and len(policies) == len(set(policies)),
            "specify FCFS first, followed by distinct comparison policies")
    runs, audits, queues, seed_stats = {}, [], [], []
    source_hash = hardware = None
    for seed in seeds:
        for policy in policies:
            run = read_run(study, policy, seed, prefix_caching, family_count)
            runs[seed, policy] = run
            audit = run["audit"]
            if source_hash is None:
                source_hash, hardware = audit["logical_source_sha256"], audit["hardware"]
            require(audit["logical_source_sha256"] == source_hash, "logical source differs across runs")
            require(audit["hardware"] == hardware, "hardware differs across runs")

            baseline = runs[seed, "fcfs"]
            require(audit["input_sha256"] == baseline["audit"]["input_sha256"], "paired seed inputs differ")
            require(audit["simulation_seed"] == seed, "simulator seed differs from paired arrival seed")
            require(audit["arrivals"]["mode"] == "poisson" and audit["arrivals"]["rate_per_s"] ==
                    runs[seeds[0], "fcfs"]["audit"]["arrivals"]["rate_per_s"], "arrival process differs")
            require(run["roots"] == baseline["roots"] and run["births"] == baseline["births"],
                    f"{policy} seed {seed}: root IDs or arrival times differ from FCFS")
            for kind in KINDS:
                values = run["objects"][kind]
                require(values.keys() == baseline["objects"][kind].keys(), f"unpaired {kind} IDs")
                seed_stats.append({"seed": seed, "policy": policy, "kind": kind,
                                   **distribution(values.values())})
            audits.append(audit)
            queues.extend({"seed": seed, "policy": policy, **row} for row in run["queue"])

    stats_index = {(r["seed"], r["policy"], r["kind"]): r for r in seed_stats}
    paired = []
    for seed in seeds:
        for kind in KINDS:
            for policy in policies[1:]:
                base = stats_index[seed, "fcfs", kind]
                candidate = stats_index[seed, policy, kind]
                for statistic in STATISTICS:
                    paired.append({"seed": seed, "policy": policy, "kind": kind,
                                   "statistic": statistic, "fcfs_s": base[statistic],
                                   "policy_s": candidate[statistic],
                                   "change_pct": change(candidate[statistic], base[statistic])})
    discordance, family_pairs = [], []
    for seed in seeds:
        baseline = runs[seed, "fcfs"]
        for policy in policies[1:]:
            candidate = runs[seed, policy]
            counts = {f"request_{request}_family_{family}": 0
                      for request in ("faster", "tied", "slower")
                      for family in ("faster", "tied", "slower")}
            for key, old_family in baseline["objects"]["family"].items():
                new_family = candidate["objects"]["family"][key]
                old_request = baseline["family_mean_request"][key]
                new_request = candidate["family_mean_request"][key]
                request_delta, family_delta = new_request - old_request, new_family - old_family
                request_direction = "faster" if request_delta < 0 else "slower" if request_delta > 0 else "tied"
                family_direction = "faster" if family_delta < 0 else "slower" if family_delta > 0 else "tied"
                category = f"request_{request_direction}_family_{family_direction}"
                counts[category] += 1
                family_pairs.append({"seed": seed, "policy": policy, "family_id": key[0],
                    "category": category, "fcfs_mean_request_s": old_request,
                    "policy_mean_request_s": new_request, "fcfs_family_s": old_family,
                    "policy_family_s": new_family, "mean_request_change_pct": change(new_request, old_request),
                    "family_change_pct": change(new_family, old_family)})
            discordance.append({"seed": seed, "policy": policy, "families": family_count, **counts})
    for policy in policies[1:]:
        members = [r for r in discordance if r["policy"] == policy]
        discordance.append({"seed": "pooled_family_seed_observations", "policy": policy,
                            **{key: sum(r[key] for r in members) for key in members[0] if key not in ("seed", "policy")}})

    aggregate = []
    for kind in KINDS:
        for policy in policies:
            pooled = [value for seed in seeds for value in runs[seed, policy]["objects"][kind].values()]
            row = {"policy": policy, "kind": kind, **distribution(pooled)}
            for statistic in STATISTICS:
                values = [stats_index[seed, policy, kind][statistic] for seed in seeds]
                row.update({f"seed_{statistic}_median": statistics.median(values),
                            f"seed_{statistic}_min": min(values), f"seed_{statistic}_max": max(values)})
                changes = [r["change_pct"] for r in paired if r["policy"] == policy
                           and r["kind"] == kind and r["statistic"] == statistic] or [0.0]
                row.update({f"paired_{statistic}_change_pct_median": statistics.median(changes),
                            f"paired_{statistic}_change_pct_min": min(changes),
                            f"paired_{statistic}_change_pct_max": max(changes)})
            aggregate.append(row)
    output = study / "analysis"
    output.mkdir(exist_ok=True)
    family_seconds = {key: {family: value for (family,), value in run["objects"]["family"].items()}
                      for key, run in runs.items()}
    slowdown = family_slowdown.study_rows(family_seconds, {s: runs[s, "fcfs"]["births"] for s in seeds},
                                          family_slowdown.references(prefix_caching))
    for name, rows in (("seed_statistics", seed_stats), ("paired_seed_changes", paired),
                       ("aggregate", aggregate), ("queue_evidence", queues),
                       ("family_pairs", family_pairs), ("family_request_discordance", discordance),
                       ("family_slowdown", slowdown)):
        write_csv(output / f"{name}.csv", rows)
    summary = {"definitions": {
        "request": "completion minus arrival, lifecycle E2E, seconds",
        "session": "last request completion minus first request arrival, seconds",
        "fork": "last direct child-session completion minus root spawn completion; at least two children; seconds",
        "family": "last family request completion minus root birth, seconds",
        "family_slowdown": "each family's elapsed time divided by its isolated elapsed time; published uses the cache-off routing oracle; cache_on_jsq uses the best of five isolated cache-on JSQ seeds; middle_by_arrival drops the first and last floor(N/10) roots per seed",
        "p50": "median, averaging the two middle observations for even counts",
        "p99": "linear interpolation at (n - 1) * 0.99",
        "paired_change": "100 * (policy statistic / same-seed FCFS statistic - 1); negative is faster",
        "batch_makespan_s": "last family completion minus first family birth in one replay, seconds",
        "aggregate": "mean, p50 and p99 pool observations across the selected seeds; seed medians/ranges are separate; no independence claim",
        "queue": "scheduler-step gauge; bin values are time-weighted means; counts of mean>=2 engine-bins are not event counts or time spent with >=2 waiting",
        "discordance": "each family compares its own mean request elapsed time and whole-family elapsed time versus FCFS; all nine strict direction combinations; aggregate counts repeated family-seed observations"},
        "audits": audits, "aggregate": aggregate,
        "family_request_discordance": discordance}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study_dir", type=Path)
    parser.add_argument("--arms", choices=POLICIES, nargs="+", default=["fcfs", "sjf", "split"])
    parser.add_argument("--prefix-caching", action="store_true")
    parser.add_argument("--seeds", nargs="+", type=int, default=SEEDS)
    parser.add_argument("--double-cohort", action="store_true")
    args = parser.parse_args()
    try:
        print(analyze(args.study_dir.resolve(), args.arms, args.prefix_caching, args.seeds, 378 if args.double_cohort else 189))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"analysis failed: {error}\n")
