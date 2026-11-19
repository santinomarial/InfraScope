"""Build a bounded, source-linked review of changes on the default branch."""

from collections import defaultdict
import json
import re

import github


# Match identifiers on added/removed lines only. Commit subjects give the
# reader context, but never contribute to these findings.
SIGNALS = {
    'Timing and waits': re.compile(r'\b(?:[\w:]*(?:deadline|timeout|sleep_for|wait_for|sleep_until|steady_clock|monotonic|jitter)[\w:]*)\b', re.I),
    'Compiler and platform compatibility': re.compile(r'\b(?:AppleClang|__clang__|_MSC_VER|_WIN32|__APPLE__|libstdc\+\+|macos-\d+|clang(?:\+\+)?(?:-\d+)?)', re.I),
    'Sanitizer configuration': re.compile(r'\b(?:ASAN_OPTIONS|TSAN_OPTIONS|UBSAN_OPTIONS|fsanitize=[\w,-]+)\b', re.I),
}


def summarize(detail, sha, more):
    if not isinstance(detail, dict) or detail.get('sha') != sha or not isinstance(detail.get('files'), list):
        raise ValueError('GitHub returned incomplete commit details.')
    files = {}
    for item in detail['files']:
        path = item['filename']
        signals = {}
        patch = item.get('patch') or ''
        for line in patch.splitlines():
            if line.startswith(('+', '-')):
                for name, pattern in SIGNALS.items():
                    hits = {m.group()[:80] for m in pattern.finditer(line[1:])}
                    if hits:
                        sides = signals.setdefault(name, {'+': set(), '-': set()})
                        sides[line[0]].update(hits)
        files[path] = {
            'add': item['additions'], 'remove': item['deletions'], 'patch': bool(patch),
            'signals': {name: {side: sorted(words)[:8] for side, words in sides.items()}
                        for name, sides in signals.items()},
        }
    return {'files': files, 'more': more}


def review(connection, repo, token=None):
    commits = github.recent_commits(repo, token)
    connection.execute('CREATE TABLE IF NOT EXISTS commit_file_reviews_v2 '
                       '(repo TEXT, sha TEXT, payload TEXT, PRIMARY KEY(repo, sha))')
    evidence = []
    failure = None
    for sha, title in commits:
        row = connection.execute('SELECT payload FROM commit_file_reviews_v2 WHERE repo=? AND sha=?',
                                 (repo, sha)).fetchone()
        if row:
            summary = json.loads(row[0])
        else:
            try:
                detail, more = github.request_json(f'/repos/{repo}/commits/{sha}', token, {'per_page': 100})
                summary = summarize(detail, sha, more)
            except (ValueError, RuntimeError) as error:
                failure = str(error)
                break
            with connection:
                connection.execute('INSERT OR REPLACE INTO commit_file_reviews_v2 VALUES (?,?,?)',
                                   (repo, sha, json.dumps(summary)))
        evidence.append({'sha': sha, 'title': title, **summary})
    return {'sample': len(commits), 'commits': evidence, 'error': failure}


def findings(commits):
    paths, signals = defaultdict(list), defaultdict(list)
    for commit in commits:
        matched = set()
        for path, change in commit['files'].items():
            paths[path].append(commit)
            matched.update(change['signals'])
        for signal in matched:
            signals[signal].append(commit)
    def ranked(groups):
        return sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0]))
    return ranked(paths), ranked(signals)
