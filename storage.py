"""SQLite storage for collected issues and the substring search baseline."""

from pathlib import Path
import sqlite3


def connect_database(path):
    if str(path) != ':memory:':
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


def count_issues(connection, repo):
    return connection.execute("SELECT COUNT(*) FROM issues WHERE repository = ?",
                              (repo,)).fetchone()[0]


def find_issues(connection, repo, query="", limit=10):
    """Baseline search: every whitespace-separated word must appear, newest first."""
    words = list(dict.fromkeys(query.split()))
    clauses = "".join(" AND (instr(lower(title), lower(?)) > 0 OR instr(lower(body), lower(?)) > 0)"
                      for _ in words)
    params = [value for word in words for value in (word, word)]
    return connection.execute(f"""
        SELECT * FROM issues WHERE repository = ?{clauses}
        ORDER BY created_at DESC, number DESC LIMIT ?
    """, (repo, *params, limit)).fetchall()
