"""Collect a bounded sample per year with an auditable collection manifest."""

from datetime import datetime, timezone
import json
import sqlite3
import time

from github import fetch_issue_year
from storage import save_issues


def collect_years(connection, repo, start, end, per_year, label, output, token=None, bug_title=False):
    if not 1970 <= start <= end <= datetime.now(timezone.utc).year:
        raise ValueError('Choose an ordered year range ending no later than the current year.')
    if not 1 <= per_year <= 100:
        raise ValueError('Use between 1 and 100 reports per year.')
    manifest = {'version': 1, 'kind': 'year_sample', 'repository': repo,
                'collected_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
                'selection': 'bug in:title' if bug_title else f'label:{label}',
                'label': None if bug_title else label, 'start_year': start, 'end_year': end, 'per_year': per_year,
                'sampling': 'Earliest matching reports in each requested year; not a random sample.',
                'status': 'collecting', 'years': [], 'records': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    # Claim a new path before any network work; completed labels/data are never overwritten.
    with output.open('x', encoding='utf-8') as stream:
        json.dump(manifest, stream, indent=2)

    def checkpoint():
        temporary = output.with_name(output.name + '.partial')
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump(manifest, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
        temporary.replace(output)

    try:
        for year in range(start, end + 1):
            if year != start:
                # Respect the separate search endpoint's per-minute limit.
                time.sleep(2.1 if token else 7)
            records, coverage = fetch_issue_year(repo, year, per_year, label, token, bug_title)
            save_issues(connection, repo, records)
            # Retain the fields used by retrieval, rather than all API metadata.
            keys = ('number', 'title', 'body', 'state', 'html_url', 'created_at', 'updated_at')
            manifest['records'].extend({key: record.get(key) for key in keys} for record in records)
            manifest['years'].append(coverage)
            checkpoint()
            print(f'{year}: stored {len(records)} of {coverage["total_matches"]} matches; '
                  f'capped={coverage["capped"]}; incomplete={coverage["incomplete_results"]}', flush=True)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        manifest.update(status='interrupted', error=str(error))
        checkpoint()
        raise
    manifest['status'] = 'complete_with_incomplete_search_results' if any(
        year['incomplete_results'] for year in manifest['years']) else 'complete'
    checkpoint()
    return manifest
