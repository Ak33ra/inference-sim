#!/usr/bin/env python3
"""Check CAAS history and describe depth-over-FIFO family-path alignment.

Usage: verify_caas.py workload.json [--witnesses decisions.json] [--paths paths.json]
       verify_caas.py --self-test

Uses only Python's standard library. Paths describe the observed replay, including
queueing in request durations; they are not a counterfactual speedup estimate.
A send dependency reaches the predecessor's arrival, not its completion. All
latest-event ties are retained. Families with unfinished requests are excluded.
Optional witnesses are JSONL, a JSON list, or an object with a
`changed_admissions` list, each with request_id and fifo_request_id. Witnesses cover only strictly deeper choices within the same arrival band.
An explicit witness file must contain the complete depth-over-FIFO stream.
Without full witnesses, counts describe only
the retained sample and never extrapolate to the aggregate admission count.
"""

import argparse
from collections import Counter, defaultdict
from graphlib import TopologicalSorter
import json
from pathlib import Path


ARRIVAL_BAND_US = 30_000_000
DURATION_BAND_US = 1_000_000


def index_requests(workload):
    rows = workload['requests']
    requests = {r['request_id']: r for r in rows}
    if len(requests) != len(rows):
        raise ValueError('duplicate request_id')
    graph = {}
    for rid, r in requests.items():
        graph[rid] = []
        for edge in r['prerequisites']:
            parent = edge['request_id']
            if parent not in requests:
                raise ValueError(f'{rid}: missing prerequisite {parent}')
            if edge['on'] not in ('send', 'completion'):
                raise ValueError(f'{rid}: unknown prerequisite event {edge["on"]}')
            if requests[parent]['trace_id'] != r['trace_id']:
                raise ValueError(f'{rid}: prerequisite crosses families')
            graph[rid].append(parent)
    return requests, tuple(TopologicalSorter(graph).static_order())


def event_time(request, event):
    return request['arrival_us' if event == 'send' else 'completion_us']


def derive_history(requests, order):
    """Return pre-admission completed-path history, independently of reported keys."""
    histories = {}
    for rid in order:
        r = requests[rid]
        if r['arrival_us'] is None:
            continue
        candidates = []
        for edge in r['prerequisites']:
            pid, event = edge['request_id'], edge['on']
            p = requests[pid]
            at = event_time(p, event)
            if at is None or at > r['arrival_us']:
                raise ValueError(f'{rid}: prerequisite {pid}/{event} not observed at arrival')
            h = histories[pid]
            depth, duration = h['completed_turns'], h['total_e2e_us']
            if event == 'completion':
                depth += 1
                duration += p['completion_us'] - p['arrival_us']
            candidates.append((-depth, -at, pid, event, duration))
        if candidates:
            depth, _, pid, event, duration = min(candidates)
            histories[rid] = dict(completed_turns=-depth, total_e2e_us=duration,
                                  predecessor_id=pid, predecessor_event=event)
        else:
            histories[rid] = dict(completed_turns=0, total_e2e_us=0,
                                  predecessor_id='', predecessor_event='')
    return histories


def realized_critical_paths(requests):
    """Map complete family IDs to request finishes on any realized longest path.

    Traverse the event DAG from all tied last finishes. Arrival takes the latest
    prerequisite event plus the fixed recorded delay. Completion follows arrival
    plus observed E2E. Visiting an arrival alone does not include that request's
    finish. This matters when a child is spawned before its parent finishes.
    """
    families = defaultdict(list)
    for rid, r in requests.items():
        families[r['trace_id']].append(rid)
    paths = {}
    for family, members in families.items():
        if any(requests[rid]['completion_us'] is None for rid in members):
            continue
        last = max(requests[rid]['completion_us'] for rid in members)
        stack = [(rid, 'completion') for rid in members
                 if requests[rid]['completion_us'] == last]
        seen, critical = set(), set()
        while stack:
            rid, event = stack.pop()
            if (rid, event) in seen:
                continue
            seen.add((rid, event))
            r = requests[rid]
            if event == 'completion':
                critical.add(rid)
                stack.append((rid, 'send'))
                continue
            edges = r['prerequisites']
            if edges:
                latest = max(event_time(requests[e['request_id']], e['on']) for e in edges)
                if latest + r['delay_us'] != r['arrival_us']:
                    raise ValueError(f'{rid}: arrival differs from latest prerequisite plus delay')
                stack.extend((e['request_id'], e['on']) for e in edges
                             if event_time(requests[e['request_id']], e['on']) == latest)
        paths[family] = critical
    return paths


