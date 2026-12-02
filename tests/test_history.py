import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import github
import history
import infrascope
import storage


def record(number, title='Synthetic bug', created='2026-01-01T00:00:00Z'):
    return {'number': number, 'title': title, 'body': 'Synthetic evidence only.', 'state': 'open',
            'created_at': created, 'updated_at': created, 'closed_at': None,
            'html_url': f'https://github.com/demo/demo/issues/{number}'}


def cross_reference(number=2, repo='demo/demo', kind='pull', event_id=100):
    return {'id': event_id, 'event': 'cross-referenced', 'created_at': '2026-01-03T00:00:00Z',
            'source': {'issue': {'html_url': f'https://github.com/{repo}/{kind}/{number}'}}}


def snapshot():
    return {
        'version': 1, 'repository': 'demo/demo', 'number': 1, 'collected_at': '2026-02-01T00:00:00Z',
        'issue': record(1),
        'comments': [{'id': 10, 'body': 'It still happens after restart.', 'user': {'login': 'example'},
                      'created_at': '2026-01-04T00:00:00Z', 'updated_at': '2026-01-05T00:00:00Z',
                      'html_url': 'https://github.com/demo/demo/issues/1#issuecomment-10'}],
        'events': [cross_reference(),
                   {'id': 10, 'event': 'commented', 'created_at': '2026-01-04T00:00:00Z'},
                   {'id': 11, 'event': 'closed', 'created_at': '2026-01-03T02:00:00Z',
                    'commit_id': 'a' * 40, 'actor': {'login': 'maintainer'}},
                   {'id': 12, 'event': 'reopened', 'created_at': '2026-01-04T00:00:00Z'},
                   {'id': 13, 'event': 'labeled', 'created_at': '2026-01-01T00:00:00Z'}],
        'linked': [{'repository': 'demo/demo', 'kind': 'pulls', 'number': 2,
                    'record': {**record(2, 'Proposed change', '2025-12-31T00:00:00Z'),
                               'state': 'closed', 'merged_at': '2026-01-03T01:00:00Z',
                               'closed_at': '2026-01-03T01:00:00Z'}}],
        'coverage': {'max_pages_per_endpoint': 2, 'max_linked_records': 5,
                     'comments_truncated': False, 'timeline_truncated': False,
                     'discovered_links': 1, 'links_not_expanded': 0}, 'warnings': [],
    }


