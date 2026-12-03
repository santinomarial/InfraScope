"""Report-to-report retrieval with explicit link evidence and reviewable labels."""

from collections import Counter, defaultdict
from datetime import datetime
import json
import re

from github import normalize_repository
from history import linked_target, timestamp
from retrieval import search_issues
from storage import connect_database, save_issues
from report_text import focused_text, without_passing_tests


STOP_WORDS = set('''a an and are as at be been before bug bugs by can could describe description
did do does expected for from had has have how i if in into is it its of on or our redis report
reported reports reproduce steps test that the their then there these they this to using version
was we were what when where which while will with would you your actual behavior please thank thanks'''.split())
RELATIONSHIPS = {'unreviewed', 'unrelated', 'shared_symptoms', 'same_cause', 'recurrence', 'uncertain'}
METHODS = {'bm25_baseline': 1.0, 'title_weighted_bm25': 2.0}


def instant(value):
    return datetime.fromisoformat(timestamp(value).replace('Z', '+00:00'))


def clean_text(text):
    """Remove reference shortcuts from retrieval input to avoid link-number matching."""
    text = re.sub(r'https?://\S+', ' ', text or '')
    text = re.sub(r'(?:[\w.-]+/[\w.-]+)?#\d+', ' ', text)
    return text


def report_query(record, strategy='focused'):
    if strategy not in ('legacy', 'focused'):
        raise ValueError('Unknown query strategy.')
    def words(text):
        return [word for word in re.findall(r'[^\W_]+', clean_text(text).casefold())
                if len(word) > 2 and not word.isdigit() and word not in STOP_WORDS]
    title = list(dict.fromkeys(words(record['title'])))[:16]
    body_text = record.get('body') or ''
    body = Counter(words(body_text[:4000] if strategy == 'legacy' else focused_text(body_text)))
    terms = list(dict.fromkeys(title + [word for word, _ in body.most_common(16)]))[:24]
    return ' '.join(terms)


def snapshot_records(connection, repo):
    rows = connection.execute('SELECT * FROM issues WHERE repository=? ORDER BY number', (repo,)).fetchall()
    records = []
    for row in rows:
        record = dict(row)
        record.pop('repository')
        record['html_url'] = record.pop('url')
        records.append(record)
    return records


def rank_reports(records, repo, seed, limit=5, title_weight=2.0, query_strategy='focused'):
    """Both methods see identical text and only reports created before the seed."""
    cutoff = instant(seed['created_at'])
    older = [record for record in records if record['number'] != seed['number']
             and instant(record['created_at']) < cutoff]
    query = report_query(seed, query_strategy)
    if not older or not query:
        return query, [], len(older)
    connection = connect_database(':memory:')
    try:
        # IDs/URLs are not indexed, and references are removed from titles/bodies.
        clean = [{**record, 'title': clean_text(record['title']),
                  'body': clean_text(record.get('body') if query_strategy == 'legacy'
                                     else focused_text(record.get('body')))} for record in older]
        save_issues(connection, repo, clean)
        results = search_issues(connection, repo, query, limit, title_weight=title_weight)
        originals = {record['number']: record for record in older}
        return query, [{**originals[row['number']], 'score': row['relevance_score']} for row in results], len(older)
    finally:
        connection.close()


FENCED_CODE = re.compile(r'(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)')
INLINE_CODE = re.compile(r'`[^`\n]+`')
BACKTRACE_FRAME = re.compile(r'(?m)^[ \t]*#\d+[ \t]+(?:0x[0-9a-f]+|\S+ in )', re.I)


def without_code(text):
    """Drop text GitHub does not autolink: code blocks, inline code and stack-frame lines.

    Crash logs are full of "#1", "#2" (threads, frames) that are not issue references.
    """
    text = FENCED_CODE.sub(' ', text)
    text = INLINE_CODE.sub(' ', text)
    return BACKTRACE_FRAME.sub(' ', text)


def reference_evidence(record, repo, history=None):
    """Extract observable references; a mention is not a causal judgment."""
    found = []
    source = record['html_url']
    texts = [(record.get('body') or '', source, 'report_text_reference')]
    if history:
        for comment in history['comments']:
            texts.append((comment.get('body') or '', comment.get('html_url') or source, 'comment_reference'))
        for event in history['events']:
            target = linked_target(event)
            if target and target[0] == repo and target[1] == 'issues':
                found.append({'from': target[2], 'to': record['number'], 'kind': 'timeline_cross_reference',
                              'source_url': f'{source}#event-{event["id"]}' if type(event.get('id')) is int else source})
    for text, url, kind in texts:
        text = without_passing_tests(text)
        # Full same-repository links are unambiguous. Short #N references use this repository.
        targets = set(int(n) for n in re.findall(
            rf'https://github\.com/{re.escape(repo)}/issues/([1-9][0-9]*)(?![0-9])', text, re.I))
        targets.update(int(n) for n in re.findall(rf'(?<![\w/]){re.escape(repo)}#([1-9][0-9]*)\b', text, re.I))
        # Short #N references count only in prose; full links above count anywhere.
        without_urls = re.sub(r'https?://\S+', ' ', without_code(text))
        without_qualified = re.sub(r'[\w.-]+/[\w.-]+#\d+', ' ', without_urls)
        targets.update(int(n) for n in re.findall(r'(?<![\w#])#([1-9][0-9]*)\b', without_qualified))
        for target in sorted(targets):
            if target != record['number']:
                found.append({'from': record['number'], 'to': target, 'kind': kind, 'source_url': url})
    return found


