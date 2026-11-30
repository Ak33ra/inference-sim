"""Report family elapsed time and slowdown for completed scheduling replays."""
import argparse
import csv
import json
import math
from pathlib import Path
import statistics

HERE = Path(__file__).resolve().parent
PUBLISHED = HERE.parents[1] / "outputs/optrouting/data"
CACHE_ON = HERE / "isolated-jsq-cache-on.csv"


def read_reference(paths, column, scale=1):
    reference = {}
    for path in paths:
        with path.open() as stream:
            for row in csv.DictReader(stream):
                family, value = row["family"], float(row[column]) / scale
                if family in reference or not math.isfinite(value) or value <= 0:
                    raise ValueError(f"Invalid isolated time for {family} in {path}")
                reference[family] = value
    return reference


def references(cache_on):
    result = {"published": read_reference(
        [PUBLISHED / "root_e2e.csv", PUBLISHED / "oolong/root_e2e.csv"], "optimal_s")}
    if cache_on:
        result["cache_on_jsq"] = read_reference([CACHE_ON], "best_observed_us", 1e6)
        if result["published"].keys() != result["cache_on_jsq"].keys():
            raise ValueError("Isolated references cover different families")
    return result


def stats(values, quantity):
    if not values or not all(math.isfinite(v) and v > 0 for v in values):
        raise ValueError(f"Invalid {quantity} observations")
    values = sorted(values)
    lower, remainder = divmod(99 * (len(values) - 1), 100)
    upper = min(lower + 1, len(values) - 1)
    p99 = values[lower] + (values[upper] - values[lower]) * remainder / 100
    return {f"mean_{quantity}": statistics.fmean(values), f"median_{quantity}": statistics.median(values),
            f"p99_{quantity}": p99}


def study_rows(elapsed, births, refs):
    """elapsed[(seed, policy)][family] is seconds. births[seed][family] is microseconds."""
    rows = []
    seeds = sorted(births)
    policies = list(dict.fromkeys(policy for _, policy in elapsed))
    for policy in policies:
        for population in ("all", "middle_by_arrival"):
            pooled = []
            batches = []
            for seed in seeds:
                times, arrival = elapsed[seed, policy], births[seed]
                if times.keys() != arrival.keys():
                    raise ValueError(f"Unpaired family IDs for {policy} seed {seed}")
                ids = sorted(arrival, key=lambda family: (arrival[family], family))
                cut = len(ids) // 10 if population == "middle_by_arrival" else 0
                samples = [(family.removeprefix("pressure-copy2/"), times[family])
                           for family in ids[cut:len(ids) - cut]]
                pooled.extend(samples)
                first_birth = min(arrival.values())
                batch = max((arrival[f] - first_birth) / 1e6 + times[f] for f in ids)
                batches.append(batch)
                rows.append(summary_row(policy, seed, population, samples, refs, batch))
            rows.append(summary_row(policy, "pooled", population, pooled, refs, statistics.fmean(batches)))
    return rows


def summary_row(policy, seed, population, samples, refs, batch):
    row = {"policy": policy, "seed": seed, "population": population, "family_observations": len(samples),
           **stats([v for _, v in samples], "family_s"),
           "batch_s": batch if population == "all" else ""}
    for name, reference in refs.items():
        row.update(stats([v / reference[f] for f, v in samples], name + "_slowdown"))
    return row


def family_times(path):
    report = json.loads(path.read_bytes())
    if not report["complete"] or not report["accounting_match"]:
        raise ValueError(f"Incomplete replay at {path}")
    times, births = {}, {}
    for row in report["families"]:
        family = row["trace_id"]
        if family in times or row["makespan_us"] != row["completion_us"] - row["birth_us"]:
            raise ValueError(f"Invalid family elapsed time for {family} in {path}")
        times[family], births[family] = row["makespan_us"] / 1e6, row["birth_us"]
    return times, births


def archived_rows(study):
    """Read the runs selected and verified by the study's offline analyzer."""
    summary = json.loads((study / "analysis/summary.json").read_bytes())
    elapsed, births, caches = {}, {}, set()
    for audit in summary["audits"]:
        seed, policy = audit["seed"], audit["policy"]
        if not audit["verified"] or (seed, policy) in elapsed:
            raise ValueError(f"Invalid audit for {policy} seed {seed}")
        caches.add(audit["prefix_caching"])
        path = study / "runs" / f"{policy}-s{seed}" / "workload.json"
        elapsed[seed, policy], arrival = family_times(path)
        if arrival != births.setdefault(seed, arrival):
            raise ValueError(f"Unpaired birth times for {policy} seed {seed}")
    cache_on, = caches
    return study_rows(elapsed, births, references(cache_on))


def write_rows(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    args = parser.parse_args()
    write_rows(args.study / "analysis/family_slowdown.csv", archived_rows(args.study))
