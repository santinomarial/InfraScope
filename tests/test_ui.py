"""Browser workflows use temporary databases and never call live providers."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ui_data import parse_issue
from storage import connect_database
from investigation import load_investigation, save_investigation
from contextlib import closing

NO_FIX = {'verdict': 'no_fix_found', 'message': 'No fix found.', 'evidence': []}

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None


class IssueInputTests(unittest.TestCase):
    def test_issue_input_stays_within_selected_repository(self):
        for value in ('16085', '#16085', 'https://github.com/redis/redis/issues/16085#issuecomment-1'):
            self.assertEqual(parse_issue(value, 'redis/redis'), 16085)
        for value in ('0', '-1', 'https://github.com/other/repo/issues/16085',
                      'https://github.com/redis/redis/pull/16085'):
            with self.assertRaises(ValueError):
                parse_issue(value, 'redis/redis')


@unittest.skipIf(AppTest is None, 'Install requirements-ui.txt to test the browser interface')
class BrowserWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = patch.dict(os.environ, {'INFRASCOPE_DB': str(Path(self.temp.name) / 'ui.sqlite3'),
                                     'OPENAI_API_KEY': '', 'OPENAI_MODEL': ''})
        env.start()
        self.addCleanup(env.stop)
        network = patch('github.request_json', side_effect=AssertionError('Unexpected network request'))
        network.start()
        self.addCleanup(network.stop)
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'streamlit_app.py'),
                                    default_timeout=30)
        self.app.secrets['openai'] = {'api_key': ''}
        self.app.run()
        self.assertFalse(self.app.exception)

    def button(self, label):
        return next(b for b in self.app.button if b.label == label)

    def demo(self):
        self.button('Try an example').click().run()
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.error)

    def test_saved_example_timeline_and_invalid_request(self):
        self.demo()
        result = self.app.session_state['result']
        self.assertFalse(any(t.key == 'repository_entry' for t in self.app.text_input))
        self.assertFalse(self.app.metric)
        self.assertTrue(any(c.value.startswith('Top match · #16078') for c in self.app.caption))
        self.assertEqual(result['seed'], 16085)
        self.assertEqual(result['comparisons'][0]['number'], 16078)
        self.assertTrue(result['comparisons'][0]['explicit_references'])
        self.assertTrue(result['failures'])  # Missing history remains visible.
        self.app.selectbox[0].select('Discussion').run()
        self.assertFalse(self.app.exception)
        self.assertTrue(any('Comment by' in item.proto.body for item in self.app.get('html')))
        self.app.text_input(key='issue_input').set_value('https://github.com/other/repo/pull/1')
        self.button('Continue →').click().run()
        self.assertTrue(self.app.error)
        self.assertEqual(self.app.session_state['result'], result)

    def test_search_to_investigation_and_repository_isolation(self):
        self.demo()
        self.app.radio(key='workspace').set_value('Search reports').run()
        self.app.text_input(key='search_query').set_value('listpack backlen')
        self.button('Search collection').click().run()
        self.assertFalse(self.app.exception)
        rows = self.app.session_state['search_rows']
        self.assertTrue(rows)
        demo = self.app.session_state['result']
        traced = dict(demo, seed=rows[0]['number'])
        traced['histories'] = [dict(s, number=rows[0]['number']) if s['number'] == demo['seed'] else s
                               for s in demo['histories']]
        with patch('investigation.trace_report', return_value=traced) as trace:
            self.app.button(key=f'choose_{rows[0]["number"]}').click().run()
        self.assertFalse(self.app.exception)
        # Choosing a search result starts its investigation instead of only prefilling the form.
        self.assertEqual(trace.call_args.args[1:3], ('redis/redis', rows[0]['number']))
        self.assertEqual(self.app.session_state['result']['seed'], rows[0]['number'])
        self.assertEqual(self.app.radio(key='workspace').value, 'Investigate')
        self.assertEqual(self.app.text_input(key='issue_input').value, str(rows[0]['number']))
        self.app.text_input(key='issue_input').set_value('other/repo')
        with patch('github.starting_issues', return_value=[]), patch('github.recent_commits', return_value=[]):
            self.button('Continue →').click().run()
        self.assertIsNone(self.app.session_state['result'])
        self.assertFalse(self.app.exception)

    def test_open_repository_link_from_saved_investigation(self):
        self.demo()
        url = 'https://github.com/santinomarial/Durable-Workflow-Engine'
        self.app.text_input(key='issue_input').set_value(url)
        with patch('github.starting_issues', return_value=[]), patch('github.recent_commits', return_value=[('a'*40,'Add scheduler')]), patch('github.request_json', return_value=({'sha':'a'*40, 'files':[{'filename':'src/task.py','additions':1,'deletions':0,'patch':'+task()'}]},False)):
            self.button('Continue →').click().run()
        self.assertTrue(any('Add scheduler' in m.value for m in self.app.markdown))
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.error)
        self.assertEqual(self.app.session_state['repo_input'], 'santinomarial/durable-workflow-engine')
        self.assertEqual(self.app.radio(key='workspace').value, 'Collection')
        self.assertIsNone(self.app.session_state['result'])
        self.assertEqual(self.app.selectbox[0].value, 'src/task.py')

    def test_new_user_opens_arbitrary_repository_and_investigates(self):
        self.assertNotIn('scope', self.app.session_state)
        self.assertEqual(self.app.text_input(key='repository_entry').value, '')
        repo = 'sample/project'
        url = f'https://github.com/{repo}/issues/3'
        issue = dict(number=3, title='Slow builds', html_url=url, state='open', body='Build takes hours',
                     created_at='2025-03-01T00:00:00Z', updated_at='2025-03-01T00:00:00Z')
        self.app.text_input(key='repository_entry').set_value(repo)
        with patch('github.starting_issues', return_value=[issue]) as collect:
            self.button('Open in InfraScope').click().run()
        self.assertEqual(collect.call_args.args[0], repo)
        # The recent sample has no older reports; GitHub search supplies one.
        older = dict(issue, number=1, title='Slow builds after cache change', body='Builds take hours',
                     html_url=f'https://github.com/{repo}/issues/1', created_at='2023-05-01T00:00:00Z',
                     updated_at='2023-05-01T00:00:00Z')
        found = ([older], {'queries': ['q'], 'returned': 1, 'total_matches': 1, 'incomplete_results': False})
        with patch('github.request_json', side_effect=[(issue,False), ([],False), ([],False),
                                                        (older,False), ([],False), ([],False)]), \
                patch('github.search_older_issues', return_value=found) as search, \
                patch('fixcheck.check_fix', return_value=NO_FIX):
            self.button('Investigate this issue').click().run()
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.error)
        self.assertEqual(search.call_args.args[:2], (repo, '2025-03-01T00:00:00Z'))
        result = self.app.session_state['result']
        self.assertEqual(result['repository'], repo)
        self.assertEqual(result['seed'], 3)
        self.assertEqual([c['number'] for c in result['comparisons']], [1])
        self.assertEqual(result['discovery']['new_reports'], 1)

    def test_host_secret_enables_review_without_visitor_credentials(self):
        self.demo()
        fake_key = 'test-server-credential'
        self.app.secrets['openai'] = {'api_key': fake_key, 'model': 'host-model'}
        self.app.run()
        self.assertFalse(any(t.label == 'OpenAI API key' for t in self.app.text_input))
        self.assertFalse(self.app.checkbox(key='enable_ai').disabled)
        self.app.checkbox(key='enable_ai').check().run()
        next(n for n in self.app.number_input if n.label == 'Candidate reports').set_value(1)
        next(w for w in self.app.checkbox if w.label == 'Search GitHub for older related reports').uncheck()
        with patch('judge.call_openai', side_effect=RuntimeError('simulated provider failure')) as judge, \
                patch('fixcheck.check_fix', return_value=NO_FIX):
            self.button('Continue →').click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(judge.call_args.args[1:], ('host-model', fake_key))
        self.assertNotIn(fake_key, str(self.app.session_state['result']))
        self.assertFalse(os.environ['OPENAI_API_KEY'])

    def test_shared_source_thread_across_sessions_and_shortlist_changes(self):
        self.demo()
        self.assertTrue(self.app.get('vega_lite_chart'))
        source = 'https://github.com/redis/redis/issues/16078'
        scope = 'notes-redis/redis-16085'
        self.app.selectbox(key=scope).set_value(source).run()
        next(w for w in self.app.text_input if w.label == 'Display name').set_value('Santino')
        next(w for w in self.app.selectbox if w.label == 'Post type').set_value('Suggested remedy')
        self.app.text_area[0].set_value('Test loading an older snapshot.')
        self.button('Post to discussion').click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.text_area[0].value, '')

        # Refresh the saved investigation with a different shortlist before a colleague joins.
        with closing(connect_database(os.environ['INFRASCOPE_DB'])) as db:
            case = load_investigation(db, 'redis/redis', 16085)
            case['comparisons'] = []
            case['histories'] = [s for s in case['histories'] if s['number'] == 16085]
            case['histories'][0]['linked'] = []
            save_investigation(db, case)
        colleague = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'streamlit_app.py'))
        colleague.secrets['openai'] = {'api_key': ''}
        colleague.query_params.update(repo='redis/redis', issue='16085', view='discussion', source=source)
        colleague.run()
        self.assertFalse(colleague.exception)
        self.assertEqual(colleague.selectbox(key=scope).value, source)
        self.assertTrue(any(t.value == 'Test loading an older snapshot.' for t in colleague.text))
        next(w for w in colleague.text_input if w.label == 'Display name').set_value('Reviewer')
        next(w for w in colleague.selectbox if w.label == 'Post type').set_value('Test result')
        colleague.text_area[0].set_value('Reproduced with the older file.')
        next(b for b in colleague.button if b.label == 'Post to discussion').click().run()
        self.app.run()
        self.assertTrue(any(t.value == 'Reproduced with the older file.' for t in self.app.text))
        self.app.selectbox(key=scope).set_value('https://github.com/redis/redis/issues/16085').run()
        self.assertFalse(any(t.value == 'Reproduced with the older file.' for t in self.app.text))

    def test_collection_chart_and_failed_collection(self):
        self.demo()
        self.app.radio(key='workspace').set_value('Collection').run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.metric[0].value, '676')
        with patch('github.fetch_issues', side_effect=RuntimeError('GitHub is unavailable')):
            self.button('Collect from GitHub').click().run()
        self.assertFalse(self.app.exception)
        self.assertIn('GitHub is unavailable', self.app.error[0].value)
        self.assertEqual(self.app.metric[0].value, '676')
        ai = next(c for c in self.app.checkbox if c.label == 'Classify and rerank with AI')
        self.assertTrue(ai.disabled)

    def test_empty_shared_thread_survives_refresh_and_unknown_links_disable_posting(self):
        self.demo()
        source = 'https://github.com/redis/redis/issues/16078'
        scope = 'notes-redis/redis-16085'
        self.app.selectbox(key=scope).set_value(source).run()
        with closing(connect_database(os.environ['INFRASCOPE_DB'])) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM investigation_notes').fetchone()[0], 0)
            case = load_investigation(db, 'redis/redis', 16085)
            case['comparisons'] = []
            case['histories'] = [s for s in case['histories'] if s['number'] == 16085]
            case['histories'][0]['linked'] = []
            save_investigation(db, case)
        colleague = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'streamlit_app.py'))
        colleague.secrets['openai'] = {'api_key': ''}
        colleague.query_params.update(repo='redis/redis', issue='16085', view='discussion', source=source)
        colleague.run()
        self.assertFalse(colleague.exception)
        self.assertEqual(colleague.selectbox(key=scope).value, source)
        self.assertTrue(any(b.label == 'Post to discussion' for b in colleague.button))
        colleague.query_params['source'] = 'https://github.com/redis/redis/issues/999999'
        colleague.run()
        self.assertFalse(colleague.exception)
        self.assertTrue(any('discussion link' in w.value for w in colleague.warning))
        self.assertFalse(any(b.label == 'Post to discussion' for b in colleague.button))


if __name__ == '__main__':
    unittest.main()
