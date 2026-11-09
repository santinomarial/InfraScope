import contextlib
import copy
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import infrascope
import storage
from evaluation import evaluate_dataset, measure_results, prepare_dataset, validate_dataset, write_dataset
from retrieval import ensure_index, search_issues


def issue(number, title, body='', updated='2026-01-01T00:00:00Z'):
    return {'number': number, 'title': title, 'body': body, 'state': 'open',
            'created_at': '2026-01-01T00:00:00Z', 'updated_at': updated,
            'html_url': f'https://example.com/synthetic/issues/{number}'}


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.connection = storage.connect_database(':memory:')
        self.addCleanup(self.connection.close)
        self.records = [issue(1, 'Timeout during client reconnect'),
                        issue(2, 'Memory allocation failure'),
                        issue(3, 'Connection settings', 'Increase the timeout setting.'),
                        issue(4, 'Documentation typo')]
        storage.save_issues(self.connection, 'demo/demo', self.records)

    def evaluate(self, dataset, k=2):
        return evaluate_dataset(dataset, k)

    def test_multiword_search_ranks_and_matches_without_exact_phrase(self):
        rows = search_issues(self.connection, 'demo/demo', 'reconnect timeout')
        self.assertEqual([row['number'] for row in rows], [1, 3])
        self.assertIn('[', rows[0]['excerpt'])
        self.assertEqual([row['number'] for row in storage.find_issues(
            self.connection, 'demo/demo', 'reconnect timeout')], [1])

    def test_existing_database_index_is_reused(self):
        ensure_index(self.connection)
        ensure_index(self.connection)
        self.assertEqual(len(search_issues(self.connection, 'demo/demo', 'timeout')), 2)

    def test_index_tracks_insert_update_delete_and_rejects_stale_update(self):
        ensure_index(self.connection)
        storage.save_issues(self.connection, 'demo/demo', [issue(5, 'Unique restart')])
        self.assertEqual(search_issues(self.connection, 'demo/demo', 'unique')[0]['number'], 5)
        storage.save_issues(self.connection, 'demo/demo',
                              [issue(5, 'Changed title', updated='2026-02-01T00:00:00Z')])
        storage.save_issues(self.connection, 'demo/demo', [issue(5, 'Unique restart')])
        self.assertEqual(search_issues(self.connection, 'demo/demo', 'unique'), [])
        self.assertEqual(search_issues(self.connection, 'demo/demo', 'changed')[0]['number'], 5)
        with self.connection:
            self.connection.execute('DELETE FROM issues WHERE number = 5')
        self.assertEqual(search_issues(self.connection, 'demo/demo', 'changed'), [])

    def test_search_matches_word_variants(self):
        storage.save_issues(self.connection, 'demo/demo', [issue(5, 'Replicas disconnected while shrinking')])
        rows = search_issues(self.connection, 'demo/demo', 'replica disconnect shrink')
        self.assertEqual(rows[0]['number'], 5)

    def test_index_without_stemming_is_rebuilt(self):
        self.connection.execute("""
            CREATE VIRTUAL TABLE issues_fts USING fts5(
                title, body, content='issues', content_rowid='rowid', tokenize='unicode61')
        """)
        self.connection.execute("""
            CREATE TRIGGER issues_search_insert AFTER INSERT ON issues BEGIN
                INSERT INTO issues_fts(rowid, title, body) VALUES (new.rowid, new.title, new.body);
            END
        """)
        self.assertEqual([row['number'] for row in search_issues(self.connection, 'demo/demo', 'timeouts')], [1, 3])
        storage.save_issues(self.connection, 'demo/demo', [issue(5, 'Another timeout')])
        self.assertEqual(len(search_issues(self.connection, 'demo/demo', 'timeout')), 3)

    def test_index_initialization_rolls_back_on_failure(self):
        self.connection.execute('CREATE TRIGGER issues_search_insert AFTER INSERT ON issues BEGIN SELECT 1; END')
        with self.assertRaises(sqlite3.OperationalError):
            ensure_index(self.connection)
        self.assertIsNone(self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'issues_fts'"
        ).fetchone())

    def test_repository_isolation_and_literal_operators(self):
        storage.save_issues(self.connection, 'another/repo', [issue(1, 'Only elsewhere')])
        self.assertEqual(search_issues(self.connection, 'demo/demo', 'elsewhere'), [])
        rows = search_issues(self.connection, 'demo/demo', 'timeout NOT reconnect')
        self.assertIn(1, [row['number'] for row in rows])
        self.assertEqual(search_issues(self.connection, 'demo/demo', '"; DROP TABLE issues; --'), [])
        self.assertEqual(self.connection.execute('SELECT COUNT(*) FROM issues').fetchone()[0], 5)

    def test_blank_query_and_limit(self):
        for query in ('', ' ', '***'):
            with self.subTest(query=query), self.assertRaises(ValueError):
                search_issues(self.connection, 'demo/demo', query)
        self.assertEqual(len(search_issues(self.connection, 'demo/demo', 'timeout', 1)), 1)

    def test_snapshot_requires_review_and_does_not_overwrite(self):
        dataset = prepare_dataset(self.connection, 'demo/demo', ['timeout', 'timeout'])
        self.assertEqual(len(dataset['cases']), 1)
        validate_dataset(dataset)
        report = self.evaluate(dataset)
        case = report['cases'][0]
        self.assertEqual(case['labels']['unreviewed'], 4)
        self.assertIsNone(case['ranked_keywords']['precision_at_k'])
        self.assertIsNone(case['ranked_keywords']['recall_of_labeled_relevant_at_k'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'labels.json'
            write_dataset(path, dataset)
            with self.assertRaises(FileExistsError):
                write_dataset(path, {'replacement': True})
            self.assertEqual(json.loads(path.read_text()), dataset)

    def test_metrics_on_known_synthetic_labels_and_frozen_data(self):
        dataset = prepare_dataset(self.connection, 'demo/demo', ['reconnect timeout'])
        case = dataset['cases'][0]
        case['reviewer'] = 'Synthetic test author'
        for judgment in case['judgments']:
            judgment.update(label='relevant' if judgment['number'] == 1 else 'irrelevant',
                            reason='Synthetic relevance is specified by the test.')
        # Later changes to the live database cannot change the frozen evaluation.
        storage.save_issues(self.connection, 'demo/demo', [issue(6, 'Reconnect timeout')])
        result = self.evaluate(dataset)['cases'][0]
        self.assertEqual(result['status'], 'fully_reviewed')
        self.assertEqual(result['ranked_keywords']['precision_at_k'], 0.5)
        self.assertEqual(result['ranked_keywords']['recall_of_labeled_relevant_at_k'], 1)
        self.assertEqual(result['all_words_baseline']['precision_at_k'], 0.5)
        self.assertEqual(result['all_words_baseline']['recall_of_labeled_relevant_at_k'], 1)

    def test_uncertain_results_do_not_become_false_negatives(self):
        judgments = [{'number': 1, 'label': 'relevant'}, {'number': 2, 'label': 'uncertain'}]
        result = measure_results([1, 2], judgments, 5)
        self.assertIsNone(result['precision_at_k'])
        self.assertEqual(result['recall_of_labeled_relevant_at_k'], 1)
        self.assertEqual(result['unresolved_results'], 1)

    def test_invalid_labels_missing_reasons_and_unknown_references(self):
        original = prepare_dataset(self.connection, 'demo/demo', ['timeout'])
        for change in ({'label': 'yes'}, {'number': 999}, {'label': 'relevant', 'reason': ''}):
            dataset = copy.deepcopy(original)
            dataset['cases'][0]['judgments'][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_dataset(dataset)
        dataset = copy.deepcopy(original)
        dataset['cases'][0]['judgments'].pop()
        with self.assertRaises(ValueError):
            validate_dataset(dataset)

    def test_reviewed_labels_require_reviewer(self):
        dataset = prepare_dataset(self.connection, 'demo/demo', ['timeout'])
        dataset['cases'][0]['judgments'][0].update(label='relevant', reason='Title contains timeout.')
        with self.assertRaisesRegex(ValueError, 'reviewer'):
            validate_dataset(dataset)

    def test_cli_prepares_searches_and_evaluates(self):
        with tempfile.TemporaryDirectory() as directory:
            db, dataset = Path(directory) / 'test.db', Path(directory) / 'evaluation.json'
            connection = storage.connect_database(db)
            try:
                storage.save_issues(connection, 'demo/demo', self.records)
            finally:
                connection.close()
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(infrascope.main(['search', '--repo', 'demo/demo', '--db', str(db),
                                                 '--query', 'reconnect timeout']), 0)
                self.assertEqual(infrascope.main(['prepare-eval', '--repo', 'demo/demo', '--db', str(db),
                                                 '--query', 'timeout', '--output', str(dataset)]), 0)
                self.assertEqual(infrascope.main(['evaluate', '--dataset', str(dataset)]), 0)
            self.assertIn('leads, not confirmed relationships', output.getvalue())
            self.assertIn('"precision_at_k": null', output.getvalue())
            self.assertEqual(len(json.loads(dataset.read_text())['records']), 4)


if __name__ == '__main__':
    unittest.main()
