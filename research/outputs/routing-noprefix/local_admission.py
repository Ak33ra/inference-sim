#!/usr/bin/env python3
"""Replay local family admission policies against the verified FACTORIAL baseline."""
import argparse
import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
import experiment

SEEDS = (42, 43, 44, 45, 46)
REFERENCE_RATE = 0.21797
LOCAL_POLICIES = ("hierarchical", "size")


def uniform_run(work, seed):
    return work / "runs" / f"ctrl-uniform-pw2-r0.21797-s{seed}"


def prepare_keys(work, root):
    times = json.loads((work / "request_times.json").read_bytes())
    slack = experiment.request_slack(work, times)
    ranked_families = sorted(times, key=lambda family: (times[family]["T"], family))
    order = {}
    for rank, family in enumerate(ranked_families):
        for rid in times[family]["req"]:
            # Same path-segment escaping as the Go explicit-DAG reader.
            request = f"{quote(family, safe=':@&=+$')}/{rid}"
            order[request] = (rank, round(slack[family, int(rid)] * 1e6))
    reference = json.loads((uniform_run(work, 42) / "metrics.json").read_bytes())
    assert set(order) == {r["requestID"] for r in reference["requests"]}
    assert len(ranked_families) == 186 and len(order) == len(slack) == 56521
    directory = root / "sidecars"
    directory.mkdir(parents=True, exist_ok=True)
    for mode, keys in (("hierarchical", order), ("size", {k: (v[0], 0) for k, v in order.items()})):
        with (directory / f"{mode}.json").open("w") as file:
            json.dump(keys, file, separators=(",", ":"))


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def replay(work, root, binary, mode, seed, rate, queue_report):
    source = (work / "runs" / f"crit-2-3-mar-a2-w1-pw2-r{REFERENCE_RATE}-s{seed}"
              if mode == "router-both" else uniform_run(work, seed))
    oracle = root / "sidecars" / f"{mode}.json"
    env = os.environ.copy()
    env.pop("BLIS_RESEARCH_INSTANCE_LABELS", None)
    env.pop("BLIS_RESEARCH_ADMISSION_ORDER", None)
    env.pop("BLIS_RESEARCH_QUEUE_REPORT", None)
    env["BLIS_RESEARCH_KV_REPORT"] = "1"
    if queue_report:
        env["BLIS_RESEARCH_QUEUE_REPORT"] = "1"
    argv = [str(binary), "replay", "--semi-closed-input", str(source / "input.jsonl"),
            "--semi-closed-report", "workload.json", "--metrics-path", "metrics.json",
            "--semi-closed-join-policy", "explicit", "--scenario", "scenario.yaml", "--scenarios", str(source),
            "--num-instances", "8", "--seed", str(seed), "--server-series-interval-s", "1" if queue_report else "0",
            "--defaults-filepath", str(REPO / "defaults.yaml"), "--catalog", env["BLIS_CATALOG"],
            "--registry", env["BLIS_REGISTRY"], "--semi-closed-arrivals", "poisson",
            "--semi-closed-arrival-seed", str(seed), "--semi-closed-arrival-rate", str(rate)]
    if mode in LOCAL_POLICIES:
        argv += ["--scheduler", "research-family-order", "--log", "info"]
        env["BLIS_RESEARCH_ADMISSION_ORDER"] = str(oracle)
    signature = dict(command=argv, binary=digest(binary), input=digest(source / "input.jsonl"),
                     scenario=digest(source / "scenario.yaml"), router=digest(source / "router.yaml"),
                     oracle=digest(oracle) if mode in LOCAL_POLICIES else None)
    output = root / "runs" / f"{mode}-s{seed}"
    if output.exists():
        if (json.loads((output / "replay.json").read_bytes()) == signature
                and json.loads((output / "verification.json").read_bytes())["verified"]):
            return
        raise ValueError(f"{output} contains a different replay")
    # Keep failed stages and their logs for diagnosis; publish a cell only after verification.
    stage = Path(tempfile.mkdtemp(prefix=f".{mode}-s{seed}-", dir=output.parent))
    (stage / "replay.json").write_text(json.dumps(signature, indent=2))
    print(f"start {output.name}", flush=True)
    with (stage / "run.log").open("w") as log:
        subprocess.run(argv, env=env, cwd=stage, stdout=log, stderr=subprocess.STDOUT, check=True)
    with (stage / "verification.json").open("w") as verified:
        subprocess.run([sys.executable, "-I", str(REPO / "research/semiclosed/verify_dag.py"),
                        "--input", str(source / "input.jsonl"), "--report", "workload.json",
                        "--metrics", "metrics.json"], cwd=stage, stdout=verified, check=True)
    if mode in ("fcfs", "router-both") and rate == REFERENCE_RATE:
        for filename in ("workload.json", "metrics.json"):
            actual = json.loads((stage / filename).read_bytes())
            expected = json.loads((source / filename).read_bytes())
            if filename == "metrics.json":
                # Run metadata records executable paths; request outcomes contain the full replay.
                actual, expected = actual["requests"], expected["requests"]
            assert actual == expected, f"FCFS control differs in {filename}"
    stage.rename(output)
    print(f"done {output.name}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True, help="completed FACTORIAL reproduction")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--rate", type=float, default=REFERENCE_RATE, help="Poisson root families per second")
    parser.add_argument("--policies", nargs="+", choices=("fcfs", *LOCAL_POLICIES, "router-both"),
                        help="run each selected policy on all five seeds")
    parser.add_argument("--queue-report", action="store_true",
                        help="record pre-admission queue depths and one-second server gauges")
    args = parser.parse_args()
    if not math.isfinite(args.rate) or args.rate <= 0:
        parser.error("--rate must be positive and finite")
    if args.jobs < 1 or (args.policies and len(set(args.policies)) != len(args.policies)):
        parser.error("use at least one worker and list each policy once")
    work, root = args.baseline_root.resolve() / "work", args.root.resolve()
    (root / "runs").mkdir(parents=True, exist_ok=True)
    prepare_keys(work, root)
    binary = root / "blis"
    subprocess.run(["go", "build", "-o", str(binary), "."], cwd=REPO, check=True)
    policies = args.policies or (LOCAL_POLICIES if args.rate == REFERENCE_RATE else ("fcfs", *LOCAL_POLICIES, "router-both"))
    cells = [(mode, seed) for seed in SEEDS for mode in policies]
    if args.policies is None and args.rate == REFERENCE_RATE:
        cells.insert(2, ("fcfs", 43))
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(replay, work, root, binary, mode, seed, args.rate, args.queue_report)
                   for mode, seed in cells]
        for future in concurrent.futures.as_completed(futures):
            future.result()


if __name__ == "__main__":
    main()