def known_pairs(connection, repo, records):
    by_number = {record['number']: record for record in records}
    histories = {}
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='history_snapshots'").fetchone():
        histories = {row['issue_number']: json.loads(row['payload']) for row in connection.execute(
            'SELECT issue_number,payload FROM history_snapshots WHERE repository=?', (repo,))}
    pairs = defaultdict(list)
    for record in records:
        for evidence in reference_evidence(record, repo, histories.get(record['number'])):
            left, right = by_number.get(evidence['from']), by_number.get(evidence['to'])
            if not left or not right or left['number'] == right['number']:
                continue
            left_time, right_time = instant(left['created_at']), instant(right['created_at'])
            if left_time == right_time:
                continue
            newer, older = (left, right) if left_time > right_time else (right, left)
            key = (newer['number'], older['number'])
            if evidence not in pairs[key]:
                pairs[key].append(evidence)
    return pairs


def prepare_pairs(connection, repo, seeds=None, max_seeds=20, pool_size=5):
    records = snapshot_records(connection, repo)
    by_number = {record['number']: record for record in records}
    links = known_pairs(connection, repo, records)
    if seeds:
        selected = list(dict.fromkeys(seeds))
        if any(number not in by_number for number in selected):
            raise ValueError('Every seed report must be present in the stored corpus.')
    else:
        linked_seeds = sorted({number for number, _ in links}, key=lambda n: by_number[n]['created_at'])
        if not linked_seeds:
            raise ValueError('No report pairs with explicit references found. Collect more reports or supply --seed.')
        # Spread reviewed seeds across time instead of selecting only recent reports.
        count = min(max_seeds, len(linked_seeds))
        selected = [linked_seeds[round(i * (len(linked_seeds) - 1) / max(1, count - 1))] for i in range(count)]
    cases = []
    for number in selected:
        seed = by_number[number]
        pool = {old for new, old in links if new == number}
        for weight in METHODS.values():
            query, results, candidate_count = rank_reports(records, repo, seed, pool_size, weight)
            pool.update(row['number'] for row in results)
        cases.append({'seed': number, 'query': query, 'older_candidates': candidate_count, 'reviewer': '',
                      'pairs': [{'candidate': candidate, 'relationship': 'unreviewed', 'reason': '',
                                 'evidence': links.get((number, candidate), [])} for candidate in sorted(pool)]})
    return {'version': 1, 'kind': 'report_pairs', 'repository': repo, 'query_strategy': 'focused',
            'description': 'Explicit links are weak relationship evidence. Human causal labels remain unreviewed.',
            'records': records, 'cases': cases}


