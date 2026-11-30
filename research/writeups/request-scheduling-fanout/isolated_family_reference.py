"""Measure cache-on isolated family elapsed times on fresh eight-replica JSQ replays."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import os
from pathlib import Path
from types import SimpleNamespace

import run as driver
from research.policy_study.run import digest, write_json

SEEDS = tuple(range(42, 47))


def measure(job):
    family, seed, study, source, binary = job
    result = study / "runs" / f"fcfs-s{seed}"
    if not (result / "verification.json").exists():
        driver.run(study, source, seed, "fcfs", SimpleNamespace(binary=binary, rate=16, prefix_caching=True))
    if digest(result / "input.jsonl") != digest(source):
        raise ValueError(f"Isolated input changed for {family}")
    verify = json.loads((result / "verification.json").read_bytes())
    work = json.loads((result / "workload.json").read_bytes())
    metrics = json.loads((result / "metrics.json").read_bytes())
    config = json.loads((result / "config.resolved.json").read_bytes())
    serving = config["serving"]
    if (config["run"]["seed"] != seed or serving["cluster"]["replicas"] != 8
            or not serving["engine"]["enable_prefix_caching"] or serving["scheduler"]["name"] != "fcfs"
            or serving["router"]["sha256"] != digest(driver.cohort.ROUTERS["jsq"])):
        raise ValueError(f"Unexpected isolated configuration for {family} seed {seed}")
    if not verify["verified"] or not work["complete"] or not work["accounting_match"]:
        raise ValueError(f"Failed isolated verification for {family} seed {seed}")
    row, = work["families"]
    if row["trace_id"] != family or not (row["makespan_us"] == row["completion_us"] - row["birth_us"] > 0):
        raise ValueError(f"Invalid isolated family elapsed time for {family}")
    if any(metrics.get(k, 0) for k in ("failed_requests", "cancelled_requests", "timed_out_requests",
                                       "length_capped_requests", "dropped_unservable", "still_running",
                                       "still_queued", "context_overflow_requests", "kv_allocation_failures")):
        raise ValueError(f"Engine errors in isolated replay for {family}")
    return family, seed, row["makespan_us"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("--input", type=Path, required=True, help="Original 189-family DAG JSONL")
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    study, binary = args.study.resolve(), args.binary.resolve(strict=True)
    study.mkdir(parents=True, exist_ok=True)
    signature = {"input_sha256": digest(args.input), "binary_sha256": digest(binary),
                 "catalog": os.environ["BLIS_CATALOG"], "registry": os.environ["BLIS_REGISTRY"],
                 "seeds": list(SEEDS)}
    settings = study / "settings.json"
    if settings.exists() and json.loads(settings.read_bytes()) != signature:
        raise ValueError("Isolated study settings changed. Choose a fresh directory.")
    write_json(settings, signature)
    jobs = []
    times = {}
    with args.input.open() as stream:
        for i, line in enumerate(stream):
            family = json.loads(line)["id"]
            if family in times:
                raise ValueError(f"Repeated source family {family}")
            times[family] = {}
            part = study / f"family-{i:03}"
            (part / "runs").mkdir(parents=True, exist_ok=True)
            source = part / "family.jsonl"
            source.write_text(line)
            jobs.extend((family, s, part, source, binary) for s in SEEDS)
    if len(times) != 189:
        raise ValueError("Expected the 189-family Commit0 and Oolong cohort")
    with ThreadPoolExecutor(args.jobs) as pool:
        for family, seed, elapsed in pool.map(measure, jobs):
            times[family][seed] = elapsed
    with (study / "isolated-jsq-cache-on.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["family", *(f"seed_{s}_us" for s in SEEDS), "best_observed_us"])
        for family, runs in sorted(times.items()):
            writer.writerow([family, *(runs[s] for s in SEEDS), min(runs.values())])


if __name__ == "__main__":
    main()
