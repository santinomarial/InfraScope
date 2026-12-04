"""Rerun the fix check on the random-sample investigations and write fix-checks.json.

Needs random.sqlite3 from run.py and GITHUB_TOKEN (about 5 GitHub requests per issue, no model calls).
"""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from investigation import refresh_fix_checks  # noqa: E402
from storage import connect_database  # noqa: E402

connection = connect_database(HERE / 'random.sqlite3')
rows = []
for line in open(HERE / 'results.jsonl'):
    item = json.loads(line)
    result = refresh_fix_checks(connection, item['repo'].lower(), item['number'], os.environ.get('GITHUB_TOKEN'))
    recorded = {c['number'] for c in item['candidates']}  # The 40 matches in results.jsonl.
    for candidate in result['comparisons']:
        if candidate['number'] not in recorded:
            continue
        check = candidate.get('fix_check', {})
        rows.append({'issue': f'{item["repo"]}#{item["number"]}', 'candidate': candidate['number'],
                     'judge_label': candidate.get('judge', {}).get('relationship'),
                     'shown_in_app': candidate.get('judge', {}).get('relationship') != 'unrelated',
                     'verdict': check.get('verdict'), 'affected_version': check.get('affected_version'),
                     'fixed_in': check.get('fixed_in'), 'message': check.get('message'),
                     'evidence': [{k: e.get(k) for k in ('kind', 'version', 'contained', 'quote', 'url')}
                                  for e in check.get('evidence', [])]})
(HERE / 'fix-checks.json').write_text(json.dumps(rows, indent=1, ensure_ascii=False) + '\n')
print(f'{len(rows)} candidates written to fix-checks.json')