def evaluate_pairs(dataset, k=5):
    if (not isinstance(dataset, dict) or dataset.get('kind') != 'report_pairs'
            or dataset.get('version') != 1 or type(k) is not int or k < 1):
        raise ValueError('Expected a version 1 report_pairs dataset and positive k.')
    repo = normalize_repository(dataset.get('repository'))
    records, cases = dataset.get('records'), dataset.get('cases')
    if not isinstance(records, list) or not records or not isinstance(cases, list) or not cases:
        raise ValueError('Pair evaluation requires records and cases.')
    check = connect_database(':memory:')
    try:
        save_issues(check, repo, records)
        if len(snapshot_records(check, repo)) != len(records):
            raise ValueError('Evaluation records must be unique issues, without pull requests.')
    finally:
        check.close()
    by_number = {record['number']: record for record in records}
    seen, results, label_counts = set(), [], Counter()
    for case in cases:
        if not isinstance(case, dict) or type(case.get('seed')) is not int or case['seed'] not in by_number or case['seed'] in seen:
            raise ValueError('Each case needs a unique seed present in the corpus.')
        seen.add(case['seed'])
        seed, labels, linked = by_number[case['seed']], {}, set()
        if not isinstance(case.get('pairs'), list):
            raise ValueError('Each case needs a pairs list.')
        for pair in case['pairs']:
            if not isinstance(pair, dict) or type(pair.get('candidate')) is not int:
                raise ValueError('Each pair needs an integer candidate.')
            number, label = pair['candidate'], pair.get('relationship')
            if (number not in by_number or number in labels
                    or instant(by_number[number]['created_at']) >= instant(seed['created_at'])):
                raise ValueError('Candidates must be unique, present, and older than the seed.')
            if not isinstance(label, str) or label not in RELATIONSHIPS:
                raise ValueError('Unknown relationship label.')
            if label != 'unreviewed' and (not isinstance(pair.get('reason'), str) or not pair['reason'].strip()
                                         or not isinstance(case.get('reviewer'), str) or not case['reviewer'].strip()):
                raise ValueError('Reviewed pairs require a reason and reviewer.')
            evidence = pair.get('evidence')
            if not isinstance(evidence, list) or any(not isinstance(e, dict) or not isinstance(e.get('source_url'), str)
                or type(e.get('from')) is not int or type(e.get('to')) is not int
                or {e.get('from'), e.get('to')} != {number, seed['number']} for e in evidence):
                raise ValueError('Pair evidence must identify both reports and a source URL.')
            if evidence:
                linked.add(number)
            labels[number] = label
        positive = {number for number, label in labels.items() if label in ('same_cause', 'recurrence')}
        recurrent = {number for number, label in labels.items() if label == 'recurrence'}
        label_counts.update(labels.values())
        result = {'seed': seed['number'], 'known_linked_pairs': len(linked),
                  'reviewed_causal_pairs': len(positive), 'reviewed_recurrence_pairs': len(recurrent),
                  'relationship_counts': dict(Counter(labels.values())), 'methods': {}}
        for method, weight in METHODS.items():
            query, ranked, candidate_count = rank_reports(records, repo, seed, k, weight,
                                                         dataset.get('query_strategy', 'legacy'))
            numbers = [record['number'] for record in ranked]
            # Similar symptoms neither prove nor exclude a common cause.
            unresolved = sum(labels.get(number, 'unreviewed') in
                             ('unreviewed', 'uncertain', 'shared_symptoms') for number in numbers)
            relevant_ranks = [i for i, number in enumerate(numbers, 1) if number in linked]
            result['query'], result['older_candidates'] = query, candidate_count
            result['methods'][method] = {
                'returned': numbers, 'unresolved_results': unresolved,
                'returned_relationship_counts': dict(Counter(labels.get(n, 'unreviewed') for n in numbers)),
                'known_link_recall_at_k': len(set(numbers) & linked) / len(linked) if linked else None,
                'known_link_reciprocal_rank': 1 / relevant_ranks[0] if relevant_ranks else (0 if linked else None),
                'reviewed_causal_recall_at_k': len(set(numbers) & positive) / len(positive) if positive else None,
                'reviewed_recurrence_recall_at_k': len(set(numbers) & recurrent) / len(recurrent) if recurrent else None,
                'reviewed_causal_precision_at_k': len(set(numbers) & positive) / k
                if not unresolved and any(label not in ('unreviewed', 'uncertain') for label in labels.values()) else None,
            }
        results.append(result)
    summary = {}
    for method in METHODS:
        values = [case['methods'][method]['known_link_recall_at_k'] for case in results
                  if case['methods'][method]['known_link_recall_at_k'] is not None]
        summary[method] = {'cases_with_known_links': len(values),
                           'mean_known_link_recall_at_k': sum(values) / len(values) if values else None}
        for metric, count_name in (
                ('reviewed_causal_recall_at_k', 'cases_with_reviewed_causal_positives'),
                ('reviewed_causal_precision_at_k', 'cases_with_resolved_causal_precision'),
                ('reviewed_recurrence_recall_at_k', 'cases_with_reviewed_recurrence_positives')):
            scores = [case['methods'][method][metric] for case in results
                      if case['methods'][method][metric] is not None]
            summary[method][count_name] = len(scores)
            summary[method]['mean_' + metric] = sum(scores) / len(scores) if scores else None
    return {'repository': repo, 'corpus_size': len(records), 'k': k, 'summary': summary, 'cases': results,
            'query_strategy': dataset.get('query_strategy', 'legacy'),
            'relationship_counts': {label: label_counts[label] for label in sorted(RELATIONSHIPS)},
            'review': dataset.get('review', {'method': 'Not specified'}),
            'limitations': 'Retrospective current text; older candidates only. Scores describe retrieval against supplied labels, not classifier accuracy or independent ground truth. Known links measure link recovery, not recurring bugs. Causal recall covers labeled positives only; precision excludes cases with unresolved returned pairs, including shared symptoms. No recurrence positives means recurrence recall is null, not zero. Unlinked pairs are not assumed unrelated.'}
