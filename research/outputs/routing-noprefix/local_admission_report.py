#!/usr/bin/env python3
"""Verify and summarize local admission experiments against same-rate FCFS runs."""
import argparse
import bisect
from collections import defaultdict
import csv
import json
import math
import re
import statistics
from pathlib import Path
from urllib.parse import unquote

RATE = 0.21797
TOTALS = dict(families=186, sessions=2206, requests=56521,
              prompt_tokens=2666484836, output_tokens=9678282, zero_output_requests=0)
METRICS = ('mean', 'median', 'p99', 'mean_family_s', 'batch_s', 'engine_batch_s')


def denominators():
    data = Path(__file__).resolve().parents[1] / 'optrouting' / 'data-prefix'
    result = {}
    for path in (data / 'root_e2e.csv', data / 'oolong' / 'root_e2e.csv'):
        with path.open() as stream:
            for row in csv.DictReader(stream):
                key, value = row['family'], float(row['root_median_s'])
                assert key not in result and math.isfinite(value) and value > 0
                result[key] = value
    assert len(result) == TOTALS['families']
    return result


def read_cell(path, seed, optimal, reference=None, rate=RATE):
    """Return trimmed family records, clocks, and immutable workload identity."""
    workload, metrics, verification = [json.loads((path / name).read_bytes())
        for name in ('workload.json', 'metrics.json', 'verification.json')]
    arrivals = dict(mode='poisson', rate_per_s=rate, seed=seed)
    assert verification['verified'] and verification['source_totals'] == TOTALS, path
    assert verification['dependency_edges'] == 58354, path
    assert verification['arrivals'] == workload['arrivals'] == arrivals, path
    assert workload['complete'] and workload['accounting_match'] and workload['engine_available'], path
    assert workload['selected'] == workload['source']['included'] == TOTALS, path
    assert sum(workload['states'].values()) == workload['states']['completed'] == TOTALS['requests'], path
    assert workload['engine'] == dict(completed_requests=TOTALS['requests'],
        prompt_tokens=TOTALS['prompt_tokens'], output_tokens=TOTALS['output_tokens']), path
    assert metrics['completed_requests'] == metrics['injected_requests'] == TOTALS['requests'], path
    assert metrics['total_input_tokens'] == TOTALS['prompt_tokens'], path
    assert metrics['total_output_tokens'] == TOTALS['output_tokens'], path
    for key in ('still_queued', 'still_running', 'dropped_unservable', 'length_capped_requests', 'timed_out_requests'):
        assert metrics[key] == 0, (path, key)
    requests = metrics['requests']
    assert len(requests) == len({r['requestID'] for r in requests}) == TOTALS['requests'], path
    assert all(r['e2e_ms'] > 0 for r in requests), path
    families = sorted(workload['families'], key=lambda f: (f['birth_us'], f['trace_id']))
    assert len(families) == len(optimal) and {f['trace_id'] for f in families} == optimal.keys(), path
    identity = [(f['trace_id'], f['birth_us'], f['arrival_us'], f['origin_ms'], f['states']['completed'])
                for f in families]
    # Objectives can change the manifest digest; verify arrivals and request/token identities instead.
    request_identity = {r['requestID']: (r['num_prefill_tokens'], r['output_tokens']) for r in requests}
    identity = (identity, request_identity)
    if reference is not None:
        assert identity == reference, ('workload or arrival mismatch', path)
    records = []
    for rank, family in enumerate(families):
        elapsed = family['completion_us'] - family['birth_us']
        assert elapsed == family['makespan_us'] and elapsed > 0, (path, family['trace_id'])
        assert sum(family['states'].values()) == family['states']['completed'], path
        records.append(dict(family=family['trace_id'], rank=rank, arrival_s=family['birth_us'] / 1e6,
            optimal_s=optimal[family['trace_id']], e2e_s=elapsed / 1e6,
            slowdown=elapsed / 1e6 / optimal[family['trace_id']]))
    assert max(f['completion_us'] for f in families) <= workload['end_us'], path
    clocks = dict(batch_s=(max(f['completion_us'] for f in families) - families[0]['birth_us']) / 1e6,
                  engine_batch_s=metrics['vllm_estimated_duration_s'])
    return records[18:-18], clocks, identity


