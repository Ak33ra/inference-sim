#!/usr/bin/env python3
"""Summarize verified FACTORIAL runs at Anthony's published rate. Set ROUTING_PREFIX_ROOT."""
import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import psweep

RATE = "0.21797"
POLICIES = {
    "uniform": "ctrl-uniform-pw2",
    "size": "size-mar-a2-w1-pw2",
    "critical": "crit-only-mar-a2-w1-pw2",
    "size+critical": "crit-2-3-mar-a2-w1-pw2",
    "published": "pc11",
}


def read_cell(name, seed, reference):
    rows = psweep.rows_of_seed(name, RATE, seed)
    run = psweep.WORK / "runs" / f"{name}-r{RATE}-s{seed}"
    verification = json.loads((run / "verification.json").read_text())
    totals = verification["source_totals"]
    assert verification["verified"] and totals["families"] == len(rows) == 186
    assert totals["requests"] == 56521 and verification["dependency_edges"] == 58354
    assert verification["arrivals"] == dict(mode="poisson", rate_per_s=float(RATE), seed=seed)
    workload = json.loads((run / "workload.json").read_bytes())
    states = workload["states"]
    assert workload["complete"] and workload["accounting_match"]
    assert sum(states.values()) == states["completed"] == totals["requests"]
    families = sorted(workload["families"], key=lambda f: (f["birth_us"], f["trace_id"]))
    assert len(families) == len(rows) and rows.keys() == reference.keys()
    cut = len(rows) // 10
    kept = []
    for rank, family in enumerate(families):
        key = family["trace_id"]
        row = rows[key]
        for field in ("rank", "kept", "arrival_s", "optimal_s", "class"):
            assert row[field] == reference[key][field], (name, seed, key, field)
        assert float(row["arrival_s"]) == family["birth_us"] / 1e6 and int(row["rank"]) == rank
        e2e = (family["completion_us"] - family["birth_us"]) / 1e6
        assert float(row["e2e_s"]) == e2e and float(row["slowdown"]) == e2e / float(row["optimal_s"])
        retain = cut <= rank < len(rows) - cut
        assert retain == (row["kept"] == "True")
        if retain:
            kept.append(row)
    batch_s = (max(f["completion_us"] for f in families) - families[0]["birth_us"]) / 1e6
    return kept, batch_s


def summary(label, seed, rows, batches):
    values = [float(r["slowdown"]) for r in rows]
    return dict(policy=label, seed=seed, kept=len(rows), mean=statistics.fmean(values),
                median=statistics.median(values), p99=statistics.quantiles(values, n=100, method="inclusive")[98],
                short_mean=statistics.fmean(float(r["slowdown"]) for r in rows if r["class"] == "S"),
                long_mean=statistics.fmean(float(r["slowdown"]) for r in rows if r["class"] == "L"),
                mean_family_s=statistics.fmean(float(r["e2e_s"]) for r in rows),
                batch_s=statistics.fmean(batches))


def reductions(group):
    by_label = {r["policy"]: r for r in group}
    for row in group:
        for control in ("uniform", "published"):
            row[f"mean_reduction_pct_vs_{control}"] = 100 * (1 - row["mean"] / by_label[control]["mean"])


def write_table(path, rows):
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: f"{v:.6f}" if isinstance(v, float) else v for k, v in row.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=psweep.ROOT / "results")
    out = parser.parse_args().out
    per_seed = []
    all_rows = {label: [] for label in POLICIES}
    all_batches = {label: [] for label in POLICIES}
    for seed in psweep.SEEDS:
        reference = psweep.rows_of_seed(POLICIES["uniform"], RATE, seed)
        group = []
        for label, name in POLICIES.items():
            rows, batch = read_cell(name, seed, reference)
            all_rows[label].extend(rows)
            all_batches[label].append(batch)
            group.append(summary(label, seed, rows, [batch]))
        reductions(group)
        per_seed.extend(group)
    pooled = [summary(label, "42-46", all_rows[label], all_batches[label]) for label in POLICIES]
    reductions(pooled)
    out.mkdir(parents=True, exist_ok=True)
    write_table(out / "per-seed.csv", per_seed)
    write_table(out / "pooled.csv", pooled)
    print((out / "pooled.csv").read_text(), end="")


if __name__ == "__main__":
    main()
