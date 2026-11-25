"""Independently replay native local-SPLIT decisions against workload and metrics."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def indexed(rows, key):
    result = {row[key]: row for row in rows}
    require(len(result) == len(rows), f"duplicate {key}")
    return result


def verify_audit(audit, oracle, work, metrics):
    require(audit["policy"] == "native-local-request-split-steal", "wrong audit policy")
    requests = indexed(work["requests"], "request_id")
    engine = indexed(metrics["requests"], "requestID")
    require(requests.keys() == engine.keys() == oracle["requests"].keys(), "request coverage differs")
    instances = {f"instance_{i}" for i in range(8)}
    queues = {instance: set() for instance in instances}
    routed, ready, owner, first, last, service, arrival = {}, {}, {}, {}, {}, {}, {}
    preempts, kinds, route_counts, served_counts = Counter(), Counter(), Counter(), Counter()
    choice_counts = Counter()
    previous_time = -1
    max_candidates = Counter()
    decisions, releases = {}, {}
    routing_load = {instance: 0 for instance in instances - {"instance_0"}}
    routing_ties = 0
    has_routing = any(e["kind"] == "route_decision" for e in audit["events"])
    renderers = {}
    for endpoint in audit.get("renderers", []):
        require(endpoint["instance"] not in renderers and endpoint["instance"] in instances,
                "duplicate/unknown renderer")
        require(endpoint["api_servers"] >= 1 and endpoint["workers"] >= 0, "invalid renderer dimensions")
        renderers[endpoint["instance"]] = {"config": endpoint, "next": 0, "rendered": 0, "wait_us": 0,
            "free": [[0] * endpoint["workers"] for _ in range(endpoint["api_servers"])]}
    if renderers:
        require(renderers.keys() == instances, "renderer endpoint coverage differs")
    prepared_at = {}
    for sequence, event in enumerate(audit["events"]):
        ident, at, kind, instance = (event[k] for k in ("request_id", "at_us", "kind", "instance"))
        context = f"event {sequence} {kind} {ident} at {at}"
        require(ident in requests and instance in instances, f"{context}: unknown request/instance")
        require(at >= previous_time, f"{context}: time regressed from {previous_time}")
        previous_time = at
        row, ref = requests[ident], oracle["requests"][ident]
        shape = oracle["shapes"][ref["shape"]]
        require(ref["runtime_session_id"] == row["trace_id"] + "/" + row["session_id"] and
                ref["step"] == row["step"] and row["prompt_tokens"] == shape["input_tokens"] and
                row["output_tokens"] == shape["output_tokens"], f"{context}: oracle identity/shape differs")
        require(event["service_us"] == shape["service_us"] > 0 and
                event["arrival_us"] == row["arrival_us"] <= at <= row["completion_us"],
                f"{context}: service/arrival/completion differs")
        service[ident], arrival[ident] = shape["service_us"], row["arrival_us"]
        kinds[kind] += 1
        if kind == "route_decision":
            require(ident not in decisions and instance in routing_load,
                    f"{context}: duplicate/direct stealer decision")
            require(routing_load[instance] == min(routing_load.values()),
                    f"{context}: JSQ chose load {routing_load[instance]}, minimum {min(routing_load.values())}")
            scores = event["scores"]
            require(scores.keys() == routing_load.keys() and scores[instance] == max(scores.values()),
                    f"{context}: native score coverage/maximum differs")
            for left in routing_load:
                for right in routing_load:
                    require((routing_load[left] < routing_load[right]) == (scores[left] > scores[right]) and
                            (routing_load[left] == routing_load[right]) == (scores[left] == scores[right]),
                            f"{context}: native score order differs from effective loads")
            routing_ties += sum(load == routing_load[instance] for load in routing_load.values()) > 1
            decisions[ident] = event
            routing_load[instance] += 1
        elif kind == "routing_release":
            require(ident in decisions and ident not in releases and instance == decisions[ident]["instance"],
                    f"{context}: missing/duplicate routing credit")
            reason = event["release_reason"]
            if reason == "steal":
                require(ident in first and first[ident]["kind"] == "steal" and at == first[ident]["at_us"],
                        f"{context}: release lacks same-time steal")
            else:
                require(reason == "completion" and ident in first and first[ident]["kind"] != "steal" and
                        at == row["completion_us"], f"{context}: release lacks actual ordinary completion")
            require(routing_load[instance] > 0, f"{context}: negative routing credit")
            routing_load[instance] -= 1
            releases[ident] = event
        elif kind == "route":
            require(ident not in routed and instance != "instance_0", f"{context}: duplicate/direct stealer route")
            if has_routing:
                require(ident in decisions and decisions[ident]["instance"] == instance,
                        f"{context}: dispatch differs from routing decision")
            routed[ident] = event
            owner[ident] = instance
            route_counts[instance] += 1
            if renderers:
                renderer = renderers[instance]
                start = at
                if renderer["config"]["workers"]:
                    threads = renderer["free"][renderer["next"]]
                    renderer["next"] = (renderer["next"] + 1) % len(renderer["free"])
                    worker = min(range(len(threads)), key=threads.__getitem__)
                    start = max(at, threads[worker])
                    threads[worker] = start + shape["preparation_us"]
                    renderer["rendered"] += 1
                    renderer["wait_us"] += start - at
                prepared_at[ident] = start + shape["preparation_us"]
        elif kind == "ready":
            require(ident in routed and ident not in ready and instance == owner[ident],
                    f"{context}: missing route, duplicate ready, or wrong donor")
            require(at >= routed[ident]["at_us"] + shape["preparation_us"],
                    f"{context}: ready before isolated preparation service finished")
            if renderers:
                require(at == prepared_at[ident], f"{context}: native renderer FIFO readiness differs")
            ready[ident] = event
            queues[instance].add(ident)
        elif kind == "preempt":
            require(ident in first and owner[ident] == instance and ident not in queues[instance],
                    f"{context}: preemption without active ownership")
            preempts[ident] += 1
            queues[instance].add(ident)
        elif kind in ("admit", "steal"):
            require(ident in ready and at >= ready[ident]["at_us"], f"{context}: admitted before ready")
            old_owner = owner[ident]
            require(ident in queues[old_owner], f"{context}: admitted request is not waiting")
            is_first = ident not in first
            require(event.get("first_admission", False) == is_first, f"{context}: first admission flag differs")
            require(event["from_instance"] == old_owner, f"{context}: donor differs")
            largest = instance == "instance_0"
            candidates = set(queues[instance])
            if largest:
                for donor in instances - {"instance_0"}:
                    candidates.update(r for r in queues[donor] if r not in first)
            key = lambda rid: ((-1 if largest else 1) * service[rid], arrival[rid], rid)
            expected = min(candidates, key=key) if candidates else None
            require(ident == expected, f"{context}: chose {ident}, expected {expected} from {len(candidates)}")
            require(event["candidate_head_id"] == expected and event["candidate_count"] == len(candidates) and
                    event["candidate_min_service_us"] == min(service[r] for r in candidates) and
                    event["candidate_max_service_us"] == max(service[r] for r in candidates),
                    f"{context}: candidate evidence differs from replay")
            role = "stealer" if largest else "normal"
            max_candidates[role] = max(max_candidates[role], len(candidates))
            if len(candidates) > 1:
                choice_counts[role] += 1
            if kind == "steal":
                require(largest and old_owner != instance and is_first, f"{context}: stealing started/owned work")
            else:
                require(old_owner == instance, f"{context}: admission silently moved work")
            queues[old_owner].remove(ident)
            owner[ident] = instance
            first.setdefault(ident, event)
            last[ident] = event
        else:
            raise ValueError(f"{context}: unsupported event kind")

    require(not any(queues.values()), "unfinished waiting requests")
    require(requests.keys() == routed.keys() == ready.keys() == first.keys(), "unaccounted requests")
    if has_routing:
        require(requests.keys() == decisions.keys() == releases.keys() and not any(routing_load.values()),
                "unaccounted routing credit")
    require(sum(preempts.values()) == metrics["preemption_count"], "preemption audit/metrics count differs")
    for ident, row in requests.items():
        metric = engine[ident]
        require(metric["handled_by"] == owner[ident], f"{ident}: serving destination differs")
        # Native metrics record the most recent scheduling time after preemption.
        require(abs(metric["scheduling_delay_ms"] * 1000 - (last[ident]["at_us"] - row["arrival_us"])) < 1e-5,
                f"{ident}: scheduling time differs")
        require(row["state"] == "completed", f"{ident}: request not completed")
        served_counts[owner[ident]] += 1
    require(metrics["completed_requests"] == len(requests), "completed count differs")
    for key in ("still_queued", "still_running", "dropped_unservable", "timed_out_requests"):
        require(metrics[key] == 0, f"nonzero {key}")
    require(metrics["total_input_tokens"] == sum(r["prompt_tokens"] for r in requests.values()), "input tokens differ")
    require(metrics["total_output_tokens"] == sum(r["output_tokens"] for r in requests.values()), "output tokens differ")
    require(served_counts["instance_0"] == kinds["steal"], "stealer serving count differs from steals")
    for renderer in renderers.values():
        require(renderer["config"]["rendered"] == renderer["rendered"] and
                renderer["config"]["wait_us"] == renderer["wait_us"], "renderer work accounting differs")
    return {"requests": len(requests), "direct_routes_to_stealer": 0,
            "events": dict(sorted(kinds.items())), "stolen_requests": kinds["steal"],
            "preemptions": sum(preempts.values()), "routes_by_instance": dict(sorted(route_counts.items())),
            "served_by_instance": dict(sorted(served_counts.items())),
            "choices_among_multiple_candidates": dict(sorted(choice_counts.items())),
            "maximum_candidates": dict(sorted(max_candidates.items())),
            "all_candidate_choices_match": True, "all_candidate_counts_match": True,
            "all_serving_destinations_match": True, "all_events_causal": True,
            "renderer_fifo_verified": bool(renderers), "native_jsq_loads_verified": has_routing,
            "jsq_decisions": len(decisions), "jsq_tied_minimum_decisions": routing_ties,
            "routing_release_reasons": dict(sorted(Counter(e["release_reason"] for e in releases.values()).items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("oracle", type=Path)
    parser.add_argument("--audit", default="steals.json")
    args = parser.parse_args()
    read = lambda path: json.loads(path.read_text())
    try:
        result = verify_audit(read(args.run / args.audit), read(args.oracle),
                              read(args.run / "workload.json"), read(args.run / "metrics.json"))
        require(result["native_jsq_loads_verified"], "native JSQ decision/release evidence missing")
        require(result["renderer_fifo_verified"], "renderer configuration/accounting evidence missing")
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"local split verification failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
