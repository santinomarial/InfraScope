"""Minimal GitHub REST client shared by issue collection and history collection."""

from datetime import datetime, timezone
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


REPO = r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+'
ENDPOINT = (rf'/repos/{REPO}/(?:commits(?:/[0-9a-f]{{40,64}})?|issues|(?:issues|pulls)/[1-9][0-9]*(?:/comments|/timeline)?'
            # Fix checks: release tags, release notes, and whether a tag contains a commit.
            rf'|tags|releases|compare/[A-Za-z0-9_.-]+\.\.\.[0-9a-f]{{40,64}})')


def normalize_repository(value):
    if not isinstance(value, str) or not re.fullmatch(REPO, value):
        raise ValueError('Use a repository in owner/name format.')
    return value.lower()


def rate_limit_reset(headers):
    """Describe when GitHub will accept requests again, if it said so."""
    retry_after = headers.get('Retry-After')
    if retry_after and retry_after.isdigit():
        return f'in {retry_after} seconds'
    reset = headers.get('X-RateLimit-Reset')
    if reset and reset.isdigit():
        when = datetime.fromtimestamp(int(reset), timezone.utc)
        return 'after ' + when.isoformat().replace('+00:00', 'Z')
    return 'later'


def request_json(path, token=None, params=None):
    # Construct requests ourselves; never send credentials to a URL from report text.
    if path != '/search/issues' and not re.fullmatch(ENDPOINT, path):
        raise ValueError('Unsupported GitHub endpoint.')
    url = 'https://api.github.com' + path
    if params:
        url += '?' + urlencode(params)
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'InfraScope',
               'X-GitHub-Api-Version': '2022-11-28'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    try:
        with urlopen(Request(url, headers=headers), timeout=30) as response:
            return json.load(response), 'rel="next"' in response.headers.get('Link', '')
    except HTTPError as error:
        try:
            detail = error.read(4096).decode('utf-8', 'replace').lower()
        except OSError:
            detail = ''
        error.close()
        error_headers = error.headers or {}
        # Secondary limits can arrive as a bare 403 whose message names the rate limit.
        if (error.code == 429 or error_headers.get('Retry-After')
                or (error.code == 403 and (error_headers.get('X-RateLimit-Remaining') == '0'
                                           or 'rate limit' in detail))):
            raise RuntimeError(f'GitHub rate-limited the request; retry {rate_limit_reset(error_headers)}. '
                               'Setting GITHUB_TOKEN raises the limit.') from error
        if error.code == 409 and path.endswith('/commits'):
            return [], False  # GitHub returns 409 for an empty repository.
        if error.code == 403:
            hint = 'Check GITHUB_TOKEN permissions.' if token else 'Private repositories need a GITHUB_TOKEN.'
            raise RuntimeError(f'GitHub denied access to {path}. {hint}') from error
        if error.code == 404:
            raise RuntimeError(f'{path} was not found or is inaccessible.') from error
        raise RuntimeError(f'GitHub returned HTTP {error.code} for {path}.') from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError('Could not reach GitHub. Check your connection and retry.') from error


def fetch_pages(path, max_pages, token, params=None):
    """Fetch up to max_pages of a list endpoint; report whether more pages remain."""
    records, truncated = [], False
    for page in range(1, max_pages + 1):
        batch, truncated = request_json(path, token, {**(params or {}), 'per_page': 100, 'page': page})
        if not isinstance(batch, list) or any(not isinstance(item, dict) for item in batch):
            raise ValueError('Expected a JSON array of GitHub objects.')
        records.extend(batch)
        if not truncated:
            break
    return records, truncated


def fetch_issues(repo, max_pages=1, token=None, label=None, oldest_first=False):
    """Fetch a bounded sample, excluding PRs (which share the issues endpoint)."""
    params = {'state': 'all', 'sort': 'created', 'direction': 'asc' if oldest_first else 'desc'}
    if label:
        params['labels'] = label
    records, _ = fetch_pages(f'/repos/{normalize_repository(repo)}/issues', max_pages, token, params)
    return [item for item in records if 'pull_request' not in item]


