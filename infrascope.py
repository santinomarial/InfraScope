"""Collect and inspect GitHub issues using only the Python standard library."""

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def repository(value):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
        raise argparse.ArgumentTypeError("Use a repository in owner/name format.")
    return value.lower()


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("Must be at least 1.")
    return number


def fetch_issues(repo, max_pages=1, token=None):
    """Fetch a bounded sample, excluding PRs (which share the issues endpoint)."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "InfraScope"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    records = []
    for page in range(1, max_pages + 1):
        query = urlencode({"state": "all", "sort": "created", "direction": "desc",
                           "per_page": 100, "page": page})
        request = Request(f"https://api.github.com/repos/{repo}/issues?{query}",
                          headers=headers)
        try:
            with urlopen(request, timeout=30) as response:
                batch = json.load(response)
                has_next = 'rel="next"' in response.headers.get("Link", "")
        except HTTPError as error:
            if error.code in (403, 429):
                raise RuntimeError("GitHub denied access or rate-limited the request. "
                                   "Wait and retry, or set GITHUB_TOKEN.") from error
            if error.code == 404:
                raise RuntimeError(f"Repository {repo} was not found or is inaccessible.") from error
            raise RuntimeError(f"GitHub returned HTTP {error.code}.") from error
        except (URLError, TimeoutError) as error:
            raise RuntimeError("Could not reach GitHub. Check your connection and retry.") from error
        if not isinstance(batch, list) or any(not isinstance(item, dict) for item in batch):
            raise ValueError("Expected a JSON array of GitHub issue objects.")
        records.extend(item for item in batch if "pull_request" not in item)
        if not has_next:
            break
    return records


def connect_database(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("""
        CREATE TABLE IF NOT EXISTS issues (
            repository TEXT NOT NULL,
            number INTEGER NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            state TEXT NOT NULL,
            url TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (repository, number)
        )
    """)
    return connection


def save_issues(connection, repo, records):
    """Validate first, then insert/update the batch in one transaction."""
    if not isinstance(records, list):
        raise ValueError("Expected a JSON array of GitHub issue objects.")
    rows = []
    for item in records:
        if not isinstance(item, dict):
            raise ValueError("Each issue must be a JSON object.")
        if "pull_request" in item:
            continue
        required = ("title", "state", "html_url", "created_at", "updated_at")
        if (type(item.get("number")) is not int or item["number"] < 1
                or any(not isinstance(item.get(key), str) for key in required)
                or item.get("state") not in ("open", "closed")
                or (item.get("body") is not None and not isinstance(item["body"], str))):
            raise ValueError("Issue is missing valid number, title, state, URL, timestamps, or body.")
        rows.append((repo, item["number"], item["title"], item.get("body") or "",
                     item["state"], item["html_url"], item["created_at"], item["updated_at"]))
    with connection:
        connection.executemany("""
            INSERT INTO issues VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(repository, number) DO UPDATE SET
                title=excluded.title, body=excluded.body, state=excluded.state,
                url=excluded.url, created_at=excluded.created_at,
                updated_at=excluded.updated_at
            WHERE excluded.updated_at >= issues.updated_at
        """, rows)
    return len(rows)


def find_issues(connection, repo, query="", limit=10):
    return connection.execute("""
        SELECT * FROM issues WHERE repository = ?
          AND (instr(lower(title), lower(?)) > 0 OR instr(lower(body), lower(?)) > 0)
        ORDER BY created_at DESC, number DESC LIMIT ?
    """, (repo, query, query, limit)).fetchall()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    collect = subparsers.add_parser("collect", help="Fetch a bounded issue sample or import a fixture")
    collect.add_argument("--max-pages", type=positive_int, default=1,
                         help="Maximum API pages, 100 records/page including PRs (default: 1)")
    collect.add_argument("--fixture", type=Path, help="Import local JSON instead of contacting GitHub")
    show = subparsers.add_parser("list", help="Inspect stored issues or search their text")
    show.add_argument("--query", default="", help="Case-insensitive literal substring")
    show.add_argument("--limit", type=positive_int, default=10)
    for command in (collect, show):
        command.add_argument("--repo", type=repository, default="redis/redis")
        command.add_argument("--db", type=Path, default=Path("data/infrascope.sqlite3"))
    args = parser.parse_args(argv)
    connection = None
    try:
        if args.command == "collect":
            if args.fixture:
                records = json.loads(args.fixture.read_text(encoding="utf-8"))
            else:
                records = fetch_issues(args.repo, args.max_pages, os.environ.get("GITHUB_TOKEN"))
            connection = connect_database(args.db)
            count = save_issues(connection, args.repo, records)
            total = connection.execute("SELECT COUNT(*) FROM issues WHERE repository = ?",
                                       (args.repo,)).fetchone()[0]
            print(f"Processed {count} issues; {total} stored for {args.repo} in {args.db}.")
            print("Source: local fixture (not live data)." if args.fixture else
                  f"Source: GitHub; at most {args.max_pages} API page(s). This is a bounded sample.")
        else:
            if not args.db.is_file():
                raise ValueError("Database does not exist. Run collect first.")
            connection = connect_database(args.db)
            rows = find_issues(connection, args.repo, args.query, args.limit)
            for row in rows:
                # JSON escaping keeps untrusted titles from injecting terminal controls.
                print(f"#{row['number']} [{row['state']}] {json.dumps(row['title'], ensure_ascii=False)}")
                print(f"  {json.dumps(row['url'], ensure_ascii=False)}")
            print(f"Showing {len(rows)} matching issue(s) for {args.repo}.")
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        if connection is not None:
            connection.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
