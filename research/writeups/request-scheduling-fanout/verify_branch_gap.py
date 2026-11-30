"""Reconstruct branch-gap decisions from reported completion, release and admission timestamps."""

from bisect import bisect_left
from collections import Counter, defaultdict
import json

from verify_caas import realized_critical_paths


def incoming_paths(request, requests):
    paths = []
    for edge in request["prerequisites"]:
        path = [edge["request_id"]]
        while len(parents := requests[path[-1]]["prerequisites"]) == 1:
            path.append(parents[0]["request_id"])
        paths.append(path)
    common = set.intersection(*(set(path) for path in paths))
    anchor = next(rid for rid in paths[0] if rid in common)
    return [list(reversed(path[:path.index(anchor)])) for path in paths]


class Branch:
    def __init__(self, ids, requests, service):
        self.rows = [requests[rid] for rid in ids]
        self.ends = [row["completion_us"] for row in self.rows]
        self.service = [service[rid] for rid in ids]
        self.suffix = [0] * (len(ids) + 1)
        for i in reversed(range(len(ids))):
            self.suffix[i] = self.suffix[i + 1] + self.rows[i]["delay_us"] + self.service[i]

    def remaining(self, now, admissions):
        pos = bisect_left(self.ends, now)
        if pos == len(self.rows):
            return 0
        if self.ends[pos] == now:
            # The report gives the time but omits the relative order of simultaneous events.
            return None
        row = self.rows[pos]
        starts = admissions[row["request_id"]]
        if len(starts) > 1 and starts[0] < now < starts[-1]:
            # The admission stream has readmissions, but does not timestamp evictions.
            return None
        progress = max(0, now - starts[-1])
        return self.suffix[pos + 1] + max(0, row["arrival_us"] - now) + max(0, self.service[pos] - progress)


def verify_forecasts(workload, path, manifest, threshold):
    requests = {r["request_id"]: r for r in workload["requests"]}
    service = {rid: manifest[f"{r['prompt_tokens']}/{r['output_tokens']}"]["service_us"]
               for rid, r in requests.items()}
    groups, members = {}, {}
    for join, r in requests.items():
        if len(r["prerequisites"]) < 2:
            continue
        paths = incoming_paths(r, requests)
        tails = [Branch(ids, requests, service) for ids in paths]
        groups[join] = tails
        for idx, ids in enumerate(paths):
            for rid in ids:
                if rid in members:
                    raise ValueError(f"Overlapping joins for {rid}")
                members[rid] = join, idx
    with path.open() as stream:
        decisions = [json.loads(line) for line in stream]
    admissions = defaultdict(list)
    for decision in decisions:
        admissions[decision["request_id"]].append(decision["now_us"])
    competing = {j for j, tails in groups.items() if sum(bool(tail.rows) for tail in tails) >= 2}
    counts = Counter(joins=len(groups), competing_joins=len(competing),
                     competing_families=len({requests[j]["trace_id"] for j in competing}))

    def expected(rid, now):
        if rid not in members:
            return {}, False
        join, idx = members[rid]
        values = [tail.remaining(now, admissions) for tail in groups[join]]
        if None in values:
            return None, None
        leader, runner = sorted(values, reverse=True)[:2]
        boosted = join in competing and values[idx] == leader and leader > runner and leader - runner >= threshold
        return dict(join_id=join, branch_index=idx, remaining_us=values[idx],
                    leader_remaining_us=leader, runner_up_remaining_us=runner, boosted=boosted), boosted

    for rid, r in requests.items():
        snapshot = r.get("routing_branch_gap") or {}
        want, boost = expected(rid, r["arrival_us"])
        if want is not None:
            if snapshot != want or r["routing_branch_gap_boosted"] != boost:
                raise ValueError(f"Routing forecast mismatch for {rid}: {snapshot}, expected {want}")
            counts["routing_forecasts_checked"] += 1
        if r["routing_branch_gap_boosted"]:
            counts["routing_boosts"] += 1
            counts["routing_boosts_with_zero_runner"] += snapshot["runner_up_remaining_us"] == 0
            tails = groups[snapshot["join_id"]]
            finishes = [tail.ends[-1] if tail.ends else 0 for tail in tails]
            counts["routing_boosts_on_last_join_branch"] += finishes[snapshot["branch_index"]] == max(finishes)
    first = set()
    critical_paths = realized_critical_paths(requests)
    for d in decisions:
        rid, fifo, now = d["request_id"], d["fifo_request_id"], d["now_us"]
        # Both keys were evaluated immediately before this scheduling step's admissions.
        keys = [(rid, d["boosted"])]
        if rid != fifo:
            keys.append((fifo, d["fifo_boosted"]))
            fifo_starts = admissions[fifo]
            next_start = fifo_starts[bisect_left(fifo_starts, now)]
            counts["reorders_fifo_started_later"] += next_start > now
            chosen_family, fifo_family = requests[rid]["trace_id"], requests[fifo]["trace_id"]
            counts["reorders_same_family"] += chosen_family == fifo_family
            counts["chosen_on_path"] += rid in critical_paths[chosen_family]
            counts["fifo_on_path"] += fifo in critical_paths[fifo_family]
        for key, flag in keys:
            _, boost = expected(key, now)
            if boost is not None:
                if flag != boost:
                    raise ValueError(f"Admission forecast mismatch for {key} at {now}, expected {boost}")
                counts["admission_keys_checked"] += 1
        counts["admissions_with_choice"] += d["candidate_count"] > 1
        if rid not in first:
            counts["lost_boost_before_first_admission"] += requests[rid]["routing_branch_gap_boosted"] and not d["boosted"]
            counts["gained_boost_before_first_admission"] += not requests[rid]["routing_branch_gap_boosted"] and d["boosted"]
            first.add(rid)
    return dict(counts)