def fetch_issue_year(repo, year, limit=100, label='class:bug', token=None, bug_title=False):
    """Take a reproducible bounded slice of one year's bug-labeled reports."""
    repo = normalize_repository(repo)
    if type(year) is not int or not 1970 <= year <= datetime.now(timezone.utc).year:
        raise ValueError('Choose a year from 1970 through the current year.')
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Per-year sample size must be between 1 and 100.')
    if not bug_title and (not isinstance(label, str) or not label.strip() or any(c in label for c in '\n\r"')):
        raise ValueError('Use a nonempty GitHub label without quotes or line breaks.')
    selection = 'bug in:title' if bug_title else f'label:"{label}"'
    query = f'repo:{repo} is:issue {selection} created:{year}-01-01..{year}-12-31'
    response, more = request_json('/search/issues', token,
                                  {'q': query, 'sort': 'created', 'order': 'asc',
                                   'per_page': limit, 'page': 1})
    if (not isinstance(response, dict) or not isinstance(response.get('items'), list)
            or type(response.get('total_count')) is not int
            or type(response.get('incomplete_results')) is not bool):
        raise ValueError('Invalid GitHub search response.')
    records = response['items']
    if any(not isinstance(item, dict) or 'pull_request' in item
           or not str(item.get('created_at', '')).startswith(f'{year}-')
           or not str(item.get('html_url', '')).lower().startswith(f'https://github.com/{repo}/issues/')
           for item in records):
        raise ValueError('Search returned a PR, another repository, or a report outside the requested year.')
    coverage = {'year': year, 'query': query, 'returned': len(records),
                'total_matches': response['total_count'],
                'capped': more or response['total_count'] > len(records),
                'incomplete_results': response['incomplete_results']}
    return records, coverage

def starting_issues(repo, token=None):
    """Get one page of issues, including reports buried behind recent pull requests."""
    repo = normalize_repository(repo)
    batch, more = fetch_pages(f'/repos/{repo}/issues', 1, token,
                              {'state': 'all', 'sort': 'created', 'direction': 'desc'})
    issues = [record for record in batch if 'pull_request' not in record]
    if issues or not more:
        return issues
    result, _ = request_json('/search/issues', token, {
        'q': f'repo:{repo} is:issue', 'sort': 'created', 'order': 'desc', 'per_page': 100})
    if not isinstance(result, dict) or not isinstance(result.get('items'), list):
        raise ValueError('Invalid issue search response from GitHub.')
    if result.get('incomplete_results') and not result['items']:
        raise RuntimeError('GitHub could not finish the issue search. Try opening the repository again.')
    for record in result['items']:
        if (not isinstance(record, dict) or 'pull_request' in record or
                not str(record.get('html_url', '')).lower().startswith(f'https://github.com/{repo}/issues/')):
            raise ValueError('GitHub returned an issue outside the selected repository.')
    return result['items']


def search_older_issues(repo, before, terms, token=None, per_query=50, group_size=6):
    """Ask GitHub search for reports opened before `before` that share the seed's words.

    GitHub allows at most five boolean operators per query, so the terms are split
    into two OR groups (title-derived terms first). Results are a relevance-ordered
    lead list, not a complete or unbiased sample of the repository's history.
    """
    repo = normalize_repository(repo)
    cutoff = datetime.fromisoformat(before.replace('Z', '+00:00')).astimezone(timezone.utc)
    stamp = cutoff.strftime('%Y-%m-%dT%H:%M:%SZ')
    words = list(dict.fromkeys(t for t in terms if isinstance(t, str) and re.fullmatch(r'[^\W_]{3,40}', t)))
    groups = [group for group in (words[:group_size], words[group_size:2 * group_size]) if group]
    found, queries, incomplete, total = {}, [], False, 0
    for group in groups:
        query = f'repo:{repo} is:issue created:<{stamp} ' + ' OR '.join(group)
        response, _ = request_json('/search/issues', token,
                                   {'q': query, 'per_page': per_query, 'page': 1})
        if (not isinstance(response, dict) or not isinstance(response.get('items'), list)
                or type(response.get('total_count')) is not int
                or type(response.get('incomplete_results')) is not bool):
            raise ValueError('Invalid GitHub search response.')
        for item in response['items']:
            if (not isinstance(item, dict) or 'pull_request' in item
                    or not str(item.get('html_url', '')).lower().startswith(f'https://github.com/{repo}/issues/')):
                raise ValueError('GitHub search returned a PR or a report outside the selected repository.')
            try:
                opened = datetime.fromisoformat(str(item.get('created_at')).replace('Z', '+00:00'))
                if opened.tzinfo is None:
                    raise ValueError('Timestamp has no timezone.')
            except ValueError as error:
                raise ValueError('GitHub search returned an invalid issue creation timestamp.') from error
            if opened < cutoff:
                found.setdefault(item.get('number'), item)
        queries.append(query)
        total += response['total_count']
        incomplete = incomplete or bool(response.get('incomplete_results'))
    return list(found.values()), {'queries': queries, 'returned': len(found),
                                  'total_matches': total, 'incomplete_results': incomplete}


def recent_commits(repo, token=None):
    records, _ = request_json(f'/repos/{normalize_repository(repo)}/commits', token, {'per_page': 10})
    if not isinstance(records, list):
        raise ValueError('Invalid commit list from GitHub.')
    return [(item['sha'], item['commit']['message'].splitlines()[0][:180])
            for item in records if isinstance(item, dict)
            and re.fullmatch(r'[0-9a-f]{40,64}', str(item.get('sha', '')))
            and isinstance(item.get('commit'), dict) and item['commit'].get('message')]
