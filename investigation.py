"""Combine a seed report, older search candidates, and their evidence histories."""

from datetime import datetime, timezone
import json
import os
import time

from history import (combined_events, collect_history, github_url, load_history, markdown_text,
                     save_history, validate_record)
import github
from relationships import instant, rank_reports, report_query, reference_evidence, snapshot_records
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


def discover_older(connection, repo, seed, token):
    """Add older reports found by GitHub search so candidates are not limited to the local sample."""
    try:
        terms = report_query(seed).split()
        known = {row[0] for row in connection.execute('SELECT number FROM issues WHERE repository=?', (repo,))}
        records, summary = github.search_older_issues(repo, seed['created_at'], terms, token)
        save_issues(connection, repo, records)
        return {**summary, 'new_reports': len({r['number'] for r in records} - known), 'error': None}
    except (ValueError, RuntimeError, OSError) as error:
        return {'queries': [], 'returned': 0, 'total_matches': 0, 'incomplete_results': False,
                'new_reports': 0, 'error': str(error)}


def referenced_candidates(connection, repo, seed, max_links, token, fetch_missing):
    """Follow same-repository issue references before filling the shortlist by text similarity."""
    sources = reference_evidence(seed['issue'], repo, seed)
    sources.sort(key=lambda ref: ref['kind'] != 'report_text_reference')
    numbers = list(dict.fromkeys(ref['to'] if ref['from'] == seed['number'] else ref['from']
                                 for ref in sources))
    known = {row[0] for row in connection.execute('SELECT number FROM issues WHERE repository=?', (repo,))}
    known_prs = {link['number'] for link in seed['linked']
                 if link['kind'] == 'pulls' and link['repository'] == repo}
    missing = [n for n in numbers if n not in known and n not in known_prs]
    to_fetch = missing[:max_links] if fetch_missing else []
    warnings = []
    for number in to_fetch:
        try:
            record, _ = github.request_json(f'/repos/{repo}/issues/{number}', token)
            if isinstance(record, dict) and 'pull_request' in record:
                continue
            validate_record(record, number)
            if record['html_url'].lower() != f'https://github.com/{repo}/issues/{number}'.lower():
                raise ValueError('Reference resolves outside the selected repository.')
            if instant(record['created_at']) < instant(seed['issue']['created_at']):
                save_issues(connection, repo, [record])
        except (ValueError, RuntimeError, OSError) as error:
            warnings.append(f'Could not read referenced report #{number}: {error}')
    skipped = len(missing) - len(to_fetch)
    if skipped:
        reports = 'report was' if skipped == 1 else 'reports were'
        reason = ('saved-evidence mode makes no GitHub requests' if not fetch_missing
                  else f'the lookup limit is {max_links} linked record{"" if max_links == 1 else "s"}')
        warnings.append(f'{skipped} referenced {reports} not collected because {reason}.')
    return numbers, warnings


