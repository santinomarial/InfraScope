"""Collect explicitly linked GitHub evidence and render a chronological report."""

from datetime import datetime, timezone
import hashlib
import html
import json
import re
from urllib.parse import quote, urlsplit

import github
from github import REPO
from report_text import without_passing_tests


def linked_target(event):
    """Extract explicit cross-references, not guesses based on matching text."""
    if event.get('event') != 'cross-referenced':
        return None
    source = event.get('source')
    record = source.get('issue') if isinstance(source, dict) else None
    if not isinstance(record, dict):
        return None
    url = record.get('html_url')
    if not isinstance(url, str):
        return None
    match = re.fullmatch(rf'https://github\.com/({REPO})/(issues|pull)/([1-9][0-9]*)', url)
    if not match:
        return None
    return (match[1].lower(), 'pulls' if match[2] == 'pull' else 'issues', int(match[3]))


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError('Missing event timestamp.')
    date = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if date.tzinfo is None:
        raise ValueError('Event timestamps must include a timezone.')
    return date.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def validate_record(record, number, pull=False):
    if (not isinstance(record, dict) or record.get('number') != number
            or not isinstance(record.get('title'), str)
            or record.get('state') not in ('open', 'closed')
            or not isinstance(record.get('html_url'), str)
            or not isinstance(record.get('updated_at'), str)
            or (record.get('body') is not None and not isinstance(record['body'], str))):
        raise ValueError('GitHub returned an invalid issue or pull request.')
    if not pull and 'pull_request' in record:
        raise ValueError('Select a bug report number, not a pull request.')
    timestamp(record.get('created_at'))


def collect_history(repo, number, max_pages=2, max_links=5, token=None):
    if (not re.fullmatch(REPO, repo) or type(number) is not int or number < 1
            or max_pages < 1 or max_links < 1):
        raise ValueError('Use a valid repository, positive issue number, and positive collection limits.')
    repo = repo.lower()
    path = f'/repos/{repo}/issues/{number}'
    issue, _ = github.request_json(path, token)
    validate_record(issue, number)
    comments, comments_truncated = github.fetch_pages(path + '/comments', max_pages, token)
    events, timeline_truncated = github.fetch_pages(path + '/timeline', max_pages, token)
    sources = {}
    targets = [target for event in events if (target := linked_target(event))]
    # GitHub timelines need not repeat an outgoing PR link in the report or a comment.
    pr_reference = re.compile(rf'https://github\.com/{re.escape(repo)}/pull/([1-9][0-9]{{0,18}})\b'
                              r'|\b(?:PR|pull request)\s+#([1-9][0-9]{0,18})\b', re.I)
    for entry in [issue, *comments]:
        for match in pr_reference.finditer(without_passing_tests(entry.get('body'))):
            target = (repo, 'pulls', int(match[1] or match[2]))
            sources.setdefault(target, entry.get('html_url') or issue['html_url'])
            targets.append(target)
    targets = list(dict.fromkeys(targets))
    targets = [target for target in targets if target != (repo, 'issues', number)]
    # Spend the link budget on likely fixes first: PRs, then same-repository records.
    targets.sort(key=lambda target: (target[1] != 'pulls', target[0] != repo))
    linked, warnings = [], []
    for linked_repo, kind, linked_number in targets[:max_links]:
        target = {'repository': linked_repo, 'kind': kind, 'number': linked_number}
        try:
            record, _ = github.request_json(f'/repos/{linked_repo}/{kind}/{linked_number}', token)
            validate_record(record, linked_number, pull=kind == 'pulls')
            if (linked_repo, kind, linked_number) in sources:
                target['mention_url'] = sources[linked_repo, kind, linked_number]
            linked.append({**target, 'record': record})
        except (RuntimeError, ValueError) as error:
            warnings.append(f'Could not expand {linked_repo} {kind} #{linked_number}: {error}')
    return {
        'version': 1, 'repository': repo, 'number': number,
        'collected_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
        'issue': issue, 'comments': comments, 'events': events, 'linked': linked,
        'coverage': {
            'max_pages_per_endpoint': max_pages, 'max_linked_records': max_links,
            'comments_truncated': comments_truncated, 'timeline_truncated': timeline_truncated,
            'discovered_links': len(targets), 'links_not_expanded': len(targets) - len(linked),
        },
        'warnings': warnings,
    }


