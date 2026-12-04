"""Fix checks read release and commit records offline here; GitHub is always stubbed."""

import re
import unittest
from unittest.mock import patch

import github
from fixcheck import (affected_versions, check_fix, contains_commit, fix_evidence,
                      first_release_mentioning, verdict)

REPO = 'redis/redis'
KNOWN = {v: v for v in ('8.2.1', '8.2.2', '8.2.3', '8.2.4', '7.4.0')}


def comment(body, role='COLLABORATOR', login='maintainer'):
    return {'body': body, 'author_association': role, 'user': {'login': login},
            'html_url': 'https://github.com/redis/redis/issues/1#issuecomment-1',
            'created_at': '2025-11-03T00:00:00Z'}


def snapshot(number, comments=(), linked=()):
    return {'number': number, 'comments': list(comments), 'linked': list(linked),
            'issue': {'number': number, 'title': 'Crash', 'body': ''}}


class FixCheckTests(unittest.TestCase):
    def test_product_version_outranks_module_versions_and_timestamps(self):
        # From redis#14491: a module version also matches a Redis release tag.
        issue = {'title': '[CRASH] xackdel', 'body': '09:50:02.831 * Redis version=8.2.2, bits=64\n'
                                                     '* <bf> RedisBloom version 8.2.3 (Git=unknown)\n'
                                                     'glibc 2.31 and 10.0.0.1'}
        ranked = affected_versions(issue, REPO, KNOWN)
        self.assertEqual(ranked[0]['version'], '8.2.2')
        self.assertIn('Redis version=8.2.2', ranked[0]['context'])
        self.assertEqual([r['version'] for r in ranked], ['8.2.2', '8.2.3'])

    def test_only_maintainer_statements_that_name_a_release_count(self):
        old = snapshot(14382, [
            comment('this issue is fixed in version [8.2.3](https://github.com/redis/redis/releases/tag/8.2.3)'),
            comment('I think it was fixed in 8.2.1', role='NONE', login='visitor'),
            comment('Sorry, 8.2.2 is not fixed in 8.2.2 yet.'),
            comment('this issue will be fixed in the next release'),
        ])
        evidence = fix_evidence(old, REPO, [], KNOWN)
        self.assertEqual([(e['kind'], e['version']) for e in evidence], [('maintainer_statement', '8.2.3')])
        self.assertEqual(evidence[0]['author'], 'maintainer')
        self.assertEqual(evidence[0]['quote'], 'maintainer (collaborator): this issue is fixed in version 8.2.3')

    def test_release_notes_and_merged_pull_requests_are_evidence(self):
        releases = [{'tag_name': '8.2.4', 'published_at': '2025-12-01T00:00:00Z', 'body': 'Fix crash (#16099)',
                     'html_url': 'https://github.com/redis/redis/releases/tag/8.2.4'},
                    {'tag_name': '8.2.3', 'published_at': '2025-11-02T00:00:00Z', 'body': 'Unrelated #9',
                     'html_url': 'https://github.com/redis/redis/releases/tag/8.2.3'}]
        pr = {'repository': REPO, 'kind': 'pulls', 'number': 16099,
              'record': {'merged_at': '2025-11-20T00:00:00Z', 'merge_commit_sha': 'a' * 40,
                         'html_url': 'https://github.com/redis/redis/pull/16099', 'title': 'Fix crash'}}
        self.assertEqual(fix_evidence(snapshot(16078, linked=[pr]), REPO, releases, KNOWN), [])  # No closing keyword.
        pr['record']['body'] = 'Fixes #16078 by reading both encodings.'
        evidence = fix_evidence(snapshot(16078, linked=[pr]), REPO, releases, KNOWN)
        self.assertEqual([(e['kind'], e.get('version')) for e in evidence],
                         [('merged_pr', None), ('release_notes', '8.2.4')])
        self.assertEqual(first_release_mentioning(releases, 9, REPO, KNOWN)[0], '8.2.3')
        self.assertIsNone(first_release_mentioning(releases, 99, REPO, KNOWN)[0])

    def test_only_closing_keywords_make_a_pull_request_a_fix(self):
        from fixcheck import closes
        for text in ('Fixes #12', 'closes redis/redis#12', 'Resolved: https://github.com/redis/redis/issues/12',
                     'This PR fixed #12 for good'):
            self.assertTrue(closes(text, 12, REPO), text)
        for text in ('Related to #12', 'See #12', 'Fixes #123', 'fixes other/repo#12', 'Refactor (#12)'):
            self.assertFalse(closes(text, 12, REPO), text)

    def test_verdicts_compare_the_report_version_with_the_fixed_release(self):
        statement = [{'kind': 'maintainer_statement', 'version': '8.2.3'}]
        status, message, fixed_in = verdict(14382, {'version': '8.2.2'}, statement)
        self.assertEqual((status, fixed_in), ('fix_missing', '8.2.3'))
        self.assertIn('Upgrading to 8.2.3', message)
        self.assertEqual(verdict(14382, {'version': '8.2.4'}, statement)[0], 'fix_included')
        self.assertEqual(verdict(14382, {'version': '8.2.3'}, statement)[0], 'fix_included')
        self.assertEqual(verdict(14382, None, statement)[0], 'version_unknown')
        self.assertEqual(verdict(14382, {'version': '8.2.2'}, [])[0], 'no_fix_found')
        ancestry = [{'kind': 'merged_pr', 'number': 5, 'contained': False}]
        status, message, _ = verdict(1, {'version': '8.2.2'}, ancestry)
        self.assertEqual(status, 'fix_missing')
        self.assertIn('backport', message)
        self.assertEqual(verdict(1, {'version': '8.2.2'}, [{**ancestry[0], 'contained': True}])[0], 'fix_included')
        self.assertEqual(verdict(1, {'version': '8.2.2'}, [{**ancestry[0], 'contained': None}])[0], 'version_unknown')

    def test_tag_containment_reads_the_compare_status(self):
        for status, expected in (('behind', True), ('identical', True), ('ahead', False), ('diverged', False)):
            with patch('github.request_json', return_value=({'status': status}, False)) as api:
                self.assertIs(contains_commit(REPO, '8.2.2', 'b' * 40), expected)
            self.assertEqual(api.call_args.args[0], f'/repos/{REPO}/compare/8.2.2...{"b" * 40}')
        with patch('github.request_json', side_effect=RuntimeError('404')):
            self.assertIsNone(contains_commit(REPO, '8.2.2', 'b' * 40))
        self.assertIsNone(contains_commit(REPO, '8.2.2', None))

    def test_end_to_end_reproduces_the_maintainers_answer(self):
        seed = snapshot(14491)
        seed['issue']['body'] = 'Redis version=8.2.2, bits=64\nRedisBloom version 8.2.3'
        old = snapshot(14382, [comment('@user this issue is fixed in version '
                                       '[8.2.3](https://github.com/redis/redis/releases/tag/8.2.3)')])
        with patch('fixcheck.repository_versions', return_value=KNOWN) as tags, \
                patch('fixcheck.repository_releases', return_value=[]):
            cache = {}
            result = check_fix(REPO, seed, old, cache=cache)
            check_fix(REPO, seed, old, cache=cache)
        self.assertEqual(tags.call_count, 1)  # Tags and releases are fetched once per investigation.
        self.assertEqual((result['verdict'], result['affected_version'], result['fixed_in']),
                         ('fix_missing', '8.2.2', '8.2.3'))
        self.assertIn('not that it worked', result['notice'])

    def test_only_fix_check_endpoints_were_added_to_the_client(self):
        for path in ('/repos/a/b/tags', '/repos/a/b/releases', f'/repos/a/b/compare/v1.2.3...{"c" * 40}'):
            self.assertTrue(re.fullmatch(github.ENDPOINT, path), path)
        for path in ('/repos/a/b/compare/main...HEAD', '/repos/a/b/compare/x/../y...' + 'c' * 40,
                     '/repos/a/b/releases/latest', '/repos/a/b/git/refs'):
            self.assertFalse(re.fullmatch(github.ENDPOINT, path), path)


if __name__ == '__main__':
    unittest.main()