def trace_report(connection, repo, number, limit=3, max_pages=1, max_links=3,
                 token=None, offline=False, refresh=False, judge_model=None, *, judge_api_key=None,
                 discover=False):
    if judge_model:
        if offline:
            raise ValueError('--offline cannot be combined with a live judge.')
        judge_api_key = judge_api_key or os.environ.get('OPENAI_API_KEY')
        if not judge_api_key:
            raise ValueError('Set OPENAI_API_KEY before requesting a live judge.')
    seed = get_snapshot(connection, repo, number, max_pages, max_links, token, offline, refresh)
    discovery = discover_older(connection, repo, seed['issue'], token) if discover and not offline else None
    references, lookup_warnings = referenced_candidates(connection, repo, seed, max_links, token,
                                                        discover and not offline)
    records = snapshot_records(connection, repo)
    query, ranked, eligible = rank_reports(records, repo, seed['issue'], limit)
    cutoff = instant(seed['issue']['created_at'])
    older = {r['number']: r for r in records if r['number'] != number and instant(r['created_at']) < cutoff}
    # Prefer an explicit lead. Within that group prefer a corroborating keyword match.
    referenced_numbers = set(references).intersection(older)
    ordered = dict.fromkeys([r['number'] for r in ranked if r['number'] in referenced_numbers]
                            + [n for n in references if n in referenced_numbers] + [r['number'] for r in ranked])
    candidates = [older[n] for n in list(ordered)[:limit]]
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
                                      'merged_at': merged, 'url': linked['record']['html_url'],
                                      'mention_url': linked.get('mention_url')})
        comparisons.append({'number': candidate['number'], 'title': candidate['title'],
                            'url': candidate['html_url'], 'created_at': candidate['created_at'],
                            'selected_by': 'GitHub reference' if candidate['number'] in referenced_numbers else 'Keyword search',
                            'history_available': old is not None, 'explicit_references': pair_links,
                            'referenced_prs_merged_before_seed': merged_before,
                            'assessment': 'explicit_reference_and_prior_merge_require_causal_review' if pair_links and merged_before
                            else 'explicit_reference_requires_causal_review' if pair_links else 'keyword_similarity_only'})
    if not offline:
        attach_fix_checks(repo, comparisons, by_number, token)
    result = {'version': 1, 'repository': repo, 'seed': number, 'query': query,
              'created_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
              'eligible_older_reports': eligible, 'candidate_limit': limit,
              'comparisons': comparisons, 'histories': histories, 'failures': failures,
              'discovery': discovery, 'reference_lookup_warnings': lookup_warnings}
    save_investigation(connection, result)
    if judge_model:
        return review_saved(connection, repo, number, judge_model, judge_api_key,
                            expected_scope=review_scope(result, judge_model))
    return result


def attach_fix_checks(repo, comparisons, histories, token, seed_number=None):
    """Record, per candidate with saved history, whether its fix reached the seed's version."""
    from fixcheck import check_fix
    seed = histories[seed_number] if seed_number is not None else next(iter(histories.values()))
    cache = {}
    for candidate in comparisons:
        snapshot = histories.get(candidate['number'])
        if snapshot is None:
            continue
        try:
            candidate['fix_check'] = check_fix(repo, seed, snapshot, token, cache)
        except (RuntimeError, ValueError, OSError, KeyError, TypeError) as error:
            # The fix check is supplementary; a failure must not discard the investigation.
            candidate['fix_check'] = {'verdict': 'error', 'message': f'Fix check unavailable: {error}', 'evidence': []}


def refresh_fix_checks(connection, repo, number, token=None):
    """Run the fix check on a saved investigation without retracing it."""
    payload = _saved_payload(connection, repo, number)
    result = _decode_investigation(payload)
    histories = {h['number']: h for h in result['histories']}
    attach_fix_checks(repo, result['comparisons'], histories, token, seed_number=number)
    result['conclusion'] = case_conclusion(result)
    _replace_review_payload(connection, repo, number, payload, json.dumps(result))
    return result


class ReviewConflict(ValueError):
    """Another session changed or is already reviewing the displayed case."""


def review_scope(result, model):
    pending = tuple(c['number'] for c in result['comparisons']
                    if result.get('judge_model') != model or 'judge' not in c)
    return result['repository'], result['seed'], result['created_at'], model, pending


def _replace_review_payload(connection, repo, number, previous, replacement):
    with connection:
        changed = connection.execute('UPDATE investigations SET payload=? WHERE repository=? AND seed=? AND payload=?',
                                     (replacement, repo, number, previous)).rowcount
    if not changed:
        raise ReviewConflict('Another session changed this investigation. Check the current matches before reviewing again.')


