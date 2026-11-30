"""Configuration and cold-service provenance for the branch-gap factorial study."""
from copy import deepcopy
import json
from pathlib import Path

from research.policy_study.run import digest, write_json
from research.request_split.oracle import calibrate, engine_fingerprint

POLICIES = {"branch-gap", "reserved-fcfs", "reserved-branch-gap"}
RESERVED = {"reserved-fcfs", "reserved-branch-gap"}
PRIORITY = {"branch-gap", "reserved-branch-gap"}
LABELS = {f"instance_{i}": {"research.blis/tier": "p1"} for i in (0, 1)}
ENV_KEYS = ("BLIS_RESEARCH_INSTANCE_LABELS", "BLIS_RESEARCH_ALLOW_HEADER_PROFILE")


def replay_environment(command, policy):
    # Per-child env arguments keep concurrent arms independent of the parent environment.
    prefix = ("env", "-u", ENV_KEYS[0], "-u", ENV_KEYS[1])
    if policy in RESERVED:
        prefix += (ENV_KEYS[0] + "=" + json.dumps(LABELS, sort_keys=True), ENV_KEYS[1] + "=1")
    return prefix + tuple(command)


def verify_manifest(source, study, binary, config):
    """Probe a cold manifest on the current binary, even when the replay uses caches."""
    manifest = json.loads(source.read_bytes())
    cold = deepcopy(config)
    cold["serving"]["engine"]["enable_prefix_caching"] = False
    cold["serving"]["scheduler"] = {"name": "fcfs"}
    if manifest["engine_sha256"] != engine_fingerprint(cold):
        raise ValueError("Branch-gap manifest differs from the study's cold FCFS engine")
    shapes = sorted(manifest["shapes"].values(), key=lambda r: r["service_us"])
    if not shapes or any(r["service_us"] <= 0 for r in shapes):
        raise ValueError("Branch-gap manifest requires positive calibrated service shapes")
    samples = {f"{r['input_tokens']}/{r['output_tokens']}": r
               for r in (shapes[(len(shapes) - 1) * i // 32] for i in range(33))}
    evidence = {"source_sha256": digest(source), "binary_sha256": digest(binary),
                "cold_engine_sha256": engine_fingerprint(cold),
                "forecast": "isolated cache-off service; execution cache setting is independent",
                "probe_shapes": sorted(samples)}
    check_path = study / "branch-gap-calibration.json"
    target = study / "branch-gap-service.json"
    if check_path.exists():
        if json.loads(check_path.read_text()) != evidence or not target.exists() or digest(target) != digest(source):
            raise ValueError("Branch-gap calibration changed; choose a fresh study directory")
        return
    measured = calibrate(study / "branch-gap-oracle-check", binary, cold,
                         [(r["input_tokens"], r["output_tokens"]) for r in samples.values()])
    for key, row in measured.items():
        if row["service_us"] != manifest["shapes"][key]["service_us"]:
            raise ValueError(f"Branch-gap isolated service differs on this binary for {key}")
    target.write_bytes(source.read_bytes())
    write_json(check_path, evidence)


def verify_placements(workload, metrics, reserved):
    requests = {r["request_id"]: r for r in workload["requests"]}
    placements = {r["requestID"]: r["handled_by"] for r in metrics["requests"]}
    if requests.keys() != placements.keys() or len(placements) != len(metrics["requests"]):
        raise ValueError("Branch-gap placement request IDs differ")
    counts = {tier: {f"instance_{i}": 0 for i in range(8)} for tier in ("P1", "P3")}
    for key, request in requests.items():
        tier = request["routing_class"]
        if tier not in counts or request["routing_branch_gap_boosted"] != (tier == "P1"):
            raise ValueError(f"Invalid branch-gap route class for {key}")
        instance = placements[key]
        if instance not in counts[tier]:
            raise ValueError(f"Unknown replica for {key}: {instance}")
        counts[tier][instance] += 1
    ordinary_reserved = sum(counts["P3"][f"instance_{i}"] for i in (0, 1))
    if reserved and ordinary_reserved:
        raise ValueError("Ordinary P3 requests entered dedicated P1 replicas")
    return {"placements_by_routing_class": counts, "ordinary_reserved_placements": ordinary_reserved,
            "placement_requests_checked": len(requests)}


def verify_admissions(path, workload, metrics, priority):
    requests = {r["request_id"] for r in workload["requests"]}
    seen = set()
    admissions = reordered = boosted = 0
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            if row["request_id"] not in requests or row["fifo_request_id"] not in requests:
                raise ValueError("Unknown branch-gap admission request")
            if row["candidate_count"] < 1 or row["now_us"] < 0:
                raise ValueError("Invalid branch-gap admission time or candidate count")
            changed = row["request_id"] != row["fifo_request_id"]
            if changed and (not priority or not row["boosted"] or row["fifo_boosted"]):
                raise ValueError("Branch-gap admission violated priority/FIFO ordering")
            admissions += 1
            reordered += changed
            boosted += row["boosted"]
            seen.add(row["request_id"])
    if seen != requests or admissions != len(requests) + metrics["preemption_count"]:
        raise ValueError("Branch-gap admissions differ from requests plus readmissions")
    return {"admissions": admissions, "boosted_admissions": boosted, "reordered_admissions": reordered}