def save_history(connection, snapshot):
    # One replacement per successful collection prevents duplicate timeline imports.
    with connection:
        connection.execute('''
            CREATE TABLE IF NOT EXISTS history_snapshots (
                repository TEXT NOT NULL, issue_number INTEGER NOT NULL,
                collected_at TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(repository, issue_number)
            )
        ''')
        connection.execute('''
            INSERT INTO history_snapshots VALUES (?, ?, ?, ?)
            ON CONFLICT(repository, issue_number) DO UPDATE SET
                collected_at=excluded.collected_at, payload=excluded.payload
            WHERE excluded.collected_at >= history_snapshots.collected_at
        ''', (snapshot['repository'], snapshot['number'], snapshot['collected_at'],
              json.dumps(snapshot, ensure_ascii=False)))


def load_history(connection, repo, number):
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE name='history_snapshots'").fetchone()
    row = connection.execute(
        'SELECT payload FROM history_snapshots WHERE repository=? AND issue_number=?',
        (repo, number),
    ).fetchone() if exists else None
    if row is None:
        raise ValueError('No saved investigation for this report. Run investigate first.')
    return json.loads(row[0])


def github_url(value, fallback):
    """Restrict source links to GitHub and escape Markdown URL delimiters."""
    if not isinstance(value, str):
        return fallback
    try:
        parts = urlsplit(value)
    except ValueError:
        return fallback
    if parts.scheme != 'https' or parts.netloc != 'github.com':
        return fallback
    return quote(value, safe=':/?#=&%')


def actor(record):
    user = record.get('user') or record.get('actor')
    return user.get('login', 'unknown') if isinstance(user, dict) else 'unknown'


def build_events(snapshot):
    repo, number = snapshot['repository'], snapshot['number']
    seed_url = f'https://github.com/{repo}/issues/{number}'
    entries, undated, seen = [], [], set()

    def add(key, date, title, url, text='', *, category):
        if key in seen:
            return
        seen.add(key)
        identity = f'{repo}:issues:{number}:{key.removeprefix("issue-")}' if key.startswith('issue-') else key
        entry = {'event_id': identity, 'title': title, 'url': github_url(url, seed_url),
                 'text': text or '', 'category': category}
        try:
            entry['date'] = timestamp(date)
        except (ValueError, TypeError):
            undated.append(entry)
        else:
            entries.append(entry)

    issue = snapshot['issue']
    add('issue-open', issue['created_at'], f'Report opened: {issue["title"]}', seed_url,
        issue.get('body'), category='Reports')
    for comment in snapshot['comments']:
        identifier = comment.get('id') or hashlib.sha256(json.dumps(comment, sort_keys=True).encode()).hexdigest()
        add(f'comment:{identifier}', comment.get('created_at'), f'Comment by {actor(comment)}',
            comment.get('html_url'), comment.get('body'), category='Discussion')
        if comment.get('updated_at') and comment.get('updated_at') != comment.get('created_at'):
            add(f'comment-edit:{identifier}', comment['updated_at'], 'Comment edited (current text shown above)',
                comment.get('html_url'), category='Discussion')
    supported = {'closed', 'reopened', 'cross-referenced', 'referenced', 'connected', 'disconnected',
                 'marked_as_duplicate', 'unmarked_as_duplicate'}
    omitted = 0
    for event in snapshot['events']:
        kind = event.get('event')
        if kind == 'commented':
            continue  # The separately paginated comments endpoint supplies this content.
        if kind not in supported:
            omitted += 1
            continue
        identifier = event.get('id') or hashlib.sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()
        # Event 'url' fields point at the JSON API; link the event on the report page instead.
        url = f'{seed_url}#event-{event["id"]}' if type(event.get('id')) is int else seed_url
        title = f'GitHub event: {kind} by {actor(event)}'
        category = 'Reports' if kind in ('closed', 'reopened') else 'Other activity'
        if kind in ('connected', 'disconnected'):
            title += ' (linked item is not identified by the API; check the Development panel on GitHub)'
        target = linked_target(event)
        if target:
            linked_repo, resource, linked_number = target
            category = 'Pull requests' if resource == 'pulls' else 'Reports'
            label = 'PR' if resource == 'pulls' else 'report'
            title = f'{linked_repo} {label} #{linked_number} referenced this report'
            url = f'https://github.com/{linked_repo}/{"pull" if resource == "pulls" else "issues"}/{linked_number}'
        add(f'event:{identifier}', event.get('created_at'), title, url, category=category)
        commit = event.get('commit_id')
        if isinstance(commit, str) and re.fullmatch(r'[0-9a-fA-F]{7,40}', commit):
            add(f'event-commit:{identifier}', event.get('created_at'),
                f'Commit attached to {kind} event: {commit[:12]}',
                github_url(event.get('commit_url'), f'https://github.com/{repo}/commit/{commit}'),
                category='Other activity')
    # Fall back only when no closure event was fetched. GitHub's metadata and event
    # clocks can differ slightly; showing both would invent a second closure.
    if issue.get('closed_at') and not any(
        event.get('event') == 'closed'
        for event in snapshot['events']
    ):
        add('issue-close', issue['closed_at'], 'Report closed (from current issue metadata)', seed_url,
            category='Reports')
    for linked in snapshot['linked']:
        record, kind = linked['record'], linked['kind']
        label = f'{linked["repository"]} {"PR" if kind == "pulls" else "report"} #{linked["number"]}'
        url = f'https://github.com/{linked["repository"]}/{"pull" if kind == "pulls" else "issues"}/{linked["number"]}'
        key = f'{linked["repository"]}:{kind}:{linked["number"]}'
        category = 'Pull requests' if kind == 'pulls' else 'Reports'
        add(key + ':open', record['created_at'], f'Linked {label} opened: {record["title"]}', url,
            record.get('body'), category=category)
        if kind == 'pulls' and record.get('merged_at'):
            add(key + ':merged', record['merged_at'], f'Linked {label} merged; fix effectiveness unverified',
                url, category=category)
        elif record.get('closed_at'):
            add(key + ':closed', record['closed_at'], f'Linked {label} closed', url, category=category)
    entries.sort(key=lambda item: (datetime.fromisoformat(item['date'].replace('Z', '+00:00')),
                                   item['title'], item['url']))
    return entries, undated, omitted


