import sqlite3
import unittest
from unittest.mock import patch

from commit_review import findings, review, summarize


class CommitReviewTests(unittest.TestCase):
    def test_counts_commits_once_and_ignores_context(self):
        files = [{'filename': 'one', 'additions': 2, 'deletions': 1,
                  'patch': '@@ surrounding deadline\n-old_timeout();\n+sleep_for(2);\n+sleep_for(3);'},
                 {'filename': 'two', 'additions': 1, 'deletions': 0, 'patch': '+deadline();'}]
        sample = summarize({'sha':'a', 'files':files}, 'a', False)
        context = summarize({'sha':'b', 'files':[dict(files[0], patch=' deadline();\n+return;')]}, 'b', False)
        paths, signals = findings([sample, context])
        self.assertEqual(paths[0][0], 'one')
        self.assertEqual(signals, [('Timing and waits', [sample])])
        self.assertEqual(sample['files']['one']['signals']['Timing and waits'],
                         {'+':['sleep_for'], '-':['old_timeout']})

    def test_retry_reuses_evidence_after_partial_failure(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        with patch('github.recent_commits', return_value=[('a'*40,'one'),('b'*40,'two')]), patch('github.request_json') as get:
            get.side_effect = [({'sha':'a'*40,'files':[]}, False), RuntimeError('rate limit'),
                               ({'sha':'b'*40,'files':[]}, False)]
            self.assertEqual(review(db, 'x/y')['error'], 'rate limit')
            self.assertEqual(len(review(db, 'x/y')['commits']), 2)
            self.assertEqual(get.call_count, 3)
