"""Rank stemmed query terms using SQLite FTS5; scores are not bug relationships."""

import re
import sqlite3


TOKENIZER = 'porter unicode61'


def ensure_index(connection):
    """Index existing databases on first search; triggers maintain subsequent edits."""
    existing = connection.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'issues_fts'"
    ).fetchone()
    if existing and TOKENIZER in existing[0]:
        return
    connection.execute('SAVEPOINT initialize_search')
    try:
        if existing:
            # Indexes built before stemming was added are rebuilt with the current tokenizer.
            for trigger in ('insert', 'delete', 'update'):
                connection.execute(f'DROP TRIGGER IF EXISTS issues_search_{trigger}')
            connection.execute('DROP TABLE issues_fts')
        connection.execute(f"""
            CREATE VIRTUAL TABLE issues_fts USING fts5(
                title, body, content='issues', content_rowid='rowid',
                tokenize='{TOKENIZER}'
            )
        """)
        connection.execute("""
            CREATE TRIGGER issues_search_insert AFTER INSERT ON issues BEGIN
                INSERT INTO issues_fts(rowid, title, body)
                VALUES (new.rowid, new.title, new.body);
            END
        """)
        connection.execute("""
            CREATE TRIGGER issues_search_delete AFTER DELETE ON issues BEGIN
                INSERT INTO issues_fts(issues_fts, rowid, title, body)
                VALUES ('delete', old.rowid, old.title, old.body);
            END
        """)
        connection.execute("""
            CREATE TRIGGER issues_search_update AFTER UPDATE ON issues BEGIN
                INSERT INTO issues_fts(issues_fts, rowid, title, body)
                VALUES ('delete', old.rowid, old.title, old.body);
                INSERT INTO issues_fts(rowid, title, body)
                VALUES (new.rowid, new.title, new.body);
            END
        """)
        connection.execute("INSERT INTO issues_fts(issues_fts) VALUES ('rebuild')")
        connection.execute('RELEASE initialize_search')
    except sqlite3.Error as error:
        connection.execute('ROLLBACK TO initialize_search')
        connection.execute('RELEASE initialize_search')
        if 'no such module: fts5' in str(error).lower():
            raise RuntimeError(
                'Ranked search requires a Python SQLite build with FTS5. '
                'The original list --query command still works.'
            ) from error
        raise


def query_expression(query):
    """Treat user input as plain words, never as FTS operators or SQL."""
    words = list(dict.fromkeys(re.findall(r'[^\W_]+', query.casefold())))
    if not words:
        raise ValueError('Enter a search query containing letters or numbers.')
    if len(words) > 64:
        raise ValueError('Use at most 64 distinct search words.')
    return ' OR '.join('"' + word + '"' for word in words)


def search_issues(connection, repo, query, limit=10, *, title_weight=2.0):
    expression = query_expression(query)
    ensure_index(connection)
    return connection.execute("""
        SELECT issues.*, bm25(issues_fts, ?, 1.0) AS relevance_score,
               snippet(issues_fts, -1, '[', ']', ' … ', 24) AS excerpt
        FROM issues_fts JOIN issues ON issues.rowid = issues_fts.rowid
        WHERE issues_fts MATCH ? AND issues.repository = ?
        ORDER BY relevance_score ASC, issues.number ASC LIMIT ?
    """, (title_weight, expression, repo, limit)).fetchall()
