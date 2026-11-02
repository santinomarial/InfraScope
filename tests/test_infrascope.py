import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import infrascope


FIXTURE = Path(__file__).parent / "fixtures" / "issues.json"


class PrototypeTests(unittest.TestCase):
    def setUp(self):
        self.records = json.loads(FIXTURE.read_text())
        self.connection = infrascope.connect_database(":memory:")
        self.addCleanup(self.connection.close)

    def test_import_filters_prs_and_handles_null_body(self):
        self.assertEqual(infrascope.save_issues(self.connection, "demo/demo", self.records), 2)
        rows = infrascope.find_issues(self.connection, "demo/demo")
        self.assertEqual([row["number"] for row in rows], [2, 1])
        self.assertEqual(rows[0]["body"], "")

    def test_repeat_import_updates_without_duplicates(self):
        infrascope.save_issues(self.connection, "demo/demo", self.records)
        self.records[0].update(title="Updated timeout", state="closed",
                               updated_at="2026-02-01T00:00:00Z")
        infrascope.save_issues(self.connection, "demo/demo", self.records)
        rows = infrascope.find_issues(self.connection, "demo/demo")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["title"], "Updated timeout")
        self.assertEqual(rows[1]["state"], "closed")

    def test_old_import_does_not_replace_newer_data(self):
        original = copy.deepcopy(self.records)
        self.records[0].update(title="Newer", updated_at="2026-02-01T00:00:00Z")
        infrascope.save_issues(self.connection, "demo/demo", self.records)
        infrascope.save_issues(self.connection, "demo/demo", original)
        self.assertEqual(infrascope.find_issues(self.connection, "demo/demo")[1]["title"], "Newer")

    def test_search_body_case_and_repository_isolation(self):
        infrascope.save_issues(self.connection, "demo/demo", self.records)
        infrascope.save_issues(self.connection, "other/repo", self.records)
        rows = infrascope.find_issues(self.connection, "demo/demo", "CLIENT")
        self.assertEqual([row["number"] for row in rows], [1])
        self.assertEqual(len(infrascope.find_issues(self.connection, "other/repo")), 2)
        self.assertEqual(infrascope.find_issues(self.connection, "demo/demo", "' OR 1=1 --"), [])
        self.assertEqual(infrascope.find_issues(self.connection, "demo/demo", "%"), [])

    def test_invalid_batch_leaves_no_partial_import(self):
        with self.assertRaises(ValueError):
            infrascope.save_issues(self.connection, "demo/demo", [self.records[0], {"number": 9}])
        self.assertEqual(infrascope.find_issues(self.connection, "demo/demo"), [])

    @staticmethod
    def response(records, more=False):
        response = io.StringIO(json.dumps(records))
        response.headers = {"Link": '<https://api.github.com/example?page=2>; rel="next"'} if more else {}
        return response

    @patch("infrascope.urlopen")
    def test_pagination_including_a_pr_only_page(self, request):
        request.side_effect = [self.response([self.records[2]], more=True),
                               self.response(self.records[:2])]
        result = infrascope.fetch_issues("demo/demo", max_pages=5)
        self.assertEqual(len(result), 2)
        self.assertEqual(request.call_count, 2)
        self.assertIn("page=2", request.call_args.args[0].full_url)

    @patch("infrascope.urlopen")
    def test_page_cap(self, request):
        request.return_value = self.response(self.records, more=True)
        self.assertEqual(len(infrascope.fetch_issues("demo/demo", max_pages=1)), 2)
        self.assertEqual(request.call_count, 1)

    @patch("infrascope.urlopen")
    def test_network_and_http_failures(self, request):
        for error, message in [(URLError("offline"), "Could not reach"),
                               (HTTPError("url", 404, "missing", {}, None), "not found"),
                               (HTTPError("url", 429, "limited", {}, None), "rate-limited")]:
            with self.subTest(error=error):
                request.side_effect = error
                with self.assertRaisesRegex(RuntimeError, message):
                    infrascope.fetch_issues("demo/demo")

    @patch("infrascope.urlopen")
    def test_invalid_api_response(self, request):
        request.return_value = self.response({"message": "unexpected"})
        with self.assertRaises(ValueError):
            infrascope.fetch_issues("demo/demo")

    def test_cli_persists_and_searches_across_connections(self):
        with tempfile.TemporaryDirectory() as directory:
            db = str(Path(directory) / "nested" / "issues.sqlite3")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                for _ in range(2):
                    self.assertEqual(infrascope.main(["collect", "--repo", "demo/demo", "--db", db,
                                                     "--fixture", str(FIXTURE)]), 0)
                self.assertEqual(infrascope.main(["list", "--repo", "demo/demo", "--db", db,
                                                 "--query", "timeout"]), 0)
            self.assertIn("2 stored", output.getvalue())
            self.assertIn("#1 [open]", output.getvalue())
            self.assertIn("Showing 1 matching", output.getvalue())


if __name__ == "__main__":
    unittest.main()
