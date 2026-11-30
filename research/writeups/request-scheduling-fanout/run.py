"""Replay the Commit0 and Oolong families under the selected request scheduling policies."""
import argparse
import concurrent.futures
from dataclasses import replace
import json
import os
import math
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE.parent / "three-tier-routing"))
import replicate as cohort
from research.policy_study.run import digest, write_json
from research.request_split.oracle import build_service_manifest, calibrate, engine_fingerprint
from research.semiclosed.run import execute, prepare

import branch_gap

ORACLE_POLICIES = {"split", "oracle-sjf"}


def cohort_trace(study, families, seed, double_cohort):
    first = cohort.trace(study, families, seed, False)
    if not double_cohort:
        return first
    second = cohort.trace(study, families, seed + 1, False)
    combined = study / f"families-double-s{seed}.jsonl"
    with first.open() as original, second.open() as copies, combined.open("w") as output:
        shutil.copyfileobj(original, output)
        for line in copies:
            family = json.loads(line)
            family["id"] = "pressure-copy2/" + family["id"]
            for request in family["requests"]:
                if "agent_id" in request:
                    request["agent_id"] = "pressure-copy2/" + request["agent_id"]
            output.write(json.dumps(family, separators=(",", ":")) + "\n")
    return combined


def run(study, path, seed, policy, args):
    name = f"{policy}-s{seed}"
    out = study / "runs" / name
    config = cohort.oi.template()
    config["trace"] = {"format": "weka-dag", "path": str(path)}
    config["output"] = str(out)
    config["serving"]["router"] = {"endpoint_picker_config": str(cohort.ROUTERS["jsq"])}
    if policy in branch_gap.RESERVED:
        config["serving"]["router"] = {"endpoint_picker_config": str(cohort.ROUTERS["tier-40-60"]),
                                         "epp_flags": cohort.EPP_FLAGS}
    config["serving"]["scheduler"] = {"name": "sjf" if policy in ("sjf", "oracle-sjf", "cached-spf") else "fcfs"}
    config["serving"]["engine"]["enable_prefix_caching"] = args.prefix_caching
    config["run"] = {"seed": seed, "series_interval_s": 1,
                     "arrivals": {"mode": "poisson", "rate_per_s": args.rate, "seed": seed}}
    config["catalog"] = os.environ["BLIS_CATALOG"]
    config["registry"] = os.environ["BLIS_REGISTRY"]
    config_path = study / f"{name}.json"
    if out.exists():
        raise ValueError(f"{out} already exists. Use a fresh study directory or select unfinished arms/seeds.")
    write_json(config_path, config)
    plan = prepare(config_path)
    commands = list(plan.commands)
    # Keep a single immutable simulator executable for the entire experiment.
    commands[1] = ("ln", "-s", str(args.binary), str(out / "blis"))
    if policy == "split":
        commands[2] += ("--research-local-split-service-manifest", str(study / "service.json"),
                        "--research-local-split-decisions", str(out / "steals.json"))
    elif policy == "oracle-sjf":
        commands[2] += ("--research-request-sjf-service-manifest", str(study / "service.json"))
    elif policy == "cached-spf":
        commands[2] += ("--research-cache-aware-spf",)
    elif policy == "caas":
        commands[2] += ("--research-caas", "--research-caas-decisions", str(out / "caas-decisions.jsonl"))
    if policy in branch_gap.POLICIES:
        commands[2] += ("--research-branch-gap-manifest", str(study / "branch-gap-service.json"),
                        "--research-branch-gap-threshold-us", str(round(args.branch_gap_seconds * 1e6)),
                        "--research-branch-gap-decisions", str(out / "branch-decisions.jsonl"))
        if policy in branch_gap.PRIORITY:
            commands[2] += ("--research-branch-gap-priority",)
    commands[2] = branch_gap.replay_environment(commands[2], policy)
    if execute(replace(plan, commands=tuple(commands))):
        raise RuntimeError(f"replay failed: {out}")


