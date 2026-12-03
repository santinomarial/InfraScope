"""Shared investigation discussions, grouped by the evidence engineers are discussing."""

from contextlib import closing
import html
from urllib.parse import urlencode
from uuid import uuid4
import sqlite3

import streamlit as st

from history import github_url


def discussion_sources(connection, result):
    repo, seed = result['repository'], result['seed']
    connection.execute("""CREATE TABLE IF NOT EXISTS investigation_notes (
        id INTEGER PRIMARY KEY, submission TEXT NOT NULL UNIQUE,
        repository TEXT NOT NULL, seed INTEGER NOT NULL,
        source TEXT NOT NULL, label TEXT NOT NULL, author TEXT NOT NULL,
        kind TEXT NOT NULL, body TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S','now'))
    )""")
    connection.execute("""CREATE INDEX IF NOT EXISTS notes_by_thread
                          ON investigation_notes(repository, seed, source, id)""")
    connection.execute("""CREATE TABLE IF NOT EXISTS discussion_threads (
        repository TEXT NOT NULL, seed INTEGER NOT NULL, source TEXT NOT NULL, label TEXT NOT NULL,
        PRIMARY KEY(repository, seed, source)
    )""")
    sources = {f'https://github.com/{repo}/issues/{seed}': f'Issue #{seed} · investigation'}
    for candidate in result['comparisons']:
        sources[candidate['url']] = f'Issue #{candidate["number"]} · {candidate["title"]}'
    for snapshot in result['histories']:
        for link in snapshot['linked']:
            pr = link['kind'] == 'pulls'
            url = f'https://github.com/{link["repository"]}/{"pull" if pr else "issues"}/{link["number"]}'
            label = f'{"PR" if pr else "Issue"} {link["repository"]}#{link["number"]} · {link["record"]["title"]}'
            sources.setdefault(url, label)
    # A refresh can change the shortlist. Keep existing conversations reachable.
    for url, label in connection.execute("""SELECT source, label FROM investigation_notes
            WHERE repository=? AND seed=? GROUP BY source, label ORDER BY MIN(id)""", (repo, seed)):
        sources.setdefault(url, label)
    for url, label in connection.execute("""SELECT source, label FROM discussion_threads
            WHERE repository=? AND seed=? ORDER BY source""", (repo, seed)):
        sources.setdefault(url, label)
    return sources


def show_posts(connection, repo, seed, source):
    notes = connection.execute("""SELECT author, kind, body, created_at FROM investigation_notes
        WHERE repository=? AND seed=? AND source=? ORDER BY id""", (repo, seed, source)).fetchall()
    if not notes:
        st.caption('Start the discussion on this source.')
    for index, (author, kind, body, created_at) in enumerate(notes):
        with st.container(border=True, key=f'card-post-{source}-{index}'):
            # Plain text preserves multiline test results and treats user markup as text.
            tone = {'Suggested remedy': 'blue', 'Test result': 'green'}.get(kind, '')
            st.html(f'<div class="post-head"><span class="avatar">{html.escape(author[:1].upper())}</span>'
                    f'<strong>{html.escape(author)}</strong><span class="badge {tone}">{html.escape(kind)}</span>'
                    f'<span>{html.escape(created_at)} UTC</span></div>')
            st.text(body)


@st.fragment(run_every=5)
def discussion_feed(database, repo, seed, source):
    with closing(sqlite3.connect(database)) as reader:
        show_posts(reader, repo, seed, source)


def render_discussion(connection, result, query):
    repo, seed = result['repository'], result['seed']
    scope = f'notes-{repo}-{seed}'
    sources = discussion_sources(connection, result)
    st.caption('Engineers using the same InfraScope server can discuss a report or pull request here.')
    options = list(sources)
    shared_source = st.query_params.get('source')
    if shared_source is not None and shared_source not in sources:
        st.warning('This discussion link points to a source that is unavailable in this investigation.')
        st.markdown(f'[Choose a discussion thread](?{query}&view=discussion)')
        return
    source = st.selectbox('Discussion thread', options, format_func=sources.get, key=scope,
                          index=options.index(shared_source) if shared_source in sources else 0)
    # Save the thread before offering its link, even when it has no posts yet.
    with connection:
        connection.execute('INSERT INTO discussion_threads (repository, seed, source, label) '
                           'VALUES (?, ?, ?, ?) ON CONFLICT(repository, seed, source) DO NOTHING',
                           (repo, seed, source, sources[source]))
    params = urlencode({'view': 'discussion', 'source': source})
    with st.container(horizontal=True, gap='small', vertical_alignment='center'):
        st.link_button('Open shareable discussion link', f'?{query}&{params}')
        st.link_button('View discussion source on GitHub ↗', github_url(source, f'https://github.com/{repo}'))
    thread = f'{scope}-{source}'
    # The fragment gets its own connection on timer ticks, after the page connection closes.
    database = connection.execute('PRAGMA database_list').fetchone()[2]
    if database:
        discussion_feed(database, repo, seed, source)
    else:
        show_posts(connection, repo, seed, source)
    token_key = f'{thread}-submission'
    token = st.session_state.setdefault(token_key, uuid4().hex)
    with st.form(f'{thread}-compose'):
        name = st.text_input('Display name', max_chars=80, value=st.session_state.get('discussion_name', ''))
        kind = st.selectbox('Post type', ['Comment', 'Suggested remedy', 'Test result'])
        body = st.text_area('Message', max_chars=4000, key=f'message-{token}')
        post = st.form_submit_button('Post to discussion')
    if post:
        if not name.strip() or not body.strip():
            st.error('Enter a display name and a message.')
            return
        with connection:
            connection.execute("""INSERT INTO investigation_notes
                (submission, repository, seed, source, label, author, kind, body)
                VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(submission) DO NOTHING""",
                (token, repo, seed, source, sources[source], name.strip(), kind, body.strip()))
        st.session_state['discussion_name'] = name.strip()
        st.session_state[token_key] = uuid4().hex
        st.rerun()