def admission_competition(metrics, policy, seed):
    """Strict positive wait intervals avoid same-tick arrival ordering assumptions."""
    summary = dict(policy=policy, seed=seed, preemptions=metrics['preemption_count'],
        admission_groups=0, groups_with_overlapping_arrival_to_admission_intervals=0,
        groups_with_overlapping_intervals_ending_at_tick=0, groups_with_intervals_ending_after_tick=0,
        max_overlapping_family_intervals=0, skipped_preempting=bool(metrics['preemption_count']))
    if metrics['preemption_count']:
        return summary
    by_family = defaultdict(list)
    for request in metrics['requests']:
        arrival = round(request['arrived_at'] * 1e6)
        admission = arrival + round(request['scheduling_delay_ms'] * 1e3)
        assert admission >= arrival
        family = unquote(request['requestID'].rsplit('/', 1)[0])
        by_family[request['handled_by'], family].append((arrival, admission))
    for intervals in by_family.values():
        groups = defaultdict(list)
        for arrival, admission in intervals:
            groups[admission].append(arrival)
        starts = sorted(a for a, b in intervals if a < b)
        ends = sorted(b for a, b in intervals if a < b)
        for tick, arrivals in groups.items():
            # Starts strictly before tick; intervals ending exactly at tick remain ready.
            ready = bisect.bisect_left(starts, tick) - bisect.bisect_left(ends, tick)
            coadmitted = sum(arrival < tick for arrival in arrivals)
            left = ready - coadmitted
            assert left >= 0
            summary['admission_groups'] += 1
            summary['groups_with_overlapping_intervals_ending_at_tick'] += coadmitted >= 2
            summary['groups_with_intervals_ending_after_tick'] += left > 0
            summary['groups_with_overlapping_arrival_to_admission_intervals'] += coadmitted >= 2 or left > 0
            summary['max_overlapping_family_intervals'] = max(summary['max_overlapping_family_intervals'], ready)
    return summary


def reorder_evidence(path, policy, seed):
    """Queue-stage observations, matched to recorded admissions without causal inference."""
    metrics = json.loads((path / 'metrics.json').read_bytes())
    requests = {r['requestID']: r for r in metrics['requests']}
    oracle = json.loads((path.parents[1] / 'sidecars' / f'{policy}.json').read_bytes())
    pattern = re.compile(r'research-family-order reorder clock_us=(\d+) family_rank=(\d+) '
        r'candidates=(\d+) previous_request=("[^"\n]*") selected_request=("[^"\n]*") '
        r'previous_slack_us=(\d+) selected_slack_us=(\d+)')
    rows = []
    log = (path / 'run.log').read_text()
    messages = []
    for line in log.splitlines():
        # logrus TextFormatter escapes quotes inside its msg="..." field.
        quoted = re.search(r'msg=("(?:[^"\\]|\\.)*")', line)
        messages.append(json.loads(quoted[1]) if quoted else line)
    normalized = '\n'.join(messages)
    assert 'Policy config: scheduler=research-family-order, preemption=fcfs' in normalized, path
    matches = list(pattern.finditer(normalized))
    assert len(matches) == normalized.count('research-family-order reorder'), ('unparsed telemetry', path)
    for match in matches:
        clock, family, candidates = map(int, match.group(1, 2, 3))
        previous, selected = map(json.loads, match.group(4, 5))
        assert oracle[previous] == [family, int(match[6])] and oracle[selected] == [family, int(match[7])]
        old, new = requests[previous], requests[selected]
        assert old['handled_by'] == new['handled_by']
        assert int(match[7]) < int(match[6]) and candidates > 1
        old_admit = round(old['arrived_at'] * 1e6 + old['scheduling_delay_ms'] * 1e3)
        new_admit = round(new['arrived_at'] * 1e6 + new['scheduling_delay_ms'] * 1e3)
        outcome = ('preemption_ambiguous' if metrics['preemption_count'] else
                   'selected_now_previous_later' if new_admit == clock < old_admit else
                   'same_batch_clock' if new_admit == old_admit == clock else
                   'neither_admitted_at_observation' if min(new_admit, old_admit) > clock else
                   'other')
        rows.append(dict(policy=policy, seed=seed, clock_us=clock, replica=old['handled_by'],
            family_rank=family, candidates=candidates, previous_request=previous,
            selected_request=selected, previous_slack_us=int(match[6]), selected_slack_us=int(match[7]),
            previous_recorded_admit_us=old_admit, selected_recorded_admit_us=new_admit, outcome=outcome))
    summary = dict(policy=policy, seed=seed, observed_queue_reorders=len(rows),
        families_with_observed_reorders=len({r['family_rank'] for r in rows}),
        preemptions=metrics['preemption_count'])
    for outcome in ('selected_now_previous_later', 'same_batch_clock',
                    'neither_admitted_at_observation', 'other', 'preemption_ambiguous'):
        summary[outcome] = sum(r['outcome'] == outcome for r in rows)
    return summary, rows


def summarize(policy, seed, records, clocks):
    values = [r['slowdown'] for r in records]
    return dict(policy=policy, seed=seed, kept=len(records), mean=statistics.fmean(values),
        median=statistics.median(values), p99=statistics.quantiles(values, n=100, method='inclusive')[98],
        mean_family_s=statistics.fmean(r['e2e_s'] for r in records),
        **{key: statistics.fmean(c[key] for c in clocks) for key in ('batch_s', 'engine_batch_s')})


