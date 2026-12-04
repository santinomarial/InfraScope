"""Did an earlier fix reach the version named in a new report?

Evidence comes from GitHub records, never from the model: maintainer comments that
name a fixed-in release, release notes that mention the earlier report or its fix
pull request, and whether a linked pull request's merge commit is in the affected
release tag. The verdict is a sourced lead for review, not proof that a fix worked.
"""

from datetime import datetime, timezone
import re

import github

MAINTAINERS = {'OWNER', 'MEMBER', 'COLLABORATOR'}
VERSION = r'(\d+(?:\.\d+){1,3})'
TAG = re.compile(rf'(?i)^(?:v|release-|version-|[a-z][\w.-]*?-)?{VERSION}$')
FIX_STATEMENT = re.compile(
    rf'(?i)\b(?:fixed|resolved|addressed|landed|shipped|released|included)\b[^.\n]{{0,40}}?'
    rf'\b(?:in|with|since|from)\b[^\n]{{0,30}}?(?:releases/tag/)?\bv?{VERSION}\b')
NEGATION = re.compile(r"(?i)(?:\bnot\b|n't\b|\bnever\b)[^.\n]{0,20}$")


def version_key(version):
    return tuple(int(part) for part in version.split('.'))


def repository_versions(repo, token=None, pages=3):
    """Map each plain release version (no pre-release suffix) to its tag name."""
    tags, _ = github.fetch_pages(f'/repos/{repo}/tags', pages, token)
    versions = {}
    for tag in tags:
        name = tag.get('name') if isinstance(tag, dict) else None
        match = TAG.match(name or '')
        if match:
            versions.setdefault(match[1], name)
    return versions


def repository_releases(repo, token=None, pages=2):
    releases, _ = github.fetch_pages(f'/repos/{repo}/releases', pages, token)
    return [r for r in releases if isinstance(r, dict) and not r.get('draft') and r.get('published_at')]


def affected_versions(issue, repo, known):
    """Versions in the report that are real tags, ranked by how clearly they name the product.

    Crash logs mention module and dependency versions too ("RedisBloom version 8.2.3"),
    so a version written right after the repository's own name, or after "version", ranks first.
    """
    name = repo.split('/')[1].lower()
    names = {name} | ({name.split('-')[0]} if len(name.split('-')[0]) >= 4 else set())
    text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}"
    scores = {}
    for match in re.finditer(rf'(?<![\w.]){VERSION}(?![\w]|\.\d)', text):
        version = match[1]
        if version not in known:
            continue
        before = text[max(0, match.start() - 30):match.start()].lower()
        score = 1
        if any(re.search(rf'\b{re.escape(n)}\b[^\n]{{0,15}}$', before) for n in names):
            score += 4
        if re.search(r'(?:\bversion\b|\bver\b)[\s:=]*v?$', before) or before.endswith('v'):
            score += 2
        best = scores.get(version)
        scores[version] = (max(best[0], score) + 1 if best else score,
                           best[1] if best else text[max(0, match.start() - 40):match.end() + 10].strip())
    ranked = sorted(scores.items(), key=lambda item: (-item[1][0], -version_key(item[0])[0]))
    return [{'version': v, 'tag': known[v], 'score': s, 'context': c} for v, (s, c) in ranked]


def closes(text, number, repo):
    """GitHub's closing keywords ("Fixes #12", "closes owner/repo#12", "resolves <issue URL>")."""
    target = rf'(?:{re.escape(repo)}#|https://github\.com/{re.escape(repo)}/issues/|#){number}\b'
    return bool(re.search(rf'(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+{target}', text or ''))


def mentions(text, number, repo):
    return bool(re.search(rf'(?<![\w/#])#{number}\b|github\.com/{re.escape(repo)}/(?:issues|pull)/{number}\b',
                          text or '', re.I))


def first_release_mentioning(releases, number, repo, known):
    for release in sorted(releases, key=lambda r: r['published_at']):
        match = TAG.match(release.get('tag_name') or '')
        if match and match[1] in known and mentions(release.get('body'), number, repo):
            return match[1], release
    return None, None


def sentence_around(text, match, limit=220):
    """The sentence containing a match, with Markdown link targets removed for reading."""
    start = max(text.rfind('\n', 0, match.start()), text.rfind('. ', 0, match.start()) + 1, 0)
    ends = [i for i in (text.find('\n', match.end()), text.find('. ', match.end())) if i != -1]
    sentence = text[start:min(ends) if ends else len(text)].strip(' .\n')
    sentence = re.sub(r'\[([^\]]+)\]\([^)\s]*\)', r'\1', sentence)
    return sentence if len(sentence) <= limit else sentence[:limit - 1] + '…'