def review_saved(connection, repo, number, model, api_key, *, expected_scope=None):
    from judge import build_packet, call_openai
    from judge_evaluation import PRIORITY
    payload = _saved_payload(connection, repo, number)
    result = _decode_investigation(payload)
    if expected_scope is not None and review_scope(result, model) != expected_scope:
        raise ReviewConflict('The saved investigation changed. Check the current matches before starting AI review.')
    pending = review_scope(result, model)[-1]
    if not pending:
        return result
    if not api_key or not model or not model.strip():
        raise ValueError('Set OPENAI_API_KEY and supply an OpenAI model.')
    if json.loads(payload).get('_review_until', 0) > time.time():
        raise ReviewConflict('Another session is already reviewing this investigation. Reopen it to see progress.')
    if result.get('judge_model') != model:
        for candidate in result['comparisons']:
            for field in ('judge', 'judge_packet', 'judge_error'):
                candidate.pop(field, None)
    result['judge_model'] = model
    records = {r['number']: r for r in snapshot_records(connection, repo)}
    histories = {h['number']: h for h in result['histories']}
    seed = histories[result['seed']]['issue']
    for candidate in [c for c in result['comparisons'] if c['number'] in pending]:
        candidate.pop('judge_error', None)
        candidate_number = candidate['number']
        record = histories[candidate_number]['issue'] if candidate_number in histories else records[candidate_number]
        packet = build_packet(result['repository'], seed, record, histories)
        # Claim one request without holding a SQLite lock during the network call.
        # A crashed process releases its claim after five minutes.
        claim = json.dumps({**result, '_review_until': time.time() + 300})
        _replace_review_payload(connection, repo, number, payload, claim)
        try:
            candidate['judge'] = call_openai(packet, model, api_key)
            candidate['judge_packet'] = packet
        except RuntimeError as error:
            candidate['judge_error'] = str(error)
        except Exception:
            _replace_review_payload(connection, repo, number, claim, payload)
            raise
        if all('judge' in c for c in result['comparisons']):
            result['comparisons'].sort(key=lambda c: PRIORITY[c['judge']['relationship']])
        result['conclusion'] = case_conclusion(result)
        payload = json.dumps(result)
        _replace_review_payload(connection, repo, number, claim, payload)
        if 'judge_error' in candidate:
            break
    return result


def save_investigation(connection, result):
    result['conclusion'] = case_conclusion(result)
    with connection:
        connection.execute('''CREATE TABLE IF NOT EXISTS investigations (
            repository TEXT NOT NULL, seed INTEGER NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(repository,seed))''')
        connection.execute('INSERT INTO investigations VALUES (?,?,?) ON CONFLICT(repository,seed) '
                           'DO UPDATE SET payload=excluded.payload', (result['repository'], result['seed'], json.dumps(result)))


def _saved_payload(connection, repo, number):
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE name='investigations'").fetchone()
    row = connection.execute('SELECT payload FROM investigations WHERE repository=? AND seed=?',
                              (repo, number)).fetchone() if exists else None
    if row is None:
        raise ValueError('No combined investigation saved. Run trace first.')
    return row[0]


def _decode_investigation(payload):
    from judge import recheck_saved_judgment
    from judge_evaluation import PRIORITY
    result = json.loads(payload)
    result.pop('_review_until', None)
    for candidate in result['comparisons']:
        if 'judge' in candidate:
            candidate['judge'] = recheck_saved_judgment(candidate['judge'], candidate.get('judge_packet'))
    if all('judge' in c for c in result['comparisons']):
        result['comparisons'].sort(key=lambda c: PRIORITY[c['judge']['relationship']])
    result['conclusion'] = case_conclusion(result)
    return result


def load_investigation(connection, repo, number):
    return _decode_investigation(_saved_payload(connection, repo, number))


FIX_VERDICTS = ('fix_missing', 'fix_included')


def focal_fix_check(result):
    """The fix check for the match the finding is about: a shared-cause review, else an unreviewed link."""
    candidates = result['comparisons']
    reviewed = [c for c in candidates if c.get('judge', {}).get('relationship') in ('recurrence', 'same_cause')]
    unreviewed_links = [c for c in candidates if 'judge' not in c and c.get('explicit_references')]
    for candidate in reviewed or unreviewed_links:
        check = candidate.get('fix_check') or {}
        if check.get('verdict') in FIX_VERDICTS:
            return check
    return None