def combined_events(result):
    dated, undated = {}, {}
    for snapshot in result['histories']:
        entries, unknown, _ = build_events(snapshot)
        for group, observations in ((dated, entries), (undated, unknown)):
            for event in observations:
                stored = group.setdefault(event['event_id'], {**event, 'reports': []})
                if snapshot['number'] not in stored['reports']:
                    stored['reports'].append(snapshot['number'])
    return (sorted(dated.values(), key=lambda e: (datetime.fromisoformat(e['date'].replace('Z', '+00:00')),
                                                  e['title'])), list(undated.values()))


def markdown_text(value, limit=600):
    text = ' '.join(str(value).split())
    text = ''.join(char for char in text if ord(char) >= 32 and ord(char) != 127)
    if len(text) > limit:
        text = text[:limit] + ' … [excerpt truncated]'
    text = re.sub(r'([\\`*_{}\[\]#!|])', r'\\\1', text)
    return html.escape(text, quote=False)


def render_timeline(snapshot):
    entries, undated, omitted = build_events(snapshot)
    repo, number, coverage = snapshot['repository'], snapshot['number'], snapshot['coverage']
    lines = [f'# Investigation: {repo} #{number}', '', markdown_text(snapshot['issue']['title']), '',
             f'Source: https://github.com/{repo}/issues/{number}',
             f'Snapshot collected: {snapshot["collected_at"]}',
             f'Issue state at collection: {snapshot["issue"]["state"]}', '',
             '## Collection coverage', '',
             f'- Comments fetched: {len(snapshot["comments"])}; more pages available: {coverage["comments_truncated"]}.',
             f'- Timeline events fetched: {len(snapshot["events"])}; more pages available: {coverage["timeline_truncated"]}.',
             f'- Explicit references discovered: {coverage["discovered_links"]}; not expanded: {coverage["links_not_expanded"]}.',
             f'- Limits: {coverage["max_pages_per_endpoint"]} pages per endpoint and {coverage["max_linked_records"]} linked records.',
             f'- Other activity events omitted from this view: {omitted}.', '',
             'This is a snapshot of explicit GitHub activity, not a complete history or a confirmed recurrence analysis. '
             'A reference, closure, or merge does not prove a shared cause or an effective fix. '
             'The linked records below show the references expanded in this snapshot. '
             'Linked reports and PRs are fetched once; their discussions are not crawled recursively. '
             'Comment excerpts reflect their current text, not necessarily what was written originally.', '']
    if snapshot['warnings']:
        lines += ['## Missing evidence', ''] + [f'- {markdown_text(warning)}' for warning in snapshot['warnings']] + ['']
    lines += ['## Timeline (UTC)', '']
    for entry in entries:
        lines += [f'### {entry["date"]} — {markdown_text(entry["title"])}', '',
                  f'[Source]({entry["url"]})', '']
        if entry['text']:
            lines += [f'> {markdown_text(entry["text"])}', '']
    if undated:
        lines += ['## Evidence without a usable timestamp', '']
        for entry in undated:
            lines += [f'- {markdown_text(entry["title"])} — [Source]({entry["url"]})']
        lines += ['']
    return '\n'.join(lines)
