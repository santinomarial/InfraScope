"""Small presentation adapters; investigation and ranking stay in the core modules."""

import json
from pathlib import Path
import re

from github import REPO, normalize_repository
from history import build_events, save_history
from relationships import instant
from storage import save_issues

ROOT = Path(__file__).resolve().parent


def repository_target(value):
    match = re.fullmatch(rf'(?:https://github\.com/)?({REPO})/?(?:[?#].*)?', value.strip())
    return normalize_repository(match[1]) if match else None


def issue_repository(value):
    match = re.fullmatch(rf'https://github\.com/({REPO})/issues/[1-9][0-9]*/?(?:[?#].*)?', value.strip())
    return normalize_repository(match[1]) if match else None


def parse_issue(value, repo):
    value = value.strip()
    if re.fullmatch(r'#?[1-9][0-9]*', value):
        return int(value.lstrip('#'))
    match = re.fullmatch(r'https://github\.com/([^/]+/[^/]+)/issues/([1-9][0-9]*)/?(?:[?#].*)?', value)
    if match and normalize_repository(match[1]) == repo:
        return int(match[2])
    raise ValueError('Enter a positive issue number or an issue URL from the selected repository.')


def collection_stats(connection, repo):
    row = connection.execute('SELECT COUNT(*), MIN(created_at), MAX(created_at) FROM issues WHERE repository=?', (repo,)).fetchone()
    table = connection.execute("SELECT 1 FROM sqlite_master WHERE name='history_snapshots'").fetchone()
    histories = connection.execute('SELECT COUNT(*) FROM history_snapshots WHERE repository=?', (repo,)).fetchone()[0] if table else 0
    years = [{'Year': r[0], 'Reports': r[1]} for r in connection.execute(
        'SELECT substr(created_at,1,4),COUNT(*) FROM issues WHERE repository=? GROUP BY 1 ORDER BY 1', (repo,))]
    return {'reports': row[0], 'first': row[1], 'last': row[2], 'histories': histories, 'years': years}


def latest_saved(connection, repo):
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='investigations'").fetchone():
        return None
    results = [json.loads(r[0]) for r in connection.execute('SELECT payload FROM investigations WHERE repository=?', (repo,))]
    return max(results, key=lambda r: instant(r['created_at'])) if results else None


def load_demo(connection):
    records = json.loads((ROOT / 'evaluation/redis-pairs.json').read_text())['records']
    snapshots = json.loads((ROOT / 'examples/demo-histories.json').read_text())
    save_issues(connection, 'redis/redis', records)
    for snapshot in snapshots:
        save_issues(connection, 'redis/redis', [snapshot['issue']])
        save_history(connection, snapshot)


def combined_events(result):
    dated, undated = {}, {}
    for snapshot in result['histories']:
        entries, unknown, _ = build_events(snapshot)
        for group, observations in ((dated, entries), (undated, unknown)):
            for event in observations:
                key = event['event_id']
                stored = group.setdefault(key, {**event, 'reports': []})
                if snapshot['number'] not in stored['reports']:
                    stored['reports'].append(snapshot['number'])
    return sorted(dated.values(), key=lambda e: (instant(e['date']), e['title'])), list(undated.values())


def event_category(event):
    title = event['title']
    if 'PR #' in title:
        return 'Pull requests'
    if title.startswith('Comment'):
        return 'Discussion'
    if ('opened:' in title or title.startswith(('Report closed', 'GitHub event: closed',
                                               'GitHub event: reopened'))):
        return 'Reports'
    return 'Other activity'
