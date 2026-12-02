"""Agreement and BM25→judge reranking, with explicit coverage denominators."""

from collections import Counter

from judge import LABELS, fingerprint, recheck_saved_judgment
from relationships import evaluate_pairs, rank_reports


PRIORITY = {'recurrence': 0, 'same_cause': 0, 'shared_symptoms': 1, 'uncertain': 2, 'unrelated': 3}


def retrieval_scores(numbers, labels, k):
    positives = {n for n, label in labels.items() if label in ('same_cause', 'recurrence')}
    unresolved = sum(labels.get(n, 'unreviewed') in ('unreviewed', 'uncertain', 'shared_symptoms') for n in numbers)
    hits = len(set(numbers) & positives)
    return {'returned': numbers, 'unresolved_reference_labels': unresolved,
            'causal_precision_at_k': hits / k if not unresolved and numbers else None,
            'labeled_causal_recall_at_k': hits / len(positives) if positives else None}


def evaluate_judge(dataset, run, k=5):
    evaluate_pairs(dataset, k)
    if (run.get('kind') != 'pair_judge_run' or run.get('version') != 1
            or run.get('dataset_sha256') != fingerprint(dataset)):
        raise ValueError('Judge run must match this exact frozen dataset.')
    if run.get('dry_run'):
        raise ValueError('A dry run has no model judgments to evaluate.')
    pool_size = run.get('retrieval_pool')
    if type(pool_size) is not int or pool_size < k:
        raise ValueError('The reranking pool must be at least k.')
    records = {r['number']: r for r in dataset['records']}
    reference = {(case['seed'], p['candidate']): p['relationship']
                 for case in dataset['cases'] for p in case['pairs']}
    pools = {}
    for case in dataset['cases']:
        _, ranked, _ = rank_reports(dataset['records'], dataset['repository'], records[case['seed']],
                                    pool_size, 1.0, dataset.get('query_strategy', 'legacy'))
        pools[case['seed']] = [r['number'] for r in ranked]
    permitted = set(reference) | {(seed, n) for seed, pool in pools.items() for n in pool}
    predictions = {}
    counts, confusion = Counter(), {label: Counter() for label in LABELS}
    for entry in run.get('predictions', []):
        key = entry['seed'], entry['candidate']
        if key in predictions or key not in permitted:
            raise ValueError('Judge run contains a duplicate or unexpected pair.')
        judgment = entry.get('judgment')
        if not isinstance(judgment, dict) or judgment.get('relationship') not in LABELS:
            raise ValueError('Run entry is missing a valid judgment.')
        if judgment.get('packet_sha256') != fingerprint(entry['packet']):
            raise ValueError('Judgment evidence packet has changed.')
        judgment = recheck_saved_judgment(judgment, entry['packet'])
        predictions[key] = judgment
        counts['judged_pairs'] += 1
        counts['invalid_citations'] += len(judgment['invalid_citations'])
        counts['citations'] += len(judgment['citations']) + len(judgment['invalid_citations'])
        counts['pairs_with_invalid_citations'] += bool(judgment['invalid_citations'])
        counts['gated_to_uncertain'] += bool(judgment['validation_issues'])
        counts['abstentions'] += judgment['relationship'] == 'uncertain'
        label = reference.get(key, 'unreviewed')
        if label != 'unreviewed':
            counts['pairs_with_reference_labels'] += 1
            counts['exact_agreements'] += judgment['relationship'] == label
            confusion[label][judgment['relationship']] += 1
        if label == 'unrelated':
            counts['reference_unrelated_pairs'] += 1
            counts['causal_claims_on_reference_unrelated'] += judgment['relationship'] in ('same_cause', 'recurrence')
    cases = []
    for case in dataset['cases']:
        seed, pool = case['seed'], pools[case['seed']]
        labels = {p['candidate']: p['relationship'] for p in case['pairs']}
        missing = [n for n in pool if (seed, n) not in predictions]
        reranked = sorted(pool, key=lambda n: (PRIORITY[predictions[seed, n]['relationship']], pool.index(n))) if not missing else None
        cases.append({'seed': seed, 'candidate_pool': pool, 'missing_judgments': missing,
                      'bm25': retrieval_scores(pool[:k], labels, k),
                      'bm25_then_judge': retrieval_scores(reranked[:k], labels, k) if reranked is not None else None})
    # Paired comparison only: different subsets can make methods incomparable.
    comparable = [c for c in cases if c['bm25_then_judge'] is not None
                  and c['bm25']['causal_precision_at_k'] is not None
                  and c['bm25_then_judge']['causal_precision_at_k'] is not None]
    n = counts['pairs_with_reference_labels']
    return {'kind': 'judge_evaluation', 'model': run.get('model'), 'k': k,
            'reference_review': dataset.get('review'), 'counts': dict(counts),
            'label_agreement': counts['exact_agreements'] / n if n else None,
            'invalid_citation_rate': counts['invalid_citations'] / counts['citations'] if counts['citations'] else None,
            'confusion_matrix': {label: dict(confusion[label]) for label in LABELS},
            'reranking': {'comparable_cases': len(comparable),
                         **{method: sum(c[method]['causal_precision_at_k'] for c in comparable) / len(comparable)
                            if comparable else None for method in ('bm25', 'bm25_then_judge')}},
            'cases': cases,
            'limitations': 'Agreement with supplied annotations is not independent accuracy. Invalid citations detect fabricated/mismatched excerpts, not all unsupported causal claims. Precision comparisons use only the same fully judged and decisively labeled cases. Reranking cannot recover a report outside its BM25 pool. All accepted model labels remain provisional.'}