def history_key(history):
    depth, duration = history['completed_turns'], history['total_e2e_us']
    divisor = depth * DURATION_BAND_US
    return dict(completed_turns=depth,
                mean_duration_band=(duration + divisor - 1) // divisor if divisor else 0)


def check_witness_keys(witnesses, histories):
    errors, checked = [], Counter()
    for witness in witnesses:
        for prefix in ('', 'fifo_'):
            rid = witness[prefix + 'request_id']
            key = witness.get(prefix + 'key')
            if key is None:
                errors.append(dict(request_id=rid, field=prefix + 'key', expected='CAAS decision key'))
                continue
            expected = history_key(histories[rid])
            entry = key.get('entry_us')
            if entry is not None:
                expected['arrival_band'] = entry // ARRIVAL_BAND_US
            for field, want in expected.items():
                checked[field] += 1
                if key[field] != want:
                    errors.append(dict(request_id=rid, field=field, expected=want, reported=key[field]))
        if witness['request_id'] == witness['fifo_request_id']:
            errors.append(dict(request_id=witness['request_id'], field='chosen_differs_from_fifo'))
            continue
        if 'key' in witness and 'fifo_key' in witness:
            chosen, fifo = witness['key'], witness['fifo_key']
            checked['strictly_deeper_same_band'] += 1
            if (chosen['completed_turns'] <= fifo['completed_turns']
                    or chosen['arrival_band'] != fifo['arrival_band']):
                errors.append(dict(request_id=witness['request_id'], field='strictly_deeper_same_band'))
            def rank(key):
                return (key['arrival_band'], -key['completed_turns'],
                        key['mean_duration_band'], key['entry_sequence'])
            checked['chosen_precedes_fifo'] += 1
            if rank(witness['key']) >= rank(witness['fifo_key']):
                errors.append(dict(request_id=witness['request_id'], field='chosen_precedes_fifo'))
            checked['fifo_entered_before_chosen'] += 1
            if witness['fifo_key']['entry_sequence'] >= witness['key']['entry_sequence']:
                errors.append(dict(request_id=witness['request_id'], field='fifo_entered_before_chosen'))
    return dict(checked=dict(checked), mismatches=errors)


def witness_diagnostics(witnesses, requests, paths):
    """Describe deeper-over-FIFO choices relative to each request's own family path."""
    counts = Counter()
    for witness in witnesses:
        chosen, fifo = witness['request_id'], witness['fifo_request_id']
        if chosen not in requests or fifo not in requests:
            raise ValueError(f'witness refers to unknown request: {chosen}, {fifo}')
        counts['witnesses'] += 1
        if chosen == fifo:
            continue
        counts['swaps'] += 1
        cf, ff = requests[chosen]['trace_id'], requests[fifo]['trace_id']
        scope = 'within_family' if cf == ff else 'cross_family'
        counts[scope] += 1
        if cf not in paths or ff not in paths:
            counts['swaps_without_complete_family_paths'] += 1
            continue
        c, f = chosen in paths[cf], fifo in paths[ff]
        counts[f'{scope}_chosen_{"critical" if c else "noncritical"}_fifo_{"critical" if f else "noncritical"}'] += 1
        counts['chosen_on_own_family_path'] += int(c)
        counts['fifo_on_own_family_path'] += int(f)
    return dict(sorted(counts.items()))


def analyze(workload, witnesses=None):
    requests, order = index_requests(workload)
    histories = derive_history(requests, order)
    paths = realized_critical_paths(requests)
    errors, checked = [], 0
    aggregate = workload.get('research_caas')
    complete_stream = witnesses is not None
    for rid, expected in histories.items():
        reported = requests[rid].get('caas_history')
        if reported is None:
            if aggregate is not None:
                errors.append(dict(request_id=rid, field='caas_history', expected='issued request history', reported=None))
            continue
        checked += 1
        for field, want in expected.items():
            got = reported.get(field, '' if isinstance(want, str) else 0)
            if got != want:
                errors.append(dict(request_id=rid, field=field, expected=want, reported=got))
    summary = dict(requests=len(requests), histories_derived=len(histories),
                   histories_checked=checked, history_mismatches=errors,
                   complete_families=len(paths),
                   families_excluded=len({r['trace_id'] for r in requests.values()}) - len(paths),
                   critical_request_finishes=sum(map(len, paths.values())),
                   history_depth_counts=dict(sorted(Counter(h['completed_turns'] for h in histories.values()).items())))
    if aggregate is not None:
        summary['reported_admissions_summary'] = {k: v for k, v in aggregate.items()
                                                  if k != 'changed_admissions'}
    if witnesses is None and aggregate is not None:
        witnesses = aggregate.get('changed_admissions')
        if witnesses is not None:
            summary['witness_scope'] = 'sampled deeper-over-FIFO choices only; not population counts'
    elif witnesses is not None:
        summary['witness_scope'] = 'complete deeper-over-FIFO stream; excludes duration-only swaps'
    if witnesses is not None:
        summary['witness_diagnostics'] = witness_diagnostics(witnesses, requests, paths)
        summary['witness_key_checks'] = check_witness_keys(witnesses, histories)
        if complete_stream:
            expected_count = aggregate.get('deeper_over_fifo') if aggregate is not None else None
            summary['stream_count_check'] = dict(expected=expected_count, observed=len(witnesses),
                                                 matches=expected_count == len(witnesses))
            if expected_count != len(witnesses):
                summary['witness_key_checks']['mismatches'].append(dict(
                    field='stream_count', expected=expected_count, reported=len(witnesses)))
    else:
        summary['witness_scope'] = 'absent; swap counts omitted'
    return summary, paths


def self_test():
    def row(rid, start, end, edges=(), family='f'):
        return dict(request_id=rid, trace_id=family, arrival_us=start, completion_us=end,
                    delay_us=0, prerequisites=[dict(request_id=p, on=e) for p, e in edges])

    # a completes at 10, fork b/c finish together at 30, join d ends at 40.
    # x spawns at b's arrival and ends at 50, so b's finish is not on x's path.
    rows = [row('a', 0, 10), row('b', 10, 30, [('a', 'completion')]),
            row('c', 10, 30, [('a', 'completion')]),
            row('d', 30, 40, [('b', 'completion'), ('c', 'completion')]),
            row('x', 10, 50, [('b', 'send')])]
    requests, order = index_requests(dict(requests=rows))
    h = derive_history(requests, order)
    assert h['d'] == dict(completed_turns=2, total_e2e_us=30,
                          predecessor_id='b', predecessor_event='completion')
    assert h['x']['completed_turns'] == 1 and h['x']['total_e2e_us'] == 10
    assert realized_critical_paths(requests) == {'f': {'a', 'x'}}
    requests['x']['completion_us'] = 40
    assert realized_critical_paths(requests) == {'f': {'a', 'b', 'c', 'd', 'x'}}
    requests['x']['completion_us'] = 50
    rows.append(row('z', 0, 50, family='g'))
    requests, _ = index_requests(dict(requests=rows))
    diagnostics = witness_diagnostics([dict(request_id='x', fifo_request_id='b'),
                                      dict(request_id='b', fifo_request_id='z')],
                                     requests, realized_critical_paths(requests))
    assert diagnostics['within_family_chosen_critical_fifo_noncritical'] == 1
    assert diagnostics['cross_family_chosen_noncritical_fifo_critical'] == 1
    assert history_key(dict(completed_turns=2, total_e2e_us=2_000_001)) == {
        'completed_turns': 2, 'mean_duration_band': 2}
    witness = dict(request_id='x', fifo_request_id='a',
                   key=dict(arrival_band=0, completed_turns=1, mean_duration_band=1,
                            entry_sequence=2, entry_us=29_999_999),
                   fifo_key=dict(arrival_band=0, completed_turns=0, mean_duration_band=0,
                                 entry_sequence=1, entry_us=0))
    assert not check_witness_keys([witness], h)['mismatches']
    witness['key']['arrival_band'] = 1
    assert check_witness_keys([witness], h)['mismatches']
    witness['key']['arrival_band'] = 0
    witness['key']['completed_turns'] = 0
    assert any(e['field'] == 'strictly_deeper_same_band'
               for e in check_witness_keys([witness], h)['mismatches'])
    instrumented = dict(requests=rows, research_caas=dict(deeper_over_fifo=1))
    summary, _ = analyze(instrumented, [])
    assert summary['history_mismatches'] and not summary['stream_count_check']['matches']
    requests, order = index_requests(instrumented)
    for rid, history in derive_history(requests, order).items():
        requests[rid]['caas_history'] = history
    witness['key']['completed_turns'] = 1
    summary, _ = analyze(instrumented, [witness])
    assert not summary['history_mismatches']
    assert not summary['witness_key_checks']['mismatches']
    assert summary['stream_count_check']['matches']
    # A later shallow prerequisite must not replace a deeper completed history.
    rows.extend([row('late', 0, 45),
                 row('deep_join', 45, 55, [('d', 'completion'), ('late', 'completion')])])
    requests, order = index_requests(dict(requests=rows))
    assert derive_history(requests, order)['deep_join']['predecessor_id'] == 'd'
    # Equal depth selects the later event, before lexical ID.
    rows.extend([row('later_join', 50, 60, [('b', 'completion'), ('x', 'completion')])])
    requests, order = index_requests(dict(requests=rows))
    assert derive_history(requests, order)['later_join']['predecessor_id'] == 'x'
    rows[1]['caas_history'] = dict(completed_turns=99)
    summary, _ = analyze(dict(requests=rows))
    assert summary['history_mismatches']
    print('self-test passed: fork/join ties, send ancestry, history mismatch, within/cross-family swaps')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workload', nargs='?', type=Path)
    parser.add_argument('--witnesses', type=Path, help='complete depth-over-FIFO decision stream')
    parser.add_argument('--paths', type=Path, help='write sorted critical request IDs by family')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        self_test()
    if args.workload is None:
        if not args.self_test:
            parser.error('workload is required unless --self-test is used')
        return
    witnesses = None
    if args.witnesses:
        raw = args.witnesses.read_text()
        try:
            witnesses = json.loads(raw)
        except json.JSONDecodeError:
            witnesses = [json.loads(line) for line in raw.splitlines() if line.strip()]
        if isinstance(witnesses, dict):
            witnesses = witnesses.get('changed_admissions', [witnesses])
    summary, paths = analyze(json.loads(args.workload.read_text()), witnesses)
    if args.paths:
        args.paths.write_text(json.dumps({f: sorted(ids) for f, ids in sorted(paths.items())}, indent=2) + '\n')
    print(json.dumps(summary, indent=2))
    if summary['history_mismatches'] or summary.get('witness_key_checks', {}).get('mismatches'):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