def reuse_oracle(source, study, binary, control_config, control):
    """Recheck an independently calibrated oracle on the loaded experiment's engine."""
    manifest = json.loads(source.read_bytes())
    config = json.loads(control_config.read_bytes())
    if manifest["engine_sha256"] != engine_fingerprint(config):
        raise ValueError("Calibration and study engine configurations differ")
    work = json.loads((control / "workload.json").read_bytes())
    references = manifest["requests"]
    if len(references) != len(work["requests"]):
        raise ValueError("Calibration and study request counts differ")
    for req in work["requests"]:
        expected = {"trace_id": req["trace_id"], "session_id": req["session_id"],
                    "runtime_session_id": req["trace_id"] + "/" + req["session_id"], "step": req["step"],
                    "shape": f"{req['prompt_tokens']}/{req['output_tokens']}"}
        if references.get(req["request_id"]) != expected:
            raise ValueError(f"Calibration identity or shape differs for {req['request_id']}")
    shapes = sorted(manifest["shapes"].values(), key=lambda row: row["service_us"])
    samples = [shapes[(len(shapes) - 1) * i // 32] for i in range(33)]
    measured = calibrate(study / "oracle-check", binary, config,
                         [(r["input_tokens"], r["output_tokens"]) for r in samples])
    for key, row in measured.items():
        if row["service_us"] != manifest["shapes"][key]["service_us"]:
            raise ValueError(f"Isolated service differs on the study binary for {key}")
    shutil.copyfile(source, study / "service.json")
    write_json(study / "oracle-reuse.json", {"source": str(source), "source_sha256": digest(source),
               "binary_sha256": digest(binary), "matching_probe_shapes": len(measured)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--rate", type=float, default=4.0, help="Poisson family arrivals per second")
    parser.add_argument("--reuse-oracle", type=Path, help="Validated service.json from the same cohort and engine")
    parser.add_argument("--branch-gap-manifest", type=Path,
                        help="Existing cold service.json from request_split calibration; required for branch-gap arms")
    parser.add_argument("--branch-gap-seconds", type=float, default=0,
                        help="Minimum lead over the runner-up in seconds. Default 0 prioritizes any unique leader.")
    parser.add_argument("--seeds", nargs="+", type=int, default=cohort.SEEDS)
    parser.add_argument("--arms", nargs="+", choices=("fcfs", "sjf", "split", "oracle-sjf", "cached-spf", "caas", *sorted(branch_gap.POLICIES)),
                        default=["fcfs", "sjf", "split"], help="sjf ranks by full prompt length, cached-spf by uncached prefill")
    parser.add_argument("--prefix-caching", action="store_true", help="Enable replica-local prefix caching in all selected arms")
    parser.add_argument("--double-cohort", action="store_true", help="Append a separately identified copy of each family in seed+1 order")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if "cached-spf" in args.arms and not args.prefix_caching:
        parser.error("cached-spf requires --prefix-caching")
    if args.prefix_caching and ORACLE_POLICIES.intersection(args.arms):
        parser.error("The isolated-service calibration for split and oracle-sjf requires prefix caching off")
    if args.jobs < 1 or len(set(args.arms)) != len(args.arms) or len(set(args.seeds)) != len(args.seeds):
        parser.error("Specify a positive job count and unique arms and seeds.")
    if not math.isfinite(args.branch_gap_seconds) or args.branch_gap_seconds < 0:
        parser.error("--branch-gap-seconds must be finite and nonnegative")
    if branch_gap.POLICIES.intersection(args.arms) and args.branch_gap_manifest is None:
        parser.error("Branch-gap arms require --branch-gap-manifest pointing to an existing cold service.json")
    if args.branch_gap_manifest:
        args.branch_gap_manifest = args.branch_gap_manifest.resolve(strict=True)
    study = args.study.resolve()
    args.binary = args.binary.resolve(strict=True)
    study.mkdir(parents=True, exist_ok=True)
    signature = {"binary_sha256": digest(args.binary), "rate": args.rate,
                 "catalog": str(Path(os.environ["BLIS_CATALOG"]).resolve()),
                 "registry": str(Path(os.environ["BLIS_REGISTRY"]).resolve())}
    if args.prefix_caching:
        signature["prefix_caching"] = True
    if args.double_cohort:
        signature["double_cohort"] = True
    if args.branch_gap_manifest:
        signature["branch_gap_manifest_sha256"] = digest(args.branch_gap_manifest)
        signature["branch_gap_threshold_us"] = round(args.branch_gap_seconds * 1e6)
    for key in ("catalog", "registry"):
        signature[key + "_commit"] = subprocess.check_output(
            ["git", "-C", signature[key], "rev-parse", "HEAD"], text=True).strip()
    signature_path = study / "settings.json"
    if signature_path.exists() and json.loads(signature_path.read_text()) != signature:
        raise ValueError("Study settings differ. Choose a fresh directory.")
    write_json(signature_path, signature)
    (study / "runs").mkdir(exist_ok=True)
    families = cohort.load_families(study)
    traces = {s: cohort_trace(study, families, s, args.double_cohort) for s in args.seeds}
    jobs = [(s, p) for s in args.seeds for p in args.arms]

    if branch_gap.POLICIES.intersection(args.arms):
        calibration_config = cohort.oi.template()
        calibration_config.update(catalog=signature["catalog"], registry=signature["registry"])
        branch_gap.verify_manifest(args.branch_gap_manifest, study, args.binary, calibration_config)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = []
        if ORACLE_POLICIES.intersection(args.arms) and not (study / "service.json").is_file():
            first = args.seeds[0]
            control = study / "runs" / f"fcfs-s{first}"
            if (first, "fcfs") in jobs:
                jobs.remove((first, "fcfs"))
            if not (control / "verification.json").is_file():
                baseline = pool.submit(run, study, traces[first], first, "fcfs", args)
                # Fill idle slots with policies that do not consume the oracle.
                initial = [job for job in jobs if job[1] not in ORACLE_POLICIES][:args.jobs - 1]
                for seed, policy in initial:
                    results.append(pool.submit(run, study, traces[seed], seed, policy, args))
                    jobs.remove((seed, policy))
                baseline.result()
            if not json.loads((control / "verification.json").read_text())["verified"]:
                raise ValueError("FCFS calibration control failed verification")
            config_path = study / f"fcfs-s{first}.json"
            if args.reuse_oracle:
                reuse_oracle(args.reuse_oracle.resolve(strict=True), study, args.binary, config_path, control)
            else:
                manifest, _ = build_service_manifest(study / "oracle", args.binary,
                    {"output": str(control), "config": str(config_path)}, digest(traces[first]))
                write_json(study / "service.json", manifest)
        results.extend(pool.submit(run, study, traces[seed], seed, policy, args) for seed, policy in jobs)
        for result in concurrent.futures.as_completed(results):
            result.result()


if __name__ == "__main__":
    main()
