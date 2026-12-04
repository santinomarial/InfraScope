"""Reproducible random sample of public bug reports (seed 20261203).

Uses the authenticated `gh` CLI. GitHub search results change over time, so a rerun
may not reproduce the frozen sample.json exactly; writes sample.json next to this file.
"""
import json, os, random, subprocess, datetime, sys
HERE = os.path.dirname(os.path.abspath(__file__))
rng = random.Random(20261203)
def gh(path):
    out = subprocess.run(['gh', 'api', '-H', 'Accept: application/vnd.github+json', path], capture_output=True, text=True)
    if out.returncode: raise RuntimeError(out.stderr[:200])
    return json.loads(out.stdout)
start = datetime.date(2025, 1, 1); days = 330
picked, seen_repos, stars_cache, tries = [], set(), {}, 0
while len(picked) < 20 and tries < 80:
    tries += 1
    day = start + datetime.timedelta(days=rng.randrange(days))
    q = f'is:issue label:bug created:{day} comments:>=2'
    res = gh(f'search/issues?q={q.replace(" ", "+")}&per_page=100')
    items = [i for i in res['items'] if 'pull_request' not in i]
    rng.shuffle(items)
    for it in items[:15]:
        repo = it['repository_url'].split('repos/')[1]
        if repo.lower() in seen_repos: continue
        if repo not in stars_cache:
            try: stars_cache[repo] = gh(f'repos/{repo}')['stargazers_count']
            except Exception: stars_cache[repo] = 0
        if stars_cache[repo] < 200: continue
        seen_repos.add(repo.lower())
        picked.append({'repo': repo, 'number': it['number'], 'title': it['title'], 'url': it['html_url'],
                       'created_at': it['created_at'], 'state': it['state'], 'comments': it['comments'], 'stars': stars_cache[repo]})
        print(len(picked), day, repo, it['number'], stars_cache[repo], it['title'][:70], file=sys.stderr)
        break
json.dump(picked, open(os.path.join(HERE, 'sample.json'), 'w'), indent=1)
