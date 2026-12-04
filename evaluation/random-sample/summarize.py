"""Print summary numbers for the random public bug report check (offline, standard library only)."""
import json
import os
import statistics
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))

rows = [json.loads(line) for line in open(os.path.join(HERE, 'results.jsonl')) if line.strip()]
ok = [r for r in rows if r.get('ok')]
candidates = [c for r in ok for c in r['candidates']]
valid = sum(c['valid_quotes'] for c in candidates)
bad = sum(c['bad_quotes'] for c in candidates)
downgraded = Counter((c['proposed'], c['label']) for c in candidates if c['proposed'] != c['label'])

print(f"Issues completed: {len(ok)}/{len(rows)}")
print(f"Median seconds per issue: {statistics.median(r['seconds'] for r in rows):.1f}")
print(f"Judge errors: {sum(1 for c in candidates if c.get('judge_error'))}")
print(f"Candidates: {len(candidates)}")
for source, n in Counter(c['selected_by'] for c in candidates).most_common():
    print(f"  {source}: {n}")
print("Labels:")
for label, n in Counter(c['label'] for c in candidates).most_common():
    print(f"  {label}: {n}")
total = valid + bad
print(f"Quotations: {total}, discarded as not found word for word: {bad} ({bad / total:.0%})" if total else "Quotations: 0")
print(f"Labels changed by evidence gates: {sum(downgraded.values())}")
for (proposed, final), n in downgraded.items():
    print(f"  {proposed} -> {final}: {n}")

links = json.load(open(os.path.join(HERE, 'github-links.json')))['links']
print("Issues with GitHub-recorded links:")
for key, entry in links.items():
    repo, number = key.split('#')
    row = next(r for r in rows if r['repo'] == repo and r['number'] == int(number))
    shortlist = ', '.join(f"#{c['number']} {c['label']} ({c['selected_by']})" for c in row['candidates'])
    older = entry.get('older_links', [])
    found = [n for n in older if n in {c['number'] for c in row['candidates']}]
    print(f"  {key}: older links {older or 'none'}; shortlisted {len(found)}/{len(older)}; shortlist: {shortlist}")