def fix_evidence(snapshot, repo, releases, known):
    """Collect sourced evidence of where the earlier report's fix shipped."""
    evidence, number = [], snapshot['number']
    for comment in snapshot.get('comments', []):
        if comment.get('author_association') not in MAINTAINERS:
            continue
        body = comment.get('body') or ''
        for match in FIX_STATEMENT.finditer(body):
            if match[1] in known and not NEGATION.search(body[max(0, match.start() - 25):match.start()]):
                login = (comment.get('user') or {}).get('login') or 'maintainer'
                role = comment['author_association'].lower()
                evidence.append({'kind': 'maintainer_statement', 'version': match[1],
                                 'quote': f'{login} ({role}): {sentence_around(body, match)}',
                                 'url': comment.get('html_url'),
                                 'author': (comment.get('user') or {}).get('login'),
                                 'date': comment.get('created_at')})
    version, release = first_release_mentioning(releases, number, repo, known)
    if version:
        evidence.append({'kind': 'release_notes', 'version': version, 'url': release.get('html_url'),
                         'quote': f'Release notes for {release["tag_name"]} mention #{number}.'})
    for link in snapshot.get('linked', []):
        record = link.get('record') or {}
        if link.get('kind') != 'pulls' or link.get('repository') != repo or not record.get('merged_at'):
            continue
        # A cross-reference is not a fix. Count only PRs that use GitHub's closing keywords for this issue.
        if not closes(f"{record.get('title') or ''}\n{record.get('body') or ''}", number, repo):
            continue
        evidence.append({'kind': 'merged_pr', 'number': link['number'], 'sha': record.get('merge_commit_sha'),
                         'url': record.get('html_url'), 'date': record['merged_at'],
                         'quote': f'PR #{link["number"]} merged {record["merged_at"][:10]}: {record.get("title", "")[:120]}'})
        version, release = first_release_mentioning(releases, link['number'], repo, known)
        if version:
            evidence.append({'kind': 'release_notes', 'version': version, 'url': release.get('html_url'),
                             'quote': f'Release notes for {release["tag_name"]} mention PR #{link["number"]}.'})
    return evidence


def contains_commit(repo, tag, sha, token=None):
    """True when the tag's history contains the commit; None when GitHub cannot say."""
    if not sha:
        return None
    try:
        comparison, _ = github.request_json(f'/repos/{repo}/compare/{tag}...{sha}', token)
    except RuntimeError:
        return None
    status = comparison.get('status') if isinstance(comparison, dict) else None
    return {'behind': True, 'identical': True, 'ahead': False, 'diverged': False}.get(status)


def verdict(number, affected, evidence):
    versions = sorted({e['version'] for e in evidence if e.get('version')}, key=version_key)
    fixed_in = versions[0] if versions else None
    ancestry = [e for e in evidence if e['kind'] == 'merged_pr' and e.get('contained') is not None]
    if not evidence:
        return 'no_fix_found', (f'No fix for #{number} was found in its linked pull requests, '
                                'maintainer comments or release notes.'), fixed_in
    if not affected:
        where = f'release {fixed_in}' if fixed_in else 'a merged pull request'
        return 'version_unknown', (f'The fix for #{number} is recorded in {where}, but this report does not '
                                   'name a version that matches a release tag.'), fixed_in
    version = affected['version']
    included = any(e['contained'] for e in ancestry) or (fixed_in and version_key(version) >= version_key(fixed_in))
    if included:
        return 'fix_included', (f'{version} should already include the fix for #{number}'
                                f'{f" (first in {fixed_in})" if fixed_in else ""}. If the same failure occurs '
                                f'in {version}, this may be a recurrence; check the fix and the failure.'), fixed_in
    if fixed_in:
        return 'fix_missing', (f'{version} predates the fix for #{number}, first released in {fixed_in}. '
                               f'Upgrading to {fixed_in} is the documented remedy.'), fixed_in
    if ancestry:
        pr = ancestry[0]['number']
        return 'fix_missing', (f'PR #{pr}, the linked fix for #{number}, is not in the history of {version}. '
                               'A backport under another commit would not show here.'), fixed_in
    return 'version_unknown', (f'A fix for #{number} was merged, but GitHub could not say whether {version} '
                               'contains it.'), fixed_in


def check_fix(repo, seed_snapshot, candidate_snapshot, token=None, cache=None):
    """Assess whether the candidate's recorded fix reached the seed report's version."""
    cache = cache if cache is not None else {}
    if 'versions' not in cache:
        cache['versions'] = repository_versions(repo, token)
        cache['releases'] = repository_releases(repo, token)
    known, releases = cache['versions'], cache['releases']
    affected = affected_versions(seed_snapshot['issue'], repo, known)
    evidence = fix_evidence(candidate_snapshot, repo, releases, known)
    chosen = affected[0] if affected else None
    for item in evidence:
        if item['kind'] == 'merged_pr' and chosen:
            item['contained'] = contains_commit(repo, chosen['tag'], item.get('sha'), token)
    status, message, fixed_in = verdict(candidate_snapshot['number'], chosen, evidence)
    return {'verdict': status, 'message': message, 'affected_version': chosen and chosen['version'],
            'affected_context': chosen and chosen['context'], 'other_versions': [a['version'] for a in affected[1:4]],
            'fixed_in': fixed_in, 'evidence': evidence,
            'checked_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
            'notice': 'Release and commit records show where a fix shipped, not that it worked.'}