def case_conclusion(result):
    """Summarize the checked relationships, then where the earlier fix stands for this version."""
    finding = _relationship_finding(result)
    check = focal_fix_check(result)
    if check:
        # The fix check answers what these sentences leave open.
        for open_question in (' Check whether a fix for the earlier failure reached the version in this report.',
                              ' A return of the bug after a fix remains unconfirmed.'):
            finding = finding.replace(open_question, '')
        finding += ' ' + check['message']
    return finding


def _relationship_finding(result):
    candidates = result['comparisons']
    if not candidates:
        if not result['eligible_older_reports']:
            return 'No older reports were available for comparison. Collect more repository history.'
        return 'No matching report was found among the older reports searched. The repository may contain other leads.'
    reviews = {c['number']: c['judge']['relationship'] for c in candidates if 'judge' in c}
    if not reviews:
        references = [f'#{c["number"]}' for c in candidates if c.get('explicit_references')]
        if references:
            return ('Recurrence is unconfirmed. GitHub links this issue with ' + ', '.join(references)
                    + '. Check whether a fix for the earlier failure reached the version in this report.')
        if any(c.get('judge_error') for c in candidates):
            return 'AI review stopped before completing a comparison. Inspect the evidence or retry the review.'
        return 'Recurrence is unconfirmed. Compare the shortlisted reports and their fixes, or run AI review.'
    descriptions = {
        'recurrence': 'Possible recurrence after an earlier fix',
        'same_cause': 'Possible shared cause',
        'shared_symptoms': 'Similar symptoms reported',
    }
    for label, description in descriptions.items():
        numbers = [f'#{n}' for n, value in reviews.items() if value == label]
        if numbers:
            finding = description + ' in ' + ', '.join(numbers) + '. '
            finding += ('Check the fix, affected version, and later failure in the cited sources.'
                        if label == 'recurrence' else 'A return of the bug after a fix remains unconfirmed.')
            break
    else:
        finding = ('The available evidence leaves the relationship uncertain. Check the citations and missing evidence.'
                   if 'uncertain' in reviews.values() else 'The review found no supported relationship among the reviewed matches.')
    if len(reviews) < len(candidates):
        finding += f' AI review covered {len(reviews)} of {len(candidates)} candidates.'
    return finding


def discovery_summary(discovery):
    if discovery['error']:
        return f'Keyword discovery unavailable ({markdown_text(discovery["error"])}). Stored issues and direct references remain eligible.'
    if not discovery['queries']:
        return 'No usable keyword query. Checked stored issues and direct references.'
    note = ' GitHub reported incomplete search results.' if discovery['incomplete_results'] else ''
    return (f'{discovery["returned"]} older reports returned from {discovery["total_matches"]:,} matches '
            f'across queries (overlap possible). Newly stored: {discovery["new_reports"]}.{note}')


def judgment_summary(judgment):
    """Explain the displayed result even when the model proposed a stronger label."""
    accepted = judgment['relationship'].replace('_', ' ')
    proposed = judgment.get('proposed_relationship', judgment['relationship']).replace('_', ' ')
    failures = judgment.get('validation_issues', [])
    discarded = len(judgment.get('invalid_citations', []))
    note = f' {discarded} unverifiable quotation{"s were" if discarded > 1 else " was"} discarded.' if discarded else ''
    if failures:
        return f'Review result: {accepted}. Model proposal: {proposed}. ' + ' '.join(failures) + note
    if judgment['relationship'] == 'uncertain':
        return f'Model hypothesis: uncertain. The model abstained on the available evidence.{note}'
    return f'Model hypothesis: {accepted}, supported by verified quotations from both reports.{note}'