def changes(rows):
    baseline = next(row for row in rows if row['policy'] == 'fcfs')
    for row in rows:
        for key in METRICS:
            row[key + '_change_pct_vs_fcfs'] = 100 * (row[key] / baseline[key] - 1)


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def queue_observations(path, metrics, records, policy, seed, rate):
    """Keep native admission counters separate from one-second gauge samples."""
    steps, seconds = [], []
    prefix = 'BLIS_RESEARCH_QUEUE '
    for line in (path / 'run.log').read_text().splitlines():
        if line.startswith(prefix):
            observation = json.loads(line[len(prefix):])
            histogram = [(tuple(map(int, key.split(','))), count)
                         for key, count in observation['joint_histogram'].items()]
            assert all(wait >= 0 and admitted > 0 and count > 0
                       for (wait, admitted), count in histogram), path
            assert sum(count for _, count in histogram) == observation['admission_steps'], path
            assert sum(admitted * count for (_, admitted), count in histogram) == observation['admitted_requests'], path
            for depth in (1, 2, 4):
                assert sum(count for (wait, _), count in histogram if wait >= depth) == observation[f'wait_ge_{depth}'], path
            assert sum(count for (wait, admitted), count in histogram if wait > admitted) == observation['wait_gt_admitted_steps'], path
            assert max((wait for (wait, _), _ in histogram), default=0) == observation['peak_wait'], path
            steps.append(dict(policy=policy, seed=seed, rate_per_s=rate,
                instance=observation['instance'], window='full_replay',
                **{key: observation[key] for key in ('admission_steps', 'wait_ge_1', 'wait_ge_2',
                    'wait_ge_4', 'wait_gt_admitted_steps', 'peak_wait', 'admitted_requests')}))
    if steps:
        assert len(steps) == len({row['instance'] for row in steps}) == 8, path
    series = metrics.get('server_series')
    if series:
        assert series['interval_s'] == 1, ('queue report requires one-second series', path)
        assert len(series['engines']) == len({engine['id'] for engine in series['engines']}) == 8, path
        start, end = records[0]['arrival_s'], records[-1]['arrival_s']
        for engine in series['engines']:
            values = engine['num_requests_waiting_last']
            assert len(values) == engine['bins'], path
            assert all(value >= 0 and value == int(value) for value in values), path
            # BuildServerSeries includes the final (possibly zero-width) partial bin.
            full = values[:-1]
            retained = [value for index, value in enumerate(full) if start <= index + 1 <= end]
            for window, samples in (('full_replay', full), ('retained_family_arrivals', retained)):
                assert samples, (path, window)
                seconds.append(dict(policy=policy, seed=seed, rate_per_s=rate,
                    instance=engine['id'], window=window, engine_seconds=len(samples),
                    wait_ge_1=sum(value >= 1 for value in samples),
                    wait_ge_2=sum(value >= 2 for value in samples),
                    wait_ge_4=sum(value >= 4 for value in samples), peak_wait=max(samples)))
    return steps, seconds


