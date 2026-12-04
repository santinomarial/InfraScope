"""Run the app's live investigation path on each sampled issue; append results as JSON lines.

Needs GITHUB_TOKEN and an OpenAI key in .streamlit/secrets.toml; about 40 gpt-4.1 requests.
Issues already in results.jsonl are skipped, so move it aside to rerun from scratch.
"""
import json, os, sys, time, tomllib, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
from storage import connect_database, save_issues
from github import starting_issues
from investigation import trace_report, case_conclusion, judgment_summary
key = tomllib.load(open(os.path.join(REPO, '.streamlit', 'secrets.toml'), 'rb'))['openai']['api_key']
token = os.environ.get('GITHUB_TOKEN')
assert token, 'GITHUB_TOKEN missing'
db = connect_database(os.path.join(HERE, 'random.sqlite3'))
done = set()
out_path = os.path.join(HERE, 'results.jsonl')
if os.path.exists(out_path):
    done = {(r['repo'], r['number']) for r in map(json.loads, open(out_path))}
for item in json.load(open(os.path.join(HERE, 'sample.json'))):
    if (item['repo'], item['number']) in done:
        continue
    row = dict(item); t = time.time()
    try:
        repo = item['repo'].lower()
        save_issues(db, repo, starting_issues(repo, token))
        r = trace_report(db, repo, item['number'], 2, 1, 3, token, False, False, 'gpt-4.1',
                         judge_api_key=key, discover=True)
        row.update(ok=True, searched=r['eligible_older_reports'], finding=case_conclusion(r),
                   discovery=r.get('discovery'), failures=r['failures'],
                   warnings=r.get('reference_lookup_warnings', []),
                   candidates=[{'number': c['number'], 'title': c['title'], 'url': c['url'],
                                'selected_by': c.get('selected_by'), 'refs': len(c['explicit_references']),
                                'history': c['history_available'],
                                'label': c.get('judge', {}).get('relationship'),
                                'proposed': c.get('judge', {}).get('proposed_relationship'),
                                'summary': judgment_summary(c['judge']) if 'judge' in c else None,
                                'rationale': c.get('judge', {}).get('rationale', '')[:600],
                                'valid_quotes': len(c.get('judge', {}).get('citations', [])),
                                'bad_quotes': len(c.get('judge', {}).get('invalid_citations', [])),
                                'judge_error': c.get('judge_error')} for c in r['comparisons']])
    except Exception as error:
        row.update(ok=False, error=f'{type(error).__name__}: {error}', trace=traceback.format_exc()[-1500:])
    row['seconds'] = round(time.time() - t, 1)
    with open(out_path, 'a') as f:
        f.write(json.dumps(row) + '\n')
    print(item['repo'], item['number'], 'ok' if row.get('ok') else row.get('error'), row['seconds'], flush=True)
