"""Small presentation adapters; investigation and ranking stay in the core modules."""

import json
from pathlib import Path
import re

from github import REPO, normalize_repository
from history import combined_events, save_history
from investigation import load_investigation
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
    if not results:
        return None
    latest = max(results, key=lambda r: instant(r['created_at']))
    return load_investigation(connection, repo, latest['seed'])


def load_demo(connection):
    records = json.loads((ROOT / 'evaluation/redis-pairs.json').read_text())['records']
    snapshots = json.loads((ROOT / 'examples/demo-histories.json').read_text())
    save_issues(connection, 'redis/redis', records)
    for snapshot in snapshots:
        save_issues(connection, 'redis/redis', [snapshot['issue']])
        save_history(connection, snapshot)


def event_category(event):
    return event['category']