def write_queue_reports(out, steps, seconds, seeds):
    for name, rows, denominator in (('queue-admission-steps', steps, 'admission_steps'),
                                     ('queue-second-samples', seconds, 'engine_seconds')):
        if not rows:
            continue
        grouped = defaultdict(list)
        for row in rows:
            grouped[row['policy'], row['window']].append(row)
        pooled = []
        for (policy, window), members in grouped.items():
            assert {row['seed'] for row in members} == set(seeds), ('partial queue coverage', policy, window)
            total = dict(policy=policy, seed=','.join(map(str, seeds)), rate_per_s=members[0]['rate_per_s'],
                         instance='all', window=window)
            for key in members[0]:
                if key not in total:
                    total[key] = (max if key == 'peak_wait' else sum)(row[key] for row in members)
            pooled.append(total)
        for row in rows + pooled:
            for key in ('wait_ge_1', 'wait_ge_2', 'wait_ge_4', 'wait_gt_admitted_steps'):
                if key in row:
                    row[key + '_pct'] = 100 * row[key] / row[denominator] if row[denominator] else 0
        write_csv(out / f'{name}.csv', rows)
        write_csv(out / f'{name}-pooled.csv', pooled)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--baseline-root', type=Path, help='Archived default-rate factorial runs; used only when same-root runs are absent')
    parser.add_argument('--rate', type=float, default=RATE)
    parser.add_argument('--seeds', nargs='+', type=int, default=list(range(42, 47)))
    parser.add_argument('--policies', nargs='*', choices=['size', 'hierarchical'], default=['size', 'hierarchical'],
                        help='local policies to compare with FCFS; pass --policies alone for FCFS only')
    parser.add_argument('--include-router-both', action='store_true')
    args = parser.parse_args()
    optimal = denominators()
    labels = ['fcfs'] + args.policies + (['router-both'] if args.include_router_both else [])
    collected = {label: ([], []) for label in labels}
    per_seed, family_rows, evidence_counts, evidence_rows, competition = [], [], [], [], []
    queue_steps, queue_seconds = [], []
    for seed in args.seeds:
        reference = None
        group = []
        for label in labels:
            path = args.root / 'runs' / f'{label}-s{seed}'
            if not path.exists() and label in ('fcfs', 'router-both'):
                assert args.rate == RATE and args.baseline_root is not None, ('missing same-rate run', path)
                archived = 'ctrl-uniform' if label == 'fcfs' else 'crit-2-3-mar-a2-w1'
                path = args.baseline_root / 'work' / 'runs' / f'{archived}-pw2-r{RATE}-s{seed}'
            records, clocks, identity = read_cell(path, seed, optimal, reference, args.rate)
            if label == 'fcfs':
                reference = identity
            if label in args.policies:
                counts, observations = reorder_evidence(path, label, seed)
                evidence_counts.append(counts)
                evidence_rows.extend(observations)
            metrics = json.loads((path / 'metrics.json').read_bytes())
            competition.append(admission_competition(metrics, label, seed))
            steps, seconds = queue_observations(path, metrics, records, label, seed, args.rate)
            queue_steps.extend(steps)
            queue_seconds.extend(seconds)
            collected[label][0].extend(records)
            collected[label][1].append(clocks)
            family_rows.extend(dict(policy=label, seed=seed, **row) for row in records)
            group.append(summarize(label, seed, records, [clocks]))
        changes(group)
        per_seed.extend(group)
    pooled = [summarize(label, ','.join(map(str, args.seeds)), *collected[label]) for label in labels]
    changes(pooled)
    out = args.root / 'results'
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / 'per-seed.csv', per_seed)
    write_csv(out / 'pooled.csv', pooled)
    write_csv(out / 'families.csv', family_rows)
    write_csv(out / 'admission-competition.csv', competition)
    write_queue_reports(out, queue_steps, queue_seconds, args.seeds)
    if evidence_counts:
        write_csv(out / 'reorder-counts.csv', evidence_counts)
    if evidence_rows:
        write_csv(out / 'reorder-observations.csv', evidence_rows)
    (out / 'methodology.json').write_text(json.dumps(dict(
        arrival_rate_per_s=args.rate,
        queue_admission_steps='Full replay, per engine steps admitting at least one waiting request; depth immediately before FormBatch. Peak is over admission-bearing steps only. Admitted requests includes resumed admissions, not unique requests. Wait greater than admitted does not establish eligibility of remaining waiters. Pool by summing counters across replicas and seeds; no family trimming.',
        queue_seconds='One-second endpoint bins from per-engine num_requests_waiting_last; step-end gauge held between scheduler steps, not all admission opportunities. Retained-arrival window runs from first to last retained family arrival, inclusive; trim is by FAMILY, not requests or seconds. Full-replay window uses complete one-second bins only. Pool across engines and seeds; max is maximum sampled depth.',
        denominator='Committed optrouting/data-prefix root_e2e.csv and oolong/root_e2e.csv root_median_s',
        trimming='First and last 18 families by (birth_us, trace_id) per seed; 150 retained',
        pooling='Concatenate retained families; inclusive quantile p99; arithmetic mean of untrimmed seed batch clocks',
        batch_s='Last family completion minus first family birth',
        engine_batch_s='metrics.vllm_estimated_duration_s',
        percent_change='100 * (policy / FCFS - 1); negative is better',
        competition='Per (replica, family, admission tick), count arrival < tick <= admission intervals; same-tick coadmitted and left-waiting groups may overlap. Skip any preempting run. The interval includes rendering and tokenization before a request joins the replica queue. It measures overlap from arrival, not waiting-queue occupancy.',
        evidence='Unique directed same-family pair reversals observed at queue ordering, per scheduler instance',
        evidence_limitations='Not total ready opportunities or causal policy effects. Admission clocks derived from arrived_at + scheduling_delay_ms. '
            'Equal clocks do not establish ordering within a batch. Runs with preemptions are ambiguous because scheduling delay is overwritten. '
            'A selected-now/previous-later observation establishes different admission clocks for that observed pair, not a counterfactual benefit.'
    ), indent=2) + '\n')
    print((out / 'pooled.csv').read_text(), end='')


if __name__ == '__main__':
    main()