class HistoryTests(unittest.TestCase):
    def test_event_category_comes_from_github_activity(self):
        data = snapshot()
        data['issue']['title'] = 'Build fails after PR #42'
        data['linked'].append({'repository': 'demo/demo', 'kind': 'issues', 'number': 3,
                               'record': record(3, 'Regression after PR #42')})
        events, _, _ = history.build_events(data)
        categories = {event['event_id']: event['category'] for event in events}
        self.assertEqual(categories['demo/demo:issues:1:open'], 'Reports')
        self.assertEqual(categories['demo/demo:issues:3:open'], 'Reports')
        self.assertEqual(categories['demo/demo:pulls:2:merged'], 'Pull requests')
        self.assertEqual(categories['comment:10'], 'Discussion')

    def test_chronological_events_reopen_merge_and_comment_deduplication(self):
        events, undated, omitted = history.build_events(snapshot())
        self.assertEqual(events[0]['date'], '2025-12-31T00:00:00Z')
        self.assertEqual([e['date'] for e in events], sorted(e['date'] for e in events))
        titles = [event['title'] for event in events]
        self.assertEqual(sum(title.startswith('Comment by') for title in titles), 1)
        self.assertTrue(any('fix effectiveness unverified' in title for title in titles))
        self.assertTrue(any('reopened' in title for title in titles))
        self.assertTrue(any('Comment edited' in title for title in titles))
        self.assertEqual(omitted, 1)
        self.assertEqual(undated, [])

    def test_missing_dates_are_separate_and_timezones_normalize(self):
        data = snapshot()
        data['comments'][0]['created_at'] = None
        data['events'][0]['created_at'] = '2026-01-03T01:00:00+01:00'
        events, undated, _ = history.build_events(data)
        self.assertEqual(len(undated), 1)
        reference = next(event for event in events if 'referenced this report' in event['title'])
        self.assertEqual(reference['date'], '2026-01-03T00:00:00Z')

    def test_fractional_timestamps_sort_after_the_same_whole_second(self):
        data = snapshot()
        data['comments'][0]['created_at'] = '2026-01-03T00:00:00.500Z'
        events, _, _ = history.build_events(data)
        reference = next(i for i, event in enumerate(events) if 'referenced this report' in event['title'])
        comment = next(i for i, event in enumerate(events) if event['title'].startswith('Comment by'))
        self.assertLess(reference, comment)

    def test_closure_metadata_does_not_duplicate_a_slightly_later_event(self):
        data = snapshot()
        data['issue'].update(state='closed', closed_at='2026-01-03T01:59:59Z')
        events, _, _ = history.build_events(data)
        self.assertFalse(any('from current issue metadata' in event['title'] for event in events))
        data['events'] = [event for event in data['events'] if event.get('event') != 'closed']
        events, _, _ = history.build_events(data)
        self.assertTrue(any('from current issue metadata' in event['title'] for event in events))

    def test_report_limits_untrusted_text_and_unsupported_links(self):
        data = snapshot()
        data['comments'][0]['body'] = '<script>alert(1)</script> ![image](https://example.com)\x1b'
        data['comments'][0]['html_url'] = 'javascript:alert(1)'
        data['coverage'].update(comments_truncated=True, links_not_expanded=2)
        report = history.render_timeline(data)
        self.assertIn('more pages available: True', report)
        self.assertIn('not expanded: 2', report)
        self.assertNotIn('<script>', report)
        self.assertNotIn('javascript:', report)
        self.assertNotIn('\x1b', report)
        self.assertIn('not a complete history', report)
        self.assertIn('does not prove', report)

    def test_links_only_from_explicit_valid_cross_references(self):
        self.assertEqual(history.linked_target(cross_reference(repo='Other/Repo')), ('other/repo', 'pulls', 2))
        self.assertIsNone(history.linked_target({'body': 'fixes #2'}))
        data = cross_reference()
        data['source']['issue']['html_url'] = 'https://evil.example/demo/demo/pull/2'
        self.assertIsNone(history.linked_target(data))

    @patch('github.request_json')
    def test_outgoing_pr_mention_adds_merge_and_preserves_source_within_limit(self, fetch):
        comment = {'body': 'See PR #2 and https://github.com/demo/demo/pull/2.\n'
                           '[ok]: regression in PR #5\nhttps://github.com/other/repo/pull/9',
                   'html_url': 'https://github.com/demo/demo/issues/1#issuecomment-4'}
        pr = {**record(2), 'html_url': 'https://github.com/demo/demo/pull/2',
              'merged_at': '2026-01-02T00:00:00Z'}
        fetch.side_effect = [(record(1), False), ([comment], False), ([], False), (pr, False)]
        data = history.collect_history('demo/demo', 1)
        self.assertEqual([link['number'] for link in data['linked']], [2])
        self.assertEqual(data['linked'][0]['mention_url'], comment['html_url'])
        self.assertEqual(data['coverage']['discovered_links'], 1)
        self.assertIn('fix effectiveness unverified', history.render_timeline(data))

    @patch('github.request_json')
    def test_pagination_caps_link_expansion_and_deduplicates_targets(self, fetch):
        fetch.side_effect = [(record(1), False), ([], True),
                             ([cross_reference(), cross_reference(event_id=101),
                               cross_reference(3, kind='issues', event_id=102)], True),
                             (record(2), False)]
        data = history.collect_history('demo/demo', 1, max_pages=1, max_links=1)
        self.assertEqual(fetch.call_count, 4)
        self.assertEqual(data['coverage']['discovered_links'], 2)
        self.assertEqual(data['coverage']['links_not_expanded'], 1)
        self.assertTrue(data['coverage']['comments_truncated'])
        self.assertTrue(data['coverage']['timeline_truncated'])
        self.assertEqual(fetch.call_args.args[0], '/repos/demo/demo/pulls/2')

    @patch('github.request_json')
    def test_link_budget_prefers_pull_requests(self, fetch):
        fetch.side_effect = [(record(1), False), ([], False),
                             ([cross_reference(3, kind='issues', event_id=102), cross_reference()], False),
                             (record(2), False)]
        data = history.collect_history('demo/demo', 1, max_links=1)
        self.assertEqual(fetch.call_args.args[0], '/repos/demo/demo/pulls/2')
        self.assertEqual(data['coverage']['links_not_expanded'], 1)

    def test_event_links_open_the_report_page_not_the_api(self):
        data = snapshot()
        data['events'][2]['url'] = 'https://api.github.com/repos/demo/demo/issues/events/11'
        data['events'][2]['commit_url'] = 'https://api.github.com/repos/demo/demo/commits/' + 'a' * 40
        data['events'].append({'id': 14, 'event': 'connected', 'created_at': '2026-01-03T03:00:00Z'})
        events, _, _ = history.build_events(data)
        closed = next(event for event in events if 'closed by' in event['title'])
        self.assertEqual(closed['url'], 'https://github.com/demo/demo/issues/1#event-11')
        commit = next(event for event in events if event['title'].startswith('Commit attached'))
        self.assertEqual(commit['url'], 'https://github.com/demo/demo/commit/' + 'a' * 40)
        self.assertTrue(any('Development panel' in event['title'] for event in events))
        self.assertNotIn('api.github.com', history.render_timeline(data))

    @patch('github.request_json')
    def test_fetch_pages_continues_and_stops_at_last_page(self, fetch):
        fetch.side_effect = [([{'id': 1}], True), ([{'id': 2}], False)]
        records, truncated = github.fetch_pages('/repos/demo/demo/issues/1/comments', 5, None)
        self.assertEqual([item['id'] for item in records], [1, 2])
        self.assertFalse(truncated)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args.args[2]['page'], 2)

    @patch('github.request_json')
    def test_unavailable_link_is_reported_and_does_not_invent_data(self, fetch):
        fetch.side_effect = [(record(1), False), ([], False), ([cross_reference()], False),
                             RuntimeError('GitHub returned HTTP 404.')]
        data = history.collect_history('demo/demo', 1)
        self.assertEqual(data['linked'], [])
        self.assertEqual(data['coverage']['links_not_expanded'], 1)
        self.assertIn('404', data['warnings'][0])
        self.assertIn('Missing evidence', history.render_timeline(data))

    def test_storage_refresh_and_stale_snapshot_protection(self):
        connection = storage.connect_database(':memory:')
        self.addCleanup(connection.close)
        original = snapshot()
        history.save_history(connection, original)
        newer = copy.deepcopy(original)
        newer.update(collected_at='2026-03-01T00:00:00Z', comments=[])
        history.save_history(connection, newer)
        history.save_history(connection, original)
        self.assertEqual(history.load_history(connection, 'demo/demo', 1)['comments'], [])
        self.assertEqual(connection.execute('SELECT COUNT(*) FROM history_snapshots').fetchone()[0], 1)
        with self.assertRaisesRegex(ValueError, 'investigate first'):
            history.load_history(connection, 'other/repo', 1)

    @patch('github.urlopen')
    def test_http_network_errors_and_safe_endpoints(self, fetch):
        for error in (HTTPError('url', 429, 'rate limit', {}, None), URLError('offline')):
            fetch.side_effect = error
            with self.assertRaises(RuntimeError):
                github.request_json('/repos/demo/demo/issues/1')
        with self.assertRaises(ValueError):
            github.request_json('https://evil.example/steal', token='test-token')

    @patch('github.request_json')
    def test_invalid_seed_or_response_is_rejected(self, fetch):
        fetch.return_value = ({**record(1), 'pull_request': {}}, False)
        with self.assertRaisesRegex(ValueError, 'not a pull request'):
            history.collect_history('demo/demo', 1)
        fetch.return_value = ({'unexpected': True}, False)
        with self.assertRaises(ValueError):
            github.fetch_pages('/repos/demo/demo/issues/1/comments', 1, None)

    @patch('infrascope.collect_history')
    def test_cli_preserves_previous_history_on_failure_and_exports(self, fetch):
        with tempfile.TemporaryDirectory() as directory:
            db, output = Path(directory) / 'test.db', Path(directory) / 'report.md'
            fetch.return_value = snapshot()
            common = ['--repo', 'demo/demo', '--issue', '1', '--db', str(db)]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(infrascope.main(['investigate', *common]), 0)
                fetch.side_effect = RuntimeError('Network failed')
                self.assertEqual(infrascope.main(['investigate', *common]), 1)
                self.assertEqual(infrascope.main(['timeline', *common, '--output', str(output)]), 0)
                before = output.read_text()
                self.assertEqual(infrascope.main(['timeline', *common, '--output', str(output)]), 1)
                self.assertEqual(output.read_text(), before)
            self.assertIn('Investigation: demo/demo #1', before)
            connection = storage.connect_database(db)
            self.addCleanup(connection.close)
            self.assertEqual(storage.find_issues(connection, 'demo/demo')[0]['number'], 1)
            self.assertIn('Report opened', before)


if __name__ == '__main__':
    unittest.main()
