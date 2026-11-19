"""Combine a seed report, older search candidates, and their evidence histories."""

from datetime import datetime, timezone
import json
import os

from history import (build_events, collect_history, github_url, load_history, markdown_text,
                     save_history, timestamp)
from relationships import instant, rank_reports, reference_evidence, snapshot_records
from storage import save_issues


def get_snapshot(connection, repo, number, max_pages, max_links, token, offline, refresh):
    if not refresh or offline:
        try:
            return load_history(connection, repo, number)
        except ValueError:
            if offline:
                raise
    snapshot = collect_history(repo, number, max_pages, max_links, token)
    records = [snapshot['issue']] + [linked['record'] for linked in snapshot['linked']
                                    if linked['repository'] == repo and linked['kind'] == 'issues']
    save_issues(connection, repo, records)
    save_history(connection, snapshot)
    return snapshot


def trace_report(connection, repo, number, limit=3, max_pages=1, max_links=3,
                 token=None, offline=False, refresh=False, judge_model=None, *, judge_api_key=None):
    if judge_model:
        if offline:
            raise ValueError('--offline cannot be combined with a live judge.')
        judge_api_key = judge_api_key or os.environ.get('OPENAI_API_KEY')
        if not judge_api_key:
            raise ValueError('Set OPENAI_API_KEY before requesting a live judge.')
    seed = get_snapshot(connection, repo, number, max_pages, max_links, token, offline, refresh)
    records = snapshot_records(connection, repo)
    query, candidates, eligible = rank_reports(records, repo, seed['issue'], limit)
    histories, failures = [seed], []
    for candidate in candidates:
        try:
            histories.append(get_snapshot(connection, repo, candidate['number'], max_pages, max_links,
                                          token, offline, refresh))
        except (ValueError, RuntimeError) as error:
            failures.append({'number': candidate['number'], 'error': str(error)})
    by_number = {snapshot['number']: snapshot for snapshot in histories}
    links = [evidence for snapshot in histories
             for evidence in reference_evidence(snapshot['issue'], repo, snapshot)]
    comparisons = []
    for candidate in candidates:
        old = by_number.get(candidate['number'])
        pair_links = [e for e in links if {e['from'], e['to']} == {number, candidate['number']}]
        merged_before = []
        for linked in old['linked'] if old else []:
            merged = linked['record'].get('merged_at')
            if linked['kind'] == 'pulls' and merged and instant(merged) < instant(seed['issue']['created_at']):
                merged_before.append({'repository': linked['repository'], 'number': linked['number'],
                                      'merged_at': merged, 'url': linked['record']['html_url']})
        comparisons.append({'number': candidate['number'], 'title': candidate['title'],
                            'url': candidate['html_url'], 'created_at': candidate['created_at'],
                            'history_available': old is not None, 'explicit_references': pair_links,
                            'referenced_prs_merged_before_seed': merged_before,
                            'assessment': 'explicit_reference_and_prior_merge_require_causal_review' if pair_links and merged_before
                            else 'explicit_reference_requires_causal_review' if pair_links else 'keyword_similarity_only'})
    result = {'version': 1, 'repository': repo, 'seed': number, 'query': query,
              'created_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
              'eligible_older_reports': eligible, 'candidate_limit': limit,
              'comparisons': comparisons, 'histories': histories, 'failures': failures,
              'conclusion': 'Recurrence is unconfirmed. Check root cause, affected versions, reproduction steps, and fix effectiveness.'}
    if judge_model:
        apply_review(result, judge_model, judge_api_key, {r['number']: r for r in candidates})
    save_investigation(connection, result)
    return result


def apply_review(result, model, api_key, records):
    from judge import build_packet, call_openai
    from judge_evaluation import PRIORITY

    histories = {h['number']: h for h in result['histories']}
    seed = histories[result['seed']]['issue']
    for candidate in result['comparisons']:
        if result.get('judge_model') == model and 'judge' in candidate:
            continue
        candidate.pop('judge_error', None)
        number = candidate['number']
        record = histories[number]['issue'] if number in histories else records[number]
        packet = build_packet(result['repository'], seed, record, histories)
        try:
            candidate['judge'] = call_openai(packet, model, api_key)
            candidate['judge_packet'] = packet
        except RuntimeError as error:
            candidate['judge_error'] = str(error)
            break
    if all('judge' in c for c in result['comparisons']):
        result['comparisons'].sort(key=lambda c: PRIORITY[c['judge']['relationship']])
    result['judge_model'] = model


def review_saved(connection, repo, number, model, api_key):
    result = load_investigation(connection, repo, number)
    if result.get('judge_model') != model:
        for candidate in result['comparisons']:
            for field in ('judge', 'judge_packet', 'judge_error'):
                candidate.pop(field, None)
    records = {r['number']: r for r in snapshot_records(connection, repo)}
    apply_review(result, model, api_key, records)
    save_investigation(connection, result)
    return result


