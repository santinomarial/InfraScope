"""Two sessions reviewing the same saved investigation use independent SQLite connections."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from history import save_history
from investigation import (ReviewConflict, load_investigation, render_investigation, review_saved,
                           review_scope, trace_report)
from judge import validate_judgment
from storage import connect_database, save_issues
from test_feedback import history, issue
from test_judge import raw


class ReviewSessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'case.sqlite3'
        self.repo = 'demo/demo'
        self.a, self.b = connect_database(path), connect_database(path)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        records = [issue(n, 'Socket reset', 2010 + n, f'Connection aborted on socket {n}.') for n in (1, 2, 3)]
        save_issues(self.a, self.repo, records)
        for record in records:
            save_history(self.a, history(record))
        self.initial = trace_report(self.a, self.repo, 3, limit=2, offline=True)
        self.scope = review_scope(self.initial, 'mock')

    def review(self, db):
        return review_saved(db, self.repo, 3, 'mock', 'fake', expected_scope=self.scope)

    @patch('judge.call_openai')
    def test_replaced_shortlist_requires_fresh_consent(self, provider):
        trace_report(self.b, self.repo, 3, limit=1, offline=True)
        with self.assertRaises(ReviewConflict):
            self.review(self.a)
        provider.assert_not_called()

    def test_old_review_cannot_overwrite_new_trace_or_send_second_request(self):
        def replace_while_waiting(packet, model, key):
            trace_report(self.b, self.repo, 3, limit=1, offline=True)
            return validate_judgment(raw(packet, 'unrelated'), packet)
        with patch('judge.call_openai', side_effect=replace_while_waiting) as calls, self.assertRaises(ReviewConflict):
            self.review(self.a)
        self.assertEqual(calls.call_count, 1)
        current = load_investigation(self.b, self.repo, 3)
        self.assertEqual(current['candidate_limit'], 1)
        self.assertNotIn('judge', current['comparisons'][0])

    def test_overlapping_click_and_partial_retry_preserve_completed_work(self):
        first, second = self.scope[-1]
        def interrupted(packet, model, key):
            if packet['candidate'] == first:
                with self.assertRaises(ReviewConflict):
                    self.review(self.b)
                return validate_judgment(raw(packet, 'unrelated'), packet)
            raise RuntimeError('Temporary provider failure.')
        with patch('judge.call_openai', side_effect=interrupted) as initial:
            partial = self.review(self.a)
        self.assertEqual(initial.call_count, 2)
        self.assertEqual(review_scope(partial, 'mock')[-1], (second,))
        self.assertIn('1 of 2', render_investigation(partial))
        with patch('judge.call_openai', side_effect=lambda p, m, k: validate_judgment(raw(p, 'same_cause'), p)) as retry:
            completed = review_saved(self.b, self.repo, 3, 'mock', 'fake', expected_scope=review_scope(partial, 'mock'))
        self.assertEqual([args.args[0]['candidate'] for args in retry.call_args_list], [second])
        self.assertEqual([c['number'] for c in completed['comparisons']], [second, first])
        reopened = load_investigation(self.a, self.repo, 3)
        self.assertEqual(completed['conclusion'], reopened['conclusion'])
        self.assertIn(f'Possible shared cause in #{second}', render_investigation(reopened))
