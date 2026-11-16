"""Prepare a blind human review and reserve unlinked development-independent seeds.

Run `python3 -m review_tasks --help`. Preparation never supplies human labels.
"""

import argparse
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path

from evaluation import write_dataset
from judge import fingerprint
from relationships import evaluate_pairs, prepare_pairs, known_pairs
from storage import connect_database, save_issues


def stable_key(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


def blind_review(dataset, count=20):
    # Round-robin across seeds, with nonnegative examples represented where available.
    queues = []
    for case in dataset['cases']:
        pairs = sorted(case['pairs'], key=lambda p: stable_key((case['seed'], p['candidate'])))
        nonnegative = [p for p in pairs if p['relationship'] != 'unrelated']
        ordered = nonnegative[:1] + [p for p in pairs if p not in nonnegative[:1]]
        queues.append((case['seed'], ordered))
    selected = {}
    while sum(map(len, selected.values())) < count:
        progress = False
        for seed, queue in queues:
            if queue and sum(map(len, selected.values())) < count:
                selected.setdefault(seed, []).append(queue.pop(0)['candidate'])
                progress = True
        if not progress:
            break
    used = set(selected) | {n for values in selected.values() for n in values}
    return {'version': 1, 'kind': 'report_pairs', 'repository': dataset['repository'],
            'query_strategy': dataset.get('query_strategy', 'legacy'),
            'description': 'Blind to existing AI labels and rankings. Read both full reports; enter your own label and reason. The sample is stratified, not representative.',
            'reference_dataset_sha256': fingerprint(dataset),
            'records': [copy.deepcopy(r) for r in dataset['records'] if r['number'] in used],
            'cases': [{'seed': seed, 'reviewer': '', 'pairs': [
                {'candidate': n, 'relationship': 'unreviewed', 'reason': '', 'evidence': []}
                for n in numbers]} for seed, numbers in selected.items()]}


def compare_human(reference, reviewed):
    if reviewed.get('reference_dataset_sha256') != fingerprint(reference):
        raise ValueError('Review must match the original reference dataset.')
    evaluate_pairs(reviewed, 1)  # Enforces reason and named reviewer for filled labels.
    labels = {(c['seed'], p['candidate']): p['relationship']
              for c in reference['cases'] for p in c['pairs']}
    expected_records = {r['number']: r for r in reference['records']}
    if any(r != expected_records.get(r['number']) for r in reviewed['records']):
        raise ValueError('Blind review report text has changed.')
    total = agreement = pending = 0
    confusion = Counter()
    for case in reviewed['cases']:
        for pair in case['pairs']:
            key = case['seed'], pair['candidate']
            if key not in labels:
                raise ValueError('Unknown pair in human review.')
            if pair['relationship'] == 'unreviewed':
                pending += 1
                continue
            total += 1
            agreement += pair['relationship'] == labels[key]
            confusion[labels[key], pair['relationship']] += 1
    return {'reviewed_pairs': total, 'pending_pairs': pending,
            'exact_agreement_with_ai': agreement / total if total else None,
            'confusion': [{'ai': a, 'human': b, 'count': n} for (a, b), n in sorted(confusion.items())],
            'limitations': 'The reviewer must be an actual independent person. A filled reviewer field alone cannot verify independence. Agreement is not truth.'}


def reserve_holdout(dataset, count=8):
    excluded = {c['seed'] for c in dataset['cases']} | {p['candidate'] for c in dataset['cases'] for p in c['pairs']}
    connection = connect_database(':memory:')
    try:
        save_issues(connection, dataset['repository'], dataset['records'])
        links = known_pairs(connection, dataset['repository'], dataset['records'])
        # Exclude endpoints of explicit references in frozen bodies, not just seed side.
        linked = {n for pair in links for n in pair}
        eligible = [r for r in dataset['records'] if r['number'] not in excluded | linked
                    and r['created_at'][:4] >= '2017']
        eligible.sort(key=lambda r: (r['created_at'], r['number']))
        count = min(count, len(eligible))
        if not count:
            raise ValueError('No eligible unlinked seed reports.')
        seeds = [eligible[round(i * (len(eligible) - 1) / max(1, count - 1))]['number'] for i in range(count)]
        result = prepare_pairs(connection, dataset['repository'], seeds, pool_size=10)
    finally:
        connection.close()
    result['review'] = {'split': 'reserved_holdout', 'method': 'Unreviewed', 'independent_human_review': False}
    result['reservation'] = {'reference_dataset_sha256': fingerprint(dataset),
                             'selection': 'Eight evenly spaced creation dates among reports from 2017 onward, excluding every development pair endpoint and every explicit frozen-body link endpoint.',
                             'limitations': 'Unlinked means no reference found in frozen bodies; missing comments may contain links. Semantic duplicates are not ruled out. Corpus text was previously collected; these seed relationships have not been evaluated. Keep labels and results out of tuning.'}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('blind', 'holdout', 'compare'))
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--review', type=Path)
    args = parser.parse_args()
    dataset = json.loads(args.dataset.read_text())
    if args.action == 'compare':
        if not args.review:
            parser.error('compare needs --review')
        print(json.dumps(compare_human(dataset, json.loads(args.review.read_text())), indent=2))
    else:
        if not args.output:
            parser.error('preparation needs a new --output path')
        result = blind_review(dataset) if args.action == 'blind' else reserve_holdout(dataset)
        write_dataset(args.output, result)
        print(f'Saved {len(result["cases"])} cases; all human labels remain unreviewed.')


if __name__ == '__main__':
    main()
