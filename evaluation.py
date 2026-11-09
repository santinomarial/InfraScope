"""Frozen retrieval examples and explicit human judgments, without an LLM judge."""

import json

from github import normalize_repository
from retrieval import query_expression, search_issues
from storage import connect_database, find_issues, save_issues


LABELS = {'unreviewed', 'relevant', 'irrelevant', 'uncertain'}


def prepare_dataset(connection, repo, queries):
    """Snapshot the whole stored repository so both methods search identical data."""
    for query in queries:
        query_expression(query)
    rows = connection.execute(
        'SELECT * FROM issues WHERE repository = ? ORDER BY number', (repo,)
    ).fetchall()
    if not rows:
        raise ValueError('No stored issues for this repository. Run collect first.')
    records = []
    for row in rows:
        record = dict(row)
        record.pop('repository')
        record['html_url'] = record.pop('url')
        records.append(record)
    return {
        'version': 1,
        'repository': repo,
        'description': 'Retrieval relevance only; labels do not confirm recurring bugs.',
        'records': records,
        'cases': [
            {
                'query': query,
                'reviewer': '',
                'judgments': [
                    {'number': row['number'], 'label': 'unreviewed', 'reason': ''}
                    for row in rows
                ],
            }
            for query in dict.fromkeys(queries)
        ],
    }


def write_dataset(path, dataset):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Never replace an existing file that may already contain someone's labels.
    with path.open('x', encoding='utf-8') as output:
        json.dump(dataset, output, ensure_ascii=False, indent=2)
        output.write('\n')


def validate_dataset(dataset):
    if not isinstance(dataset, dict) or dataset.get('version') != 1:
        raise ValueError('Expected an evaluation object with version 1.')
    records, cases = dataset.get('records'), dataset.get('cases')
    if not isinstance(records, list) or not records or not isinstance(cases, list) or not cases:
        raise ValueError('Evaluation requires nonempty records and cases arrays.')
    numbers = set()
    for record in records:
        if (not isinstance(record, dict) or type(record.get('number')) is not int
                or record['number'] <= 0 or 'pull_request' in record
                or record['number'] in numbers):
            raise ValueError('Snapshot records must have unique positive issue numbers and exclude PRs.')
        numbers.add(record['number'])
    queries = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get('query'), str):
            raise ValueError('Each case needs a text query.')
        query_expression(case['query'])
        if case['query'] in queries:
            raise ValueError('Evaluation queries must be unique.')
        queries.add(case['query'])
        judgments = case.get('judgments')
        if not isinstance(judgments, list):
            raise ValueError('Each case needs a judgments array.')
        seen = set()
        for judgment in judgments:
            if not isinstance(judgment, dict):
                raise ValueError('Each judgment must be an object.')
            number, label = judgment.get('number'), judgment.get('label')
            if type(number) is not int or number not in numbers or number in seen:
                raise ValueError('Judgments must reference unique issue numbers in the snapshot.')
            if not isinstance(label, str) or label not in LABELS:
                raise ValueError('Labels must be unreviewed, relevant, irrelevant, or uncertain.')
            reason = judgment.get('reason')
            if not isinstance(reason, str) or (label != 'unreviewed' and not reason.strip()):
                raise ValueError('Every reviewed judgment needs an evidence-based reason.')
            if label != 'unreviewed' and (
                not isinstance(case.get('reviewer'), str) or not case['reviewer'].strip()
            ):
                raise ValueError('Record a reviewer for every case containing reviewed labels.')
            seen.add(number)
        if seen != numbers:
            raise ValueError('Every snapshot record needs a judgment, even if unreviewed.')


def measure_results(numbers, judgments, k):
    labels = {item['number']: item['label'] for item in judgments}
    relevant = {number for number, label in labels.items() if label == 'relevant'}
    decided = {'relevant', 'irrelevant'}
    judged_count = sum(labels[number] in decided for number in numbers)
    hits = len(set(numbers) & relevant)
    has_labels = any(label in decided for label in labels.values())
    return {
        'returned_issue_numbers': numbers,
        'judged_results': judged_count,
        'unresolved_results': len(numbers) - judged_count,
        # Missing result slots count as zero; unresolved returned items prevent a score.
        'precision_at_k': hits / k if has_labels and judged_count == len(numbers) else None,
        'recall_of_labeled_relevant_at_k': hits / len(relevant) if relevant else None,
    }


def evaluate_dataset(dataset, k):
    """Evaluate a frozen snapshot, never the user's live database."""
    if type(k) is not int or k < 1:
        raise ValueError('Evaluation k must be a positive integer.')
    validate_dataset(dataset)
    try:
        repo = normalize_repository(dataset.get('repository'))
    except ValueError as error:
        raise ValueError('Evaluation repository must use owner/name format.') from error
    connection = connect_database(':memory:')
    try:
        save_issues(connection, repo, dataset['records'])
        report = {'repository': repo, 'corpus_size': len(dataset['records']), 'k': k, 'cases': []}
        for case in dataset['cases']:
            judgments = case['judgments']
            counts = {label: sum(item['label'] == label for item in judgments) for label in sorted(LABELS)}
            result = {
                'query': case['query'], 'labels': counts,
                'status': 'fully_reviewed' if not counts['unreviewed'] and not counts['uncertain'] else 'partial_or_unreviewed',
            }
            for name, method in [('all_words_baseline', find_issues), ('ranked_keywords', search_issues)]:
                numbers = [row['number'] for row in method(connection, repo, case['query'], k)]
                result[name] = measure_results(numbers, judgments, k)
            report['cases'].append(result)
        return report
    finally:
        connection.close()