def save_investigation(connection, result):
    with connection:
        connection.execute('''CREATE TABLE IF NOT EXISTS investigations (
            repository TEXT NOT NULL, seed INTEGER NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(repository,seed))''')
        connection.execute('INSERT INTO investigations VALUES (?,?,?) ON CONFLICT(repository,seed) '
                           'DO UPDATE SET payload=excluded.payload', (result['repository'], result['seed'], json.dumps(result)))


def load_investigation(connection, repo, number):
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE name='investigations'").fetchone()
    row = connection.execute('SELECT payload FROM investigations WHERE repository=? AND seed=?',
                              (repo, number)).fetchone() if exists else None
    if row is None:
        raise ValueError('No combined investigation saved. Run trace first.')
    return json.loads(row[0])


def render_investigation(result):
    repo, seed = result['repository'], result['seed']
    lines = [f'# Combined investigation: {repo} #{seed}', '',
             f'Seed: https://github.com/{repo}/issues/{seed}',
             f'Created: {result["created_at"]}', '',
             f'Search terms: {markdown_text(result["query"])}',
             f'Searched {result["eligible_older_reports"]} stored reports created before the seed; '
             f'selected up to {result["candidate_limit"]}.', '',
             '## Findings to review', '', result['conclusion'], '']
    for candidate in result['comparisons']:
        lines += [f'### Earlier report #{candidate["number"]}: {markdown_text(candidate["title"])}', '',
                  f'[Report]({github_url(candidate["url"], "https://github.com/" + repo)})', '',
                  f'- Created: {candidate["created_at"]}; history available: {candidate["history_available"]}.',
                  f'- Explicit references between these reports: {len(candidate["explicit_references"])}.',
                  f'- Referenced PRs merged before the seed: {len(candidate["referenced_prs_merged_before_seed"])}.']
        for evidence in candidate['explicit_references']:
            lines += [f'- Reference #{evidence["from"]} → #{evidence["to"]}: '
                      f'[evidence]({github_url(evidence["source_url"], "https://github.com/" + repo)}) '
                      f'({markdown_text(evidence["kind"])}).']
        for pr in candidate['referenced_prs_merged_before_seed']:
            lines += [f'- [PR {pr["repository"]} #{pr["number"]}]({github_url(pr["url"], "https://github.com/" + repo)}) '
                      f'merged {pr["merged_at"]}; effectiveness is unverified.']
        if 'judge' in candidate:
            judgment = candidate['judge']
            lines += ['', f'**Model hypothesis: {judgment["relationship"]}** ({judgment["status"]}).', '',
                      markdown_text(judgment['rationale']), '',
                      'Citations are checked against supplied text; causal truth still requires review.']
            for citation in judgment['citations']:
                lines += [f'- [{markdown_text(citation["source_id"])}]({github_url(citation["url"], "https://github.com/" + repo)}) '
                          f'({citation["supports"]}): {markdown_text(citation["quote"])}']
            for missing in judgment['validation_issues'] + judgment['missing_evidence']:
                lines += [f'- Missing or unsupported: {markdown_text(missing)}']
        if 'judge_error' in candidate:
            lines += ['', f'Model evaluation stopped: {markdown_text(candidate["judge_error"])}']
        lines += ['']
    if not result['comparisons']:
        lines += ['No older search candidates found in this collection.', '']
    lines += ['## Coverage and missing evidence', '',
              'Search uses current stored text, not an exact reconstruction of what was known when the seed opened. '
              'Candidate histories can include later discussion. Reference links and merge dates do not confirm a shared cause. '
              'Free-text references are shown as evidence; only timeline cross-references are expanded into full records.', '']
    for snapshot in result['histories']:
        coverage = snapshot['coverage']
        lines += [f'- #{snapshot["number"]}, collected {snapshot["collected_at"]}: '
                  f'{len(snapshot["comments"])} comments, {len(snapshot["events"])} events; '
                  f'comments capped={coverage["comments_truncated"]}, events capped={coverage["timeline_truncated"]}, '
                  f'links not expanded={coverage["links_not_expanded"]}.']
        lines += [f'  - {markdown_text(warning)}' for warning in snapshot['warnings']]
    lines += [f'- #{failure["number"]}: {markdown_text(failure["error"])}' for failure in result['failures']]
    lines += ['', '## Combined timeline (UTC)', '']
    entries, undated = {}, {}
    for snapshot in result['histories']:
        dated, unknown, _ = build_events(snapshot)
        for event in dated:
            key = event.get('event_id') or (event['date'], event['url'], event['title'])
            entries.setdefault(key, {**event, 'report': snapshot['number']})
        for event in unknown:
            key = event.get('event_id') or (event['url'], event['title'])
            undated.setdefault(key, event)
    for event in sorted(entries.values(), key=lambda e: (datetime.fromisoformat(e['date'].replace('Z', '+00:00')), e['title'])):
        lines += [f'### {event["date"]} — {markdown_text(event["title"])}', '',
                  f'[Source]({event["url"]}) · collected through #{event["report"]}', '']
        if event['text']:
            lines += [f'> {markdown_text(event["text"])}', '']
    if undated:
        lines += ['## Undated evidence', '']
        lines += [f'- {markdown_text(event["title"])} — [Source]({event["url"]})' for event in undated.values()]
    return '\n'.join(lines) + '\n'
