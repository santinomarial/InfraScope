import contextlib
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import urllib.error

import infrascope
from judge import (build_packet, validate_judgment, locate_quote, recheck_saved_judgment, call_openai, judge_dataset,
                   fingerprint, INSTRUCTIONS)
from judge_evaluation import evaluate_judge
from relationships import prepare_pairs, report_query, reference_evidence
from report_text import focused_text
from review_tasks import blind_review, compare_human, reserve_holdout
from investigation import trace_report, render_investigation
from storage import connect_database, save_issues
from test_feedback import issue, history


def raw(packet, label='same_cause'):
    bodies = [s for s in packet['sources'] if s['kind'] == 'report']
    return {'relationship': label, 'rationale': 'Synthetic fixture mechanism.', 'missing_evidence': [],
            'citations': [{'source_id': s['id'], 'quote': s['text'], 'supports': 'cause'} for s in bodies]}


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.old = issue(1, 'Client timeout reconnect', 2018, 'A stale socket causes reconnect timeout.')
        self.new = issue(3, 'Client timeout reconnect', 2020, 'A stale socket causes reconnect timeout; see #1.')
        self.other = issue(2, 'Client timeout reconnect', 2019, 'Another distinct timeout mechanism.')
        self.packet = build_packet('demo/demo', self.new, self.old)
        self.connection = connect_database(':memory:')
        self.addCleanup(self.connection.close)
        save_issues(self.connection, 'demo/demo', [self.old, self.other, self.new])
        self.dataset = prepare_pairs(self.connection, 'demo/demo', [3], pool_size=2)
        case = self.dataset['cases'][0]
        case['reviewer'] = 'Synthetic author'
        for p in case['pairs']:
            p.update(relationship='same_cause' if p['candidate'] == 1 else 'unrelated', reason='Synthetic truth.')

    def fake(self, packet, model, key):
        result = validate_judgment(raw(packet), packet)
        return {**result, 'packet_sha256': fingerprint(packet), 'model': model}

    def test_packet_does_not_include_reference_labels_or_scores(self):
        seed = {**self.new, 'reviewer': 'SECRET_LABELER', 'relationship': 'SECRET_LABEL', 'score': 99999}
        packet = build_packet('demo/demo', seed, self.old)
        encoded = json.dumps(packet)
        self.assertNotIn('SECRET_LABEL', encoded)
        self.assertNotIn('99999', encoded)
        self.assertTrue(all(not c['history_available'] for c in packet['coverage']))

    def test_packet_truncation_is_visible_and_preserves_both_ends(self):
        seed = {**self.new, 'body': 'start' + 'a' * 20000 + 'failure at end'}
        packet = build_packet('demo/demo', seed, self.old)
        chunks = [s for s in packet['sources'] if s['owner'] == 'seed' and s['kind'] == 'report']
        self.assertEqual(len(chunks), 2)
        self.assertTrue(all(s['truncated'] for s in chunks))
        for s in chunks:
            self.assertEqual(s['text'], seed['body'][s['start']:s['start'] + len(s['text'])])

    def test_citation_fabrication_is_gated_and_counted(self):
        output = raw(self.packet)
        output['citations'][0]['quote'] = 'Invented quote that is not in the source.'
        result = validate_judgment(output, self.packet)
        self.assertEqual(result['relationship'], 'uncertain')
        self.assertEqual(len(result['invalid_citations']), 1)
        self.assertEqual(result['proposed_relationship'], 'same_cause')

    def test_one_bad_quote_is_discarded_without_voiding_sufficient_evidence(self):
        output = raw(self.packet)
        output['citations'].append({'source_id': 'seed:body:0', 'quote': 'Invented quote not in the source.',
                                    'supports': 'symptom'})
        result = validate_judgment(output, self.packet)
        self.assertEqual(result['relationship'], 'same_cause')
        self.assertEqual(len(result['invalid_citations']), 1)
        self.assertEqual(len(result['citations']), 2)

    def test_quotes_tolerate_formatting_but_not_altered_words(self):
        source = 'The writer now emits\nthe narrow width; the reader’s walk stops one byte early.'
        self.assertEqual(locate_quote('The writer now emits the narrow width', source),
                         'The writer now emits\nthe narrow width')
        self.assertEqual(locate_quote("the reader's walk stops", source), 'the reader’s walk stops')
        self.assertEqual(locate_quote('The writer now emits.... Stops one byte early.', source),
                         'The writer now emits … stops one byte early')
        self.assertEqual(locate_quote('THE ABORT: === ASSERTION FAILED ===', 'the abort:\n```\n=== assertion failed ==='),
                         'the abort:\n```\n=== assertion failed ===')
        for altered in ('The writer now writes the narrow width',      # changed word
                        'stops one byte early … The writer now emits',  # segments out of order
                        'The writer … one',                             # segment too short to verify
                        'emits'):
            self.assertIsNone(locate_quote(altered, source), altered)

    def test_valid_quotes_do_not_replace_causal_evidence_roles(self):
        output = raw(self.packet)
        for c in output['citations']:
            c['supports'] = 'symptom'
        result = validate_judgment(output, self.packet)
        self.assertEqual(result['relationship'], 'uncertain')
        self.assertTrue(result['validation_issues'])

    def test_same_cause_can_pass_but_remains_provisional(self):
        result = validate_judgment(raw(self.packet), self.packet)
        self.assertEqual(result['relationship'], 'same_cause')
        self.assertEqual(result['status'], 'provisional')

    def test_linked_copy_of_seed_cannot_supply_candidate_cause(self):
        linked_seed = {'repository': 'demo/demo', 'number': 3, 'kind': 'issues', 'record': self.new}
        packet = build_packet('demo/demo', self.new, self.old, {1: history(self.old, [linked_seed])})
        output = raw(packet)
        copy_cite = {'source_id': 'candidate:linked:0:0', 'quote': self.new['body'], 'supports': 'cause'}
        output['citations'][1] = copy_cite
        rejected = validate_judgment(output, packet)
        self.assertEqual(rejected['relationship'], 'uncertain')
        self.assertFalse(rejected['invalid_citations'])  # Both excerpts really occur in the packet.
        legacy = {**rejected, 'relationship': 'same_cause', 'validation_issues': [], 'status': 'provisional'}
        self.assertEqual(recheck_saved_judgment(legacy, packet)['relationship'], 'uncertain')
        self.assertEqual(recheck_saved_judgment(legacy, None)['relationship'], 'uncertain')

    def test_shared_pull_request_can_document_a_fix_but_cannot_supply_both_causes(self):
        pr = {**self.old, 'html_url': 'https://github.com/demo/demo/pull/10', 'number': 10,
              'body': 'The stale socket fix passed the reconnect check in version 2.0.'}
        link = {'repository': 'demo/demo', 'kind': 'pulls', 'number': 10, 'record': pr}
        seed = {**self.new, 'body': 'The stale socket returns after reconnect in version 2.0, which includes the fix.'}
        packet = build_packet('demo/demo', seed, self.old, {1: history(self.old, [link]), 3: history(seed, [link])})
        def cite(source, quote, role):
            return {'source_id': source, 'quote': quote, 'supports': role}
        output = raw(packet, 'recurrence')
        output['citations'] += [cite('candidate:linked:0:0', pr['body'], 'fix_effective'),
                                cite('seed:body:0', seed['body'], 'later_failure'),
                                cite('seed:body:0', seed['body'], 'version_contains_fix')]
        self.assertEqual(validate_judgment(output, packet)['relationship'], 'recurrence')
        output['citations'][:2] = [cite(f'{side}:linked:0:0', pr['body'], 'cause') for side in ('seed','candidate')]
        self.assertEqual(validate_judgment(output, packet)['relationship'], 'uncertain')

    def test_recurrence_requires_effective_fix_and_version_evidence(self):
        result = validate_judgment(raw(self.packet, 'recurrence'), self.packet)
        # Shared-cause evidence from both reports survives; the unsupported recurrence claim does not.
        self.assertEqual(result['relationship'], 'same_cause')
        self.assertEqual(result['status'], 'needs_review')
        self.assertTrue(any('effective fix' in i for i in result['validation_issues']))
        output = raw(self.packet, 'recurrence')
        output['citations'][1]['supports'] = 'symptom'
        self.assertEqual(validate_judgment(output, self.packet)['relationship'], 'uncertain')

    def recurrence_packet(self, updated_at='2019-01-01T00:00:00Z'):
        old_history = history(self.old)
        old_history['comments'] = [{'id': 10, 'body': 'The fix was reproduced and verified effective.',
                                    'html_url': self.old['html_url'] + '#issuecomment-10',
                                    'created_at': '2019-01-01T00:00:00Z', 'updated_at': updated_at}]
        packet = build_packet('demo/demo', self.new, self.old, {1: old_history})
        output = raw(packet, 'recurrence')
        comment = next(s for s in packet['sources'] if s['kind'] == 'comment')
        output['citations'].append({'source_id': comment['id'], 'quote': comment['text'], 'supports': 'fix_effective'})
        seed = next(s for s in packet['sources'] if s['kind'] == 'report' and s['owner'] == 'seed')
        # Deliberately synthetic: structural gates cannot validate semantic entailment.
        for role in ('later_failure', 'version_contains_fix'):
            output['citations'].append({'source_id': seed['id'], 'quote': seed['text'], 'supports': role})
        return packet, output

    def test_recurrence_is_still_hypothesis_after_structural_gates(self):
        packet, output = self.recurrence_packet()
        result = validate_judgment(output, packet)
        self.assertEqual(result['relationship'], 'recurrence')
        self.assertEqual(result['status'], 'provisional')
        self.assertIn('do not verify causal truth', result['notice'])

    def test_later_edited_comment_cannot_establish_prior_effective_fix(self):
        packet, output = self.recurrence_packet('2021-01-01T00:00:00Z')
        result = validate_judgment(output, packet)
        self.assertEqual(result['relationship'], 'same_cause')
        self.assertTrue(any('effective fix' in i for i in result['validation_issues']))

    @patch('judge.urllib.request.build_opener')
    def test_responses_api_schema_untrusted_data_roles_and_no_storage(self, opener):
        response = {'status': 'completed', 'model': 'configured-model', 'output': [
            {'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(raw(self.packet))}]}]}
        opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
        result = call_openai(self.packet, 'configured-model', 'test-key')
        request = opener.return_value.open.call_args.args[0]
        payload = json.loads(request.data)
        self.assertFalse(payload['store'])
        self.assertTrue(payload['text']['format']['strict'])
        self.assertEqual(payload['model'], 'configured-model')
        self.assertEqual(payload['input'][0], {'role': 'system', 'content': INSTRUCTIONS})
        self.assertEqual(json.loads(payload['input'][1]['content']), self.packet)
        self.assertEqual(result['relationship'], 'same_cause')

    @patch('judge.urllib.request.build_opener')
    def test_refusal_incomplete_invalid_json_and_errors_are_not_labels(self, opener):
        responses = [{'status': 'incomplete'}, {'status': 'completed', 'output': None},
            {'status': 'completed', 'output': [{'type': 'message', 'content': None}]},
            {'status': 'completed', 'output': [
            {'type': 'message', 'content': [{'type': 'refusal', 'refusal': 'No'}]}]},
            {'status': 'completed', 'output': []}]
        for response in responses:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
            with self.subTest(response=response), self.assertRaises(RuntimeError):
                call_openai(self.packet, 'model', 'secret-key')
        opener.return_value.open.side_effect = urllib.error.HTTPError('url', 429, 'secret-key', {}, None)
        with self.assertRaisesRegex(RuntimeError, 'HTTP 429') as error:
            call_openai(self.packet, 'model', 'secret-key')
        self.assertNotIn('secret-key', str(error.exception))

    def test_dry_run_needs_no_key_and_contains_no_predictions(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            output = Path(tmp) / 'run.json'
            run = judge_dataset(self.dataset, output, dry_run=True, limit=65)
            self.assertEqual(run['status'], 'prepared')
            self.assertTrue(all('judgment' not in p for p in run['predictions']))
            with self.assertRaisesRegex(ValueError, 'dry run'):
                evaluate_judge(self.dataset, run, 1)
            with self.assertRaises(FileExistsError):
                judge_dataset(self.dataset, output, dry_run=True)

    def test_missing_key_does_not_create_output_or_make_calls(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            output = Path(tmp) / 'run.json'
            with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'):
                judge_dataset(self.dataset, output, model='model')
            self.assertFalse(output.exists())

    @patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'})
    def test_batch_preserves_completed_results_on_failure(self):
        calls = 0
        def fail_second(packet, model, key):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError('Provider unavailable')
            return self.fake(packet, model, key)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'run.json'
            with self.assertRaises(RuntimeError):
                judge_dataset(self.dataset, output, 'model', 10, call=fail_second)
            saved = json.loads(output.read_text())
            self.assertEqual(saved['status'], 'interrupted')
            self.assertEqual(len(saved['predictions']), 1)

    @patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'})
    def test_agreement_reranking_and_exact_dataset_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = judge_dataset(self.dataset, Path(tmp) / 'run.json', 'model', 10, retrieval_pool=2, call=self.fake)
        result = evaluate_judge(self.dataset, run, 1)
        self.assertEqual(result['label_agreement'], 0.5)
        self.assertEqual(result['counts']['causal_claims_on_reference_unrelated'], 1)
        self.assertEqual(result['invalid_citation_rate'], 0)
        self.assertEqual(result['reranking']['comparable_cases'], 1)
        changed = copy.deepcopy(self.dataset)
        changed['records'][0]['body'] += ' changed'
        with self.assertRaisesRegex(ValueError, 'exact frozen dataset'):
            evaluate_judge(changed, run, 1)
        run['predictions'][0]['packet']['sources'][0]['text'] += ' edited'
        with self.assertRaisesRegex(ValueError, 'packet has changed'):
            evaluate_judge(self.dataset, run, 1)

    @patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'})
    def test_partial_pool_does_not_get_reranking_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = judge_dataset(self.dataset, Path(tmp) / 'run.json', 'model', 1, retrieval_pool=2, call=self.fake)
        result = evaluate_judge(self.dataset, run, 1)
        self.assertIsNone(result['cases'][0]['bm25_then_judge'])
        self.assertEqual(result['reranking']['comparable_cases'], 0)

    @patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'})
    def test_reranker_uses_model_predictions_not_reference_labels(self):
        def classify(packet, model, key):
            result = validate_judgment(raw(packet, 'same_cause' if packet['candidate'] == 1 else 'unrelated'), packet)
            return {**result, 'packet_sha256': fingerprint(packet)}
        with tempfile.TemporaryDirectory() as tmp:
            run = judge_dataset(self.dataset, Path(tmp) / 'run.json', 'model', 10, retrieval_pool=2, call=classify)
        with patch('judge_evaluation.rank_reports', return_value=('timeout', [{'number': 2}, {'number': 1}], 2)):
            result = evaluate_judge(self.dataset, run, 1)
        self.assertEqual(result['reranking']['bm25'], 0)
        self.assertEqual(result['reranking']['bm25_then_judge'], 1)
        self.assertEqual(result['cases'][0]['bm25_then_judge']['returned'], [1])

    @patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'})
    @patch('investigation.collect_history')
    @patch('judge.call_openai')
    def test_trace_calls_judge_and_renders_cited_hypothesis(self, classify, collect):
        records = {r['number']: r for r in (self.old, self.other, self.new)}
        collect.side_effect = lambda repo, number, *args: history(records[number])
        classify.side_effect = self.fake
        result = trace_report(self.connection, 'demo/demo', 3, limit=2, judge_model='model')
        report = render_investigation(result)
        self.assertIn('Model hypothesis:', report)
        self.assertIn('causal truth still requires review', report)
        self.assertEqual(classify.call_count, 2)

    @patch.dict(os.environ, {}, clear=True)
    @patch('investigation.collect_history')
    def test_trace_missing_key_fails_before_github_or_openai(self, collect):
        with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'):
            trace_report(self.connection, 'demo/demo', 3, judge_model='model')
        collect.assert_not_called()

    @patch.dict(os.environ, {'OPENAI_API_KEY': 'test-key'})
    @patch('investigation.collect_history')
    @patch('judge.call_openai', side_effect=RuntimeError('Rate limited'))
    def test_trace_provider_failure_preserves_evidence_and_stops_calls(self, classify, collect):
        records = {r['number']: r for r in (self.old, self.other, self.new)}
        collect.side_effect = lambda repo, number, *args: history(records[number])
        result = trace_report(self.connection, 'demo/demo', 3, limit=2, judge_model='model')
        self.assertEqual(classify.call_count, 1)
        self.assertIn('Model evaluation stopped', render_investigation(result))

    def test_reserved_seeds_are_disjoint_and_unreviewed(self):
        dataset = copy.deepcopy(self.dataset)
        dataset['records'].extend(issue(n, f'Fault {n}', 2021 + n % 3, 'No explicit references here.') for n in range(4, 15))
        reserved = reserve_holdout(dataset, 8)
        self.assertEqual(len(reserved['cases']), 8)
        self.assertTrue(all(c['seed'] not in (1, 2, 3) for c in reserved['cases']))
        self.assertTrue(all(p['relationship'] == 'unreviewed' for c in reserved['cases'] for p in c['pairs']))

    def test_focused_query_drops_log_noise_but_keeps_errors(self):
        record = issue(10, 'make test fails', 2022, '```text\n[ok]: ACL #99 regression\n'
                       + 'Killing still running master data\n' * 100
                       + '[exception]: tail: cannot open +31\n```\nFails on a clean installation.')
        query = report_query(record)
        self.assertIn('tail', query)
        for word in ('killing', 'still', 'running', 'acl'):
            self.assertNotIn(word, query.split())
        self.assertIn('killing', report_query(record, 'legacy'))
        self.assertNotIn('dangerous()', focused_text('~~~c\ndangerous();\n~~~'))

    def test_passing_test_references_disappear_but_failure_references_remain(self):
        record = issue(10, 'failure', 2022, '\x1b[32m[ok]: regression #1\x1b[0m\n[err]: regression #2\nRelated to #3')
        refs = reference_evidence(record, 'demo/demo')
        self.assertEqual({r['to'] for r in refs}, {2, 3})

    def test_crash_log_numbers_are_not_issue_references(self):
        # Seen live on redis#14491: "Bio worker thread #1" in a pasted log outranked the real duplicate.
        body = ('Crash:\n```\n09:51:36.689 # Bio worker thread #1 terminated\n#2 0x55d1 in main\n```\n'
                '#3 0x7f00 in foo\nRun `#4` here. Maybe duplicate of #5, see https://github.com/demo/demo/issues/6')
        refs = reference_evidence(issue(10, 'crash', 2022, body), 'demo/demo')
        self.assertEqual({r['to'] for r in refs}, {5, 6})

    def test_blind_review_is_unlabeled_and_human_agreement_starts_null(self):
        review = blind_review(self.dataset, 2)
        self.assertTrue(all(p['relationship'] == 'unreviewed' and not p['reason']
                            for c in review['cases'] for p in c['pairs']))
        self.assertTrue(all(not c['reviewer'] for c in review['cases']))
        result = compare_human(self.dataset, review)
        self.assertIsNone(result['exact_agreement_with_ai'])
        self.assertEqual(result['pending_pairs'], 2)

    def test_cli_can_prepare_evidence_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            dataset, output = Path(tmp) / 'pairs.json', Path(tmp) / 'packets.json'
            dataset.write_text(json.dumps(self.dataset))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(infrascope.main(['judge-pairs', '--dataset', str(dataset),
                                                  '--output', str(output), '--dry-run']), 0)
            self.assertEqual(json.loads(output.read_text())['status'], 'prepared')


if __name__ == '__main__':
    unittest.main()