def render_investigation(result):
    repo, seed = result['repository'], result['seed']
    lines = [f'# Combined investigation: {repo} #{seed}', '',
             f'Seed: https://github.com/{repo}/issues/{seed}',
             f'Created: {result["created_at"]}', '',
             f'Search terms: {markdown_text(result["query"]) or "No usable terms."}',
             f'Searched {result["eligible_older_reports"]} stored reports created before the seed; '
             f'selected up to {result["candidate_limit"]}.', '']
    discovery = result.get('discovery')
    if discovery:
        lines += [f'GitHub search for older reports: {discovery_summary(discovery)}', '']
    lines += ['## Findings to review', '', case_conclusion(result), '']
    for candidate in result['comparisons']:
        lines += [f'### Earlier report #{candidate["number"]}: {markdown_text(candidate["title"])}', '',
                  f'[Report]({github_url(candidate["url"], "https://github.com/" + repo)})', '',
                  f'- Created: {candidate["created_at"]}; history available: {candidate["history_available"]}.',
                  f'- Explicit references between these reports: {len(candidate["explicit_references"])}.',
                  f'- Referenced PRs merged before the seed: {len(candidate["referenced_prs_merged_before_seed"])}.']
        if candidate.get('selected_by'):
            lines.append(f'- Selected by: {candidate["selected_by"]}.')
        for evidence in candidate['explicit_references']:
            lines += [f'- Reference #{evidence["from"]} → #{evidence["to"]}: '
                      f'[evidence]({github_url(evidence["source_url"], "https://github.com/" + repo)}) '
                      f'({markdown_text(evidence["kind"])}).']
        for pr in candidate['referenced_prs_merged_before_seed']:
            lines += [f'- [PR {pr["repository"]} #{pr["number"]}]({github_url(pr["url"], "https://github.com/" + repo)}) '
                      f'merged {pr["merged_at"]}; effectiveness is unverified.']
            if pr.get('mention_url'):
                lines.append(f'  [Where the PR was mentioned]({github_url(pr["mention_url"], candidate["url"])})')
        check = candidate.get('fix_check')
        if check:
            lines += ['', f'Fix check ({check["verdict"].replace("_", " ")}): {markdown_text(check["message"])}']
            if check.get('affected_version'):
                lines.append(f'- Version named in the seed: {check["affected_version"]} '
                             f'(context: "{markdown_text(check.get("affected_context") or "")}").')
            for item in check.get('evidence', []):
                lines.append(f'- {item["kind"].replace("_", " ")}: {markdown_text(item.get("quote") or "")} '
                             f'[source]({github_url(item.get("url"), candidate["url"])})')
            lines.append('- Release and commit records show where a fix shipped, not that it worked.')
        if 'judge' in candidate:
            judgment = candidate['judge']
            lines += ['', f'**{markdown_text(judgment_summary(judgment))}**', '',
                      f'Model reasoning: {markdown_text(judgment["rationale"])}', '',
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
              'Source histories and reference lookups are bounded by the collection settings.', '']
    lines += [f'- {markdown_text(warning)}' for warning in result.get('reference_lookup_warnings', [])]
    for snapshot in result['histories']:
        coverage = snapshot['coverage']
        lines += [f'- #{snapshot["number"]}, collected {snapshot["collected_at"]}: '
                  f'{len(snapshot["comments"])} comments, {len(snapshot["events"])} events; '
                  f'comments capped={coverage["comments_truncated"]}, events capped={coverage["timeline_truncated"]}, '
                  f'links not expanded={coverage["links_not_expanded"]}.']
        lines += [f'  - {markdown_text(warning)}' for warning in snapshot['warnings']]
    lines += [f'- #{failure["number"]}: {markdown_text(failure["error"])}' for failure in result['failures']]
    lines += ['', '## Combined timeline (UTC)', '']
    entries, undated = combined_events(result)
    for event in entries:
        reports = ', '.join(f'#{number}' for number in event['reports'])
        lines += [f'### {event["date"]} — {markdown_text(event["title"])}', '',
                  f'[Source]({event["url"]}) · collected through {reports}', '']
        if event['text']:
            lines += [f'> {markdown_text(event["text"])}', '']
    if undated:
        lines += ['## Undated evidence', '']
        for event in undated:
            reports = ', '.join(f'#{number}' for number in event['reports'])
            lines.append(f'- {markdown_text(event["title"])} — [Source]({event["url"]}) · collected through {reports}')
    return '\n'.join(lines) + '\n'
