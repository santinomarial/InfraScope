import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import corpus
import github
import infrascope
from history import save_history
from investigation import case_conclusion, trace_report, render_investigation, load_investigation
from relationships import (prepare_pairs, evaluate_pairs, rank_reports, report_query,
                           reference_evidence, snapshot_records)
from storage import connect_database, save_issues


def issue(number, title, year, body=''):
    return {'number': number, 'title': title, 'body': body, 'state': 'open',
            'created_at': f'{year}-01-01T00:00:00Z', 'updated_at': f'{year}-02-01T00:00:00Z',
            'html_url': f'https://github.com/demo/demo/issues/{number}'}


def history(record, linked=None):
    return {'repository': 'demo/demo', 'number': record['number'], 'collected_at': '2026-01-01T00:00:00Z',
            'issue': record, 'comments': [], 'events': [], 'linked': linked or [], 'warnings': [],
            'coverage': {'max_pages_per_endpoint': 1, 'max_linked_records': 3,
                         'comments_truncated': False, 'timeline_truncated': False,
                         'discovered_links': len(linked or []), 'links_not_expanded': 0}}


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.connection = connect_database(':memory:')
        self.addCleanup(self.connection.close)
        self.records = [issue(1, 'Client timeout during reconnect', 2018),
                        issue(2, 'Memory allocation failure', 2019),
                        issue(3, 'Client timeout during reconnect', 2020, 'Similar to #1.'),
                        issue(4, 'Client timeout during reconnect', 2021)]
        save_issues(self.connection, 'demo/demo', self.records)

    @patch('github.request_json')
    def test_year_query_and_cap_metadata(self, request):
        request.return_value = ({'items': [self.records[0]], 'total_count': 40, 'incomplete_results': True}, True)
        records, coverage = github.fetch_issue_year('demo/demo', 2018, 1)
        self.assertEqual(len(records), 1)
        self.assertIn('created:2018-01-01..2018-12-31', request.call_args.args[2]['q'])
        self.assertIn('is:issue', request.call_args.args[2]['q'])
        self.assertTrue(coverage['capped'])
        self.assertTrue(coverage['incomplete_results'])

    @patch('github.request_json')
    def test_bug_title_sampling_is_explicit_in_the_manifest_query(self, request):
        request.return_value = ({'items': [self.records[0]], 'total_count': 1, 'incomplete_results': False}, False)
        _, coverage = github.fetch_issue_year('demo/demo', 2018, bug_title=True)
        self.assertIn('bug in:title', coverage['query'])
        self.assertNotIn('label:', coverage['query'])

    @patch('github.request_json')
    def test_year_search_rejects_prs_wrong_year_and_repository(self, request):
        for record in ({**self.records[0], 'pull_request': {}}, self.records[1],
                       {**self.records[0], 'html_url': 'https://github.com/other/repo/issues/1'}):
            request.return_value = ({'items': [record], 'total_count': 1, 'incomplete_results': False}, False)
            with self.subTest(record=record), self.assertRaises(ValueError):
                github.fetch_issue_year('demo/demo', 2018)

    @patch('corpus.time.sleep')
    @patch('corpus.fetch_issue_year')
    def test_collection_checkpoints_successful_year_on_later_failure(self, fetch, sleep):
        fetch.side_effect = [([self.records[0]], {'year': 2018, 'total_matches': 1, 'capped': False,
                                                 'incomplete_results': False}), RuntimeError('rate limited')]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'sample.json'
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
                corpus.collect_years(self.connection, 'demo/demo', 2018, 2019, 10, 'class:bug', output)
            saved = json.loads(output.read_text())
            self.assertEqual(saved['status'], 'interrupted')
            self.assertEqual(len(saved['records']), 1)
            before = output.read_text()
            with self.assertRaises(FileExistsError):
                corpus.collect_years(self.connection, 'demo/demo', 2018, 2019, 10, 'class:bug', output)
            self.assertEqual(output.read_text(), before)

    def test_report_query_masks_explicit_links_and_numbers(self):
        record = issue(9, 'Reconnect failure #123', 2022,
                       'See https://github.com/demo/demo/issues/456 and other/repo#789')
        query = report_query(record)
        self.assertNotIn('123', query)
        self.assertNotIn('456', query)
        self.assertNotIn('789', query)
        self.assertNotIn('github', query)

    def test_both_rankers_exclude_seed_and_future_reports(self):
        for weight in (1.0, 2.0):
            query, ranked, count = rank_reports(self.records, 'demo/demo', self.records[2], 5, weight)
            self.assertEqual(count, 2)
            self.assertEqual([record['number'] for record in ranked], [1])
            self.assertIn('timeout', query)

    def test_reference_provenance_and_foreign_short_numbers(self):
        record = issue(8, 'Bug', 2022, 'See #1 and https://github.com/demo/demo/issues/2. Other/repo#4 demo/demo#3')
        references = reference_evidence(record, 'demo/demo')
        self.assertEqual({e['to'] for e in references}, {1, 2, 3})
        self.assertTrue(all(e['source_url'] == record['html_url'] for e in references))

    def test_pair_dataset_keeps_explicit_links_unreviewed(self):
        dataset = prepare_pairs(self.connection, 'demo/demo')
        self.assertEqual([case['seed'] for case in dataset['cases']], [3])
        pair = next(pair for pair in dataset['cases'][0]['pairs'] if pair['candidate'] == 1)
        self.assertTrue(pair['evidence'])
        self.assertEqual(pair['relationship'], 'unreviewed')
        result = evaluate_pairs(dataset, 1)['cases'][0]
        for method in result['methods'].values():
            self.assertEqual(method['known_link_recall_at_k'], 1)
            self.assertIsNone(method['reviewed_causal_precision_at_k'])

    def test_pair_causal_scores_require_reason_reviewer_and_older_candidates(self):
        dataset = prepare_pairs(self.connection, 'demo/demo', [3])
        case = dataset['cases'][0]
        pair = next(pair for pair in case['pairs'] if pair['candidate'] == 1)
        pair.update(relationship='same_cause', reason='Synthetic test explicitly defines a common cause.')
        with self.assertRaises(ValueError):
            evaluate_pairs(dataset)
        case['reviewer'] = 'Synthetic test author'
        result = evaluate_pairs(dataset, 1)
        self.assertEqual(result['cases'][0]['methods']['bm25_baseline']['reviewed_causal_precision_at_k'], 1)
        pair['candidate'] = 4
        with self.assertRaises(ValueError):
            evaluate_pairs(dataset)

    def test_pair_evaluation_uses_frozen_records(self):
        dataset = prepare_pairs(self.connection, 'demo/demo', [3])
        first = evaluate_pairs(dataset)
        save_issues(self.connection, 'demo/demo', [issue(5, 'timeout reconnect', 2017)])
        self.assertEqual(evaluate_pairs(dataset), first)

    def test_shared_symptoms_do_not_become_causal_negatives(self):
        dataset = prepare_pairs(self.connection, 'demo/demo', [3])
        case = dataset['cases'][0]
        case['reviewer'] = 'Synthetic test author'
        for pair in case['pairs']:
            pair.update(relationship='shared_symptoms', reason='Matching symptom; cause not established.')
        result = evaluate_pairs(dataset, 1)
        for scores in result['cases'][0]['methods'].values():
            self.assertEqual(scores['unresolved_results'], 1)
            self.assertIsNone(scores['reviewed_causal_precision_at_k'])
        for summary in result['summary'].values():
            self.assertEqual(summary['cases_with_resolved_causal_precision'], 0)
            self.assertIsNone(summary['mean_reviewed_causal_precision_at_k'])

    def test_same_cause_does_not_count_as_recurrence(self):
        dataset = prepare_pairs(self.connection, 'demo/demo', [3])
        dataset['review'] = {'method': 'Synthetic labels', 'independent_human_review': False}
        case = dataset['cases'][0]
        case['reviewer'] = 'Synthetic test author'
        for pair in case['pairs']:
            pair.update(relationship='same_cause', reason='Synthetic shared mechanism, without an intervening fix.')
        result = evaluate_pairs(dataset, 1)
        self.assertEqual(result['review'], dataset['review'])
        self.assertGreater(result['relationship_counts']['same_cause'], 0)
        self.assertEqual(result['relationship_counts']['recurrence'], 0)
        for summary in result['summary'].values():
            self.assertEqual(summary['mean_reviewed_causal_recall_at_k'], 1)
            self.assertEqual(summary['cases_with_reviewed_recurrence_positives'], 0)
            self.assertIsNone(summary['mean_reviewed_recurrence_recall_at_k'])
        case['pairs'][0]['relationship'] = 'recurrence'
        result = evaluate_pairs(dataset, 1)
        for summary in result['summary'].values():
            self.assertEqual(summary['cases_with_reviewed_recurrence_positives'], 1)
            self.assertEqual(summary['mean_reviewed_recurrence_recall_at_k'], 1)

    @patch('investigation.collect_history')
    def test_trace_connects_search_evidence_and_prior_merge(self, fetch):
        pr = {**issue(10, 'Fix connection timeout', 2019), 'merged_at': '2019-06-01T00:00:00Z',
              'html_url': 'https://github.com/demo/demo/pull/10'}
        old = history(self.records[0], [{'repository': 'demo/demo', 'kind': 'pulls', 'number': 10, 'record': pr}])
        fetch.side_effect = [history(self.records[2]), old]
        result = trace_report(self.connection, 'demo/demo', 3, limit=1)
        self.assertEqual(fetch.call_count, 2)
        comparison = result['comparisons'][0]
        self.assertEqual(comparison['number'], 1)
        self.assertEqual(len(comparison['explicit_references']), 1)
        self.assertEqual(comparison['referenced_prs_merged_before_seed'][0]['number'], 10)
        report = render_investigation(result)
        self.assertIn('Recurrence is unconfirmed', report)
        self.assertIn('2019-06-01T00:00:00Z', report)
        self.assertEqual(load_investigation(self.connection, 'demo/demo', 3)['seed'], 3)

    @patch('github.request_json')
    def test_search_older_issues_splits_operator_groups_and_filters_dates(self, request):
        old = issue(1, 'Client timeout during reconnect', 2018)
        newer = issue(9, 'Client timeout during reconnect', 2021)
        request.side_effect = [({'items': [old, newer], 'total_count': 2, 'incomplete_results': False}, False),
                               ({'items': [old], 'total_count': 1, 'incomplete_results': True}, False)]
        terms = ['client', 'timeout', 'reconnect', 'socket', 'retry', 'latency', 'cluster', 'failover', 'x', 'bad term']
        records, summary = github.search_older_issues('Demo/Demo', '2020-01-01T00:00:00Z', terms)
        self.assertEqual([r['number'] for r in records], [1])
        self.assertEqual(summary['total_matches'], 3)
        self.assertTrue(summary['incomplete_results'])
        queries = [call.args[2]['q'] for call in request.call_args_list]
        self.assertEqual(len(queries), 2)
        for query in queries:
            self.assertTrue(query.startswith('repo:demo/demo is:issue created:<2020-01-01T00:00:00Z '))
            self.assertLessEqual(query.count(' OR '), 5)
        self.assertNotIn('bad term', ' '.join(queries))
        self.assertNotIn(' x', queries[1])

    @patch('github.request_json')
    def test_search_older_issues_rejects_other_repositories_and_prs(self, request):
        foreign = {**issue(1, 'Timeout', 2018), 'html_url': 'https://github.com/other/repo/issues/1'}
        for item in (foreign, {**issue(1, 'Timeout', 2018), 'pull_request': {}}):
            request.return_value = ({'items': [item], 'total_count': 1, 'incomplete_results': False}, False)
            with self.assertRaises(ValueError):
                github.search_older_issues('demo/demo', '2020-01-01T00:00:00Z', ['timeout'])

    @patch('investigation.collect_history')
    def test_trace_discovers_older_reports_beyond_the_local_sample(self, fetch):
        self.connection.execute("DELETE FROM issues WHERE number != 3")
        found = issue(7, 'Client timeout during reconnect storm', 2017)
        fetch.side_effect = [history({**self.records[2], 'body': 'Client connection stalled.'}), history(found)]
        summary = {'queries': ['q'], 'returned': 1, 'total_matches': 40, 'incomplete_results': False}
        with patch('github.search_older_issues', return_value=([found], summary)) as search:
            result = trace_report(self.connection, 'demo/demo', 3, limit=1, discover=True)
        self.assertIn('client', search.call_args.args[2])
        self.assertEqual([c['number'] for c in result['comparisons']], [7])
        self.assertEqual(result['discovery']['new_reports'], 1)
        self.assertIn('1 older reports returned from 40 matches', render_investigation(result))

    def test_direct_mentions_can_supply_the_only_candidate_without_keywords(self):
        seed = issue(12, 'Bug', 2025, '#7 #8 #9 #10 other/repo#11')
        earlier = issue(7, 'Unexpected shutdown', 2017)
        save_history(self.connection, history(seed))
        save_history(self.connection, history(earlier))
        pr = {**issue(8, 'Patch', 2018), 'pull_request': {}}
        future = issue(9, 'Later thread', 2026)
        with patch('github.request_json', side_effect=[(earlier, False), (pr, False), (future, False)]) as api, \
                patch('fixcheck.check_fix', return_value={'verdict': 'no_fix_found', 'message': '', 'evidence': []}):
            case = trace_report(self.connection, 'demo/demo', 12, discover=True)
        self.assertEqual([call.args[0] for call in api.call_args_list],
                         [f'/repos/demo/demo/issues/{n}' for n in (7, 8, 9)])
        self.assertEqual([c['number'] for c in case['comparisons']], [7])
        self.assertEqual(case['comparisons'][0]['selected_by'], 'GitHub reference')
        self.assertTrue(case['reference_lookup_warnings'])
        with patch('github.request_json', side_effect=AssertionError('Offline network request')):
            offline = trace_report(self.connection, 'demo/demo', 12, offline=True)
        # Offline replay reproduces the shortlist; the fix check needs GitHub and is skipped offline.
        self.assertEqual(offline['comparisons'], [{k: v for k, v in c.items() if k != 'fix_check'}
                                                  for c in case['comparisons']])
        self.assertIn('Selected by: GitHub reference', render_investigation(offline))

    def test_summary_uses_accepted_evidence_and_scopes_partial_reviews(self):
        result = {'comparisons': [], 'eligible_older_reports': 0}
        self.assertIn('No older reports', case_conclusion(result))
        result['eligible_older_reports'] = 10
        self.assertIn('No matching report', case_conclusion(result))
        result['comparisons'] = [{'number': 7}, {'number': 9}]
        self.assertIn('unconfirmed', case_conclusion(result))
        result['comparisons'][1]['judge_error'] = 'interrupted'
        self.assertIn('review stopped', case_conclusion(result))
        for label, phrase in [('unrelated', 'no supported relationship'), ('uncertain', 'uncertain'),
                              ('shared_symptoms', 'Similar symptoms'), ('same_cause', 'Possible shared cause'),
                              ('recurrence', 'Possible recurrence')]:
            with self.subTest(label=label):
                result['comparisons'][0]['judge'] = {'relationship': label, 'proposed_relationship': 'recurrence'}
                summary = case_conclusion(result)
                self.assertIn(phrase, summary)
                self.assertIn('1 of 2', summary)
                self.assertEqual('Possible recurrence' in summary, label == 'recurrence')

    @patch('investigation.collect_history')
    def test_trace_continues_when_discovery_fails_and_skips_it_offline(self, fetch):
        fetch.side_effect = [history(self.records[2]), history(self.records[0])]
        with patch('github.search_older_issues', side_effect=RuntimeError('GitHub rate-limited')):
            result = trace_report(self.connection, 'demo/demo', 3, limit=1, discover=True)
        self.assertEqual(result['comparisons'][0]['number'], 1)
        self.assertIn('rate-limited', result['discovery']['error'])
        self.assertIn('Stored issues and direct references remain eligible', render_investigation(result))
        with patch('github.search_older_issues') as search:
            offline = trace_report(self.connection, 'demo/demo', 3, limit=1, offline=True, discover=True)
        search.assert_not_called()
        self.assertIsNone(offline['discovery'])

    @patch('investigation.collect_history')
    def test_trace_reuses_cache_and_reports_missing_offline_histories(self, fetch):
        save_history(self.connection, history(self.records[2]))
        result = trace_report(self.connection, 'demo/demo', 3, offline=True)
        fetch.assert_not_called()
        self.assertEqual(result['failures'][0]['number'], 1)
        self.assertFalse(result['comparisons'][0]['history_available'])

    @patch('investigation.collect_history')
    def test_trace_root_failure_preserves_previous_case(self, fetch):
        save_history(self.connection, history(self.records[2]))
        saved = trace_report(self.connection, 'demo/demo', 3, offline=True)
        fetch.side_effect = RuntimeError('offline')
        with self.assertRaises(RuntimeError):
            trace_report(self.connection, 'demo/demo', 3, refresh=True)
        self.assertEqual(load_investigation(self.connection, 'demo/demo', 3), saved)

    def test_shared_linked_events_are_deduplicated_in_combined_timeline(self):
        older = history(self.records[0])
        newer = history(self.records[2], [{'repository': 'demo/demo', 'kind': 'issues', 'number': 1,
                                         'record': self.records[0]}])
        save_history(self.connection, older)
        save_history(self.connection, newer)
        result = trace_report(self.connection, 'demo/demo', 3, limit=1, offline=True)
        report = render_investigation(result)
        self.assertEqual(report.count('### 2018-01-01T00:00:00Z'), 1)
        self.assertIn('[Source](https://github.com/demo/demo/issues/1) · collected through #3, #1',
                      report)

    def test_pair_cli_and_case_report_export(self):
        with tempfile.TemporaryDirectory() as directory:
            db, pairs, report = [Path(directory) / name for name in ('db.sqlite3', 'pairs.json', 'report.md')]
            connection = connect_database(db)
            try:
                save_issues(connection, 'demo/demo', self.records)
                save_history(connection, history(self.records[2]))
            finally:
                connection.close()
            common = ['--repo', 'demo/demo', '--db', str(db)]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(infrascope.main(['prepare-pairs', *common, '--seed', '3', '--output', str(pairs)]), 0)
                self.assertEqual(infrascope.main(['evaluate-pairs', '--dataset', str(pairs)]), 0)
                self.assertEqual(infrascope.main(['trace', *common, '--issue', '3', '--offline']), 0)
                self.assertEqual(infrascope.main(['case-report', *common, '--issue', '3', '--output', str(report)]), 0)
                self.assertEqual(infrascope.main(['case-report', *common, '--issue', '3', '--output', str(report)]), 1)
            self.assertIn('Combined investigation', report.read_text())


if __name__ == '__main__':
    unittest.main()
