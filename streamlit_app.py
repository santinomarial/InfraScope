"""Run with: .venv/bin/python -m streamlit run streamlit_app.py"""

from contextlib import closing
from datetime import datetime, timezone
import html
import os
from pathlib import Path
from urllib.parse import urlencode
import sqlite3

import altair as alt
import pandas as pd
import streamlit as st

from github import fetch_issues, starting_issues
from commit_review import findings, review
from history import github_url, markdown_text
from investigation import (trace_report, render_investigation, review_saved, load_investigation,
                           discovery_summary, judgment_summary, case_conclusion, review_scope, ReviewConflict,
                           refresh_fix_checks)
from investigation_notes import render_discussion
from retrieval import search_issues
from storage import connect_database, save_issues
from ui_data import ROOT, repository_target, issue_repository, parse_issue, collection_stats, latest_saved, load_demo, combined_events, event_category


st.set_page_config(page_title='InfraScope · Issues', page_icon=':material/adjust:',
                   layout='wide', initial_sidebar_state='collapsed')
st.html(ROOT / '.streamlit/workspace.css')


def clean(value, limit=500):
    return markdown_text(value, limit)


def parse_date(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc)


def short_date(value):
    return parse_date(value).strftime('%b %d, %Y · %H:%M UTC')


# Categorical slots 1-3 of the validated reference palette; "Other" folds to neutral gray.
CATEGORY_COLORS = {'Reports': '#257de0', 'Discussion': '#f47230', 'Pull requests': '#00b894', 'Other activity': '#8a919c'}
CATEGORY_CLASS = {'Reports': 'cat-reports', 'Discussion': 'cat-discussion', 'Pull requests': 'cat-prs', 'Other activity': 'cat-other'}


def badge(text, tone=''):
    return f'<span class="badge {tone}">{html.escape(str(text))}</span>'


def chips(*badges):
    return '<div class="chips">' + ''.join(b for b in badges if b) + '</div>'


def case_status(result):
    """A short label and tone for the finding; the full sentence comes from case_conclusion."""
    candidates = result['comparisons']
    if not candidates:
        return 'No matches', 'muted'
    reviews = {c['judge']['relationship'] for c in candidates if 'judge' in c}
    if 'recurrence' in reviews:
        return 'Possible recurrence', 'red'
    if reviews & {'same_cause', 'shared_symptoms'}:
        return 'Related reports', 'blue'
    if any(c.get('judge_error') for c in candidates):
        return 'Review stopped', 'amber'
    if 'uncertain' in reviews:
        return 'Relationship uncertain', 'amber'
    if reviews:
        return 'No supported relationship', 'muted'
    return 'Recurrence unconfirmed', 'amber'


def review_badge(candidate):
    if 'judge' in candidate:
        relationship = candidate['judge']['relationship'].replace('_', ' ')
        return badge('AI: ' + relationship, 'red' if relationship == 'recurrence' else 'blue')
    if 'judge_error' in candidate:
        return badge('Review stopped', 'red')
    return badge('Awaiting review', 'amber')


def select_report(number):
    st.session_state['workspace'] = 'Investigate'
    st.session_state['issue_input'] = str(number)


def open_target(key):
    value = st.session_state[key].strip()
    repo = repository_target(value)
    issue_repo = issue_repository(value)
    if not (repo or issue_repo):
        if key == 'repository_entry':
            st.session_state['entry_error'] = 'Enter owner/name, a GitHub repository URL, or a GitHub issue URL.'
        return
    st.session_state.pop('entry_error', None)
    st.session_state['repo_input'] = repo or issue_repo
    st.session_state['fetch_sample'] = not (issue_repo and key == 'issue_input' and st.session_state.get('offline_mode'))
    if issue_repo:
        select_report(parse_issue(value, issue_repo))
        st.session_state['run_issue'] = True
    else:
        st.session_state['workspace'] = 'Collection'
        st.session_state['issue_input'] = ''


def investigate_selected(number):
    select_report(number)
    st.session_state['run_issue'] = True


def select_demo():
    st.session_state['repo_input'] = 'redis/redis'
    st.session_state.pop('entry_error', None)
    select_report(16085)
    st.session_state['demo_requested'] = True


FIX_BADGES = {'fix_missing': ('Fix not in this version', 'amber'), 'fix_included': ('Fix already in this version', 'red'),
              'version_unknown': ('Version not identified', ''), 'no_fix_found': ('No fix found', ''),
              'error': ('Fix check unavailable', '')}
EVIDENCE_LABELS = {'maintainer_statement': 'Maintainer comment', 'release_notes': 'Release notes',
                   'merged_pr': 'Merged pull request'}


def render_fix_check(check, candidate, repository):
    label, tone = FIX_BADGES.get(check.get('verdict'), ('Fix check', ''))
    st.html(chips(badge('Fix check', 'plain'), badge(label, tone)))
    st.markdown(clean(check.get('message', ''), 600))
    evidence = check.get('evidence', [])
    if evidence or check.get('affected_version'):
        with st.expander(f'Fix check evidence for #{candidate["number"]}'):
            if check.get('affected_version'):
                st.markdown(f'**Version named in this report:** {clean(check["affected_version"])}')
                if check.get('affected_context'):
                    st.code(check['affected_context'], language=None, wrap_lines=True)
                if check.get('other_versions'):
                    st.caption('Other release versions mentioned: ' + ', '.join(map(clean, check['other_versions'])))
            for item in evidence:
                line = f'**{EVIDENCE_LABELS.get(item["kind"], item["kind"])}** · {clean(item.get("quote") or "", 300)}'
                if item.get('contained') is not None:
                    line += ' · ' + ('in' if item['contained'] else 'not in') + f' the history of {clean(check.get("affected_version") or "")}'
                st.markdown(line)
                if item.get('url'):
                    st.link_button('Source ↗', github_url(item['url'], 'https://github.com/' + repository))
            st.caption(check.get('notice') or 'Release and commit records show where a fix shipped, not that it worked.')


def render_matches(result):
    records = {s['number']: s['issue'] for s in result['histories']}
    for rank, candidate in enumerate(result['comparisons'], start=1):
        with st.container(border=True, key=f'card-match-{candidate["number"]}'):
            left, right = st.columns([5, 1])
            with left:
                label = 'Top match · ' if rank == 1 else ''
                st.caption(f'{label}#{candidate["number"]}  ·  Opened {candidate["created_at"][:10]}')
                st.markdown(f'#### {clean(candidate["title"])}')
            with right:
                st.link_button('Open GitHub ↗', github_url(candidate['url'], 'https://github.com/' + result['repository']))
            refs = candidate['explicit_references']
            selected_by = candidate.get('selected_by')
            st.html(chips(
                badge('Selected by ' + selected_by, 'blue' if selected_by == 'GitHub reference' else '') if selected_by else '',
                badge(f'{len(refs)} source reference' + ('' if len(refs) == 1 else 's'), 'plain'),
                badge('Discussion saved', 'green') if candidate['history_available'] else badge('Discussion not saved'),
                review_badge(candidate)))
            record = records.get(candidate['number'])
            if record:
                st.markdown(clean(record.get('body') or 'No description provided.', 450))
            else:
                st.caption('This report matched the search, but its discussion is not saved. Run with saved-only mode off to fetch it.')
            if refs or candidate['referenced_prs_merged_before_seed']:
                with st.expander(f'Inspect evidence for #{candidate["number"]}'):
                    for ref in refs:
                        st.markdown(f'- #{ref["from"]} → #{ref["to"]}: [View reference]({github_url(ref["source_url"], candidate["url"])})')
                    for pr in candidate['referenced_prs_merged_before_seed']:
                        st.markdown(f'- [PR #{pr["number"]}]({github_url(pr["url"], candidate["url"])}) merged {pr["merged_at"][:10]}. Fix effectiveness is unverified.')
                        if pr.get('mention_url'):
                            st.markdown(f'[Where the PR was mentioned]({github_url(pr["mention_url"], candidate["url"])})')
                    st.caption('References are observations, not independent confirmations of a shared cause.')
            # A fix for a report the review judged unrelated says nothing about this issue.
            if candidate.get('fix_check') and candidate.get('judge', {}).get('relationship') != 'unrelated':
                render_fix_check(candidate['fix_check'], candidate, result['repository'])
            if 'judge' in candidate:
                judgment = candidate['judge']
                st.write(judgment_summary(judgment))
                with st.expander(f'AI citations and missing evidence for #{candidate["number"]}'):
                    st.markdown(f'**Model reasoning** · {clean(judgment["rationale"], 1600)}')
                    owners = {'seed': f'#{result["seed"]} (this issue)', 'candidate': f'#{candidate["number"]}'}
                    for cite in judgment['citations']:
                        st.html(chips(badge(owners.get(cite.get('owner'), 'Source'), 'plain'),
                                      badge('Supports: ' + cite['supports'].replace('_', ' '), 'blue')))
                        st.markdown(f'> {clean(cite["quote"], 1500)}')
                        st.link_button('Citation source ↗', github_url(cite['url'], candidate['url']))
                    discarded = len(judgment.get('invalid_citations', []))
                    if discarded:
                        st.caption(f'{discarded} quotation{"s" if discarded > 1 else ""} did not match the sources '
                                   'and {} discarded before judging.'.format('were' if discarded > 1 else 'was'))
                    if judgment['validation_issues']:
                        st.markdown('**Why the label was held back**')
                        for text in judgment['validation_issues']:
                            st.markdown('- ' + clean(text, 1200))
                    if judgment['missing_evidence']:
                        st.markdown('**Evidence that would settle it**')
                        for text in judgment['missing_evidence']:
                            st.markdown('- ' + clean(text, 1200))
                    st.caption('Quotation checks do not verify the truth of a causal explanation.')
            elif 'judge_error' in candidate:
                st.warning('AI review stopped: ' + candidate['judge_error'])
            elif rank == 1:
                st.caption('Compare the symptoms, versions and any linked fixes.')
    if not result['comparisons']:
        st.info('No older matches were found in this collection. Collect more history or try another report.')


def render_timeline(result):
    events, undated = combined_events(result)
    left, right = st.columns(2)
    category = left.selectbox('Show timeline activity', ['All activity', *CATEGORY_COLORS])
    number = right.selectbox('Report history', [None] + [s['number'] for s in result['histories']],
                             format_func=lambda n: 'All reports' if n is None else f'#{n}')

    def visible(event):
        return ((number is None or number in event['reports'])
                and (category == 'All activity' or event_category(event) == category))

    selected = [e for e in events if visible(e)]
    undated = [e for e in undated if visible(e)]
    if selected:
        rows = [{'report': f'#{lane}', 'when': event['date'], 'label_time': short_date(event['date']),
                 'action': event_category(event),
                 'title': event['title'], 'source': event['url']}
                for event in selected for lane in event['reports'] if number is None or number == lane]
        seed = next(s['issue'] for s in result['histories'] if s['number'] == result['seed'])
        # Pick a label format for the span shown; a fixed hour format repeats "12 PM" across multi-day ranges.
        dates = [parse_date(r['when']) for r in rows] + [parse_date(seed['created_at'])]
        span = (max(dates) - min(dates)).days
        label_format = '%b %d, %H:%M' if span < 3 else '%b %d' if span < 300 else '%b %Y'
        axis = alt.Axis(labelOverlap=True, format=label_format, labelAngle=0, grid=True, gridColor='#eef0f3',
                        domainColor='#d3d7dd', tickColor='#d3d7dd', labelColor='#5b6370', titleColor='#5b6370',
                        labelFont='Inter', titleFont='Inter', titleFontWeight=500, labelPadding=6)
        present = [c for c in CATEGORY_COLORS if any(r['action'] == c for r in rows)]
        points = alt.Chart(pd.DataFrame(rows)).mark_point(
            size=120, filled=True, opacity=0.95, stroke='white', strokeWidth=1.5, cursor='pointer'
        ).encode(
            x=alt.X('when:T', title='Time (UTC)', scale=alt.Scale(type='utc'), axis=axis),
            y=alt.Y('report:N', title=None, sort=None,
                    axis=alt.Axis(labelFont='Inter', labelColor='#111418', labelFontWeight=600, domain=False, ticks=False,
                                  labelPadding=10, grid=True, gridColor='#eef0f3')),
            color=alt.Color('action:N', title=None, legend=alt.Legend(orient='top', direction='horizontal', symbolSize=110,
                            labelFont='Inter', labelColor='#5b6370', labelFontSize=12, columnPadding=16),
                            scale=alt.Scale(domain=present, range=[CATEGORY_COLORS[c] for c in present])),
            shape=alt.Shape('action:N', title=None, scale=alt.Scale(domain=present)),
            href='source:N', tooltip=[alt.Tooltip('report:N', title='History'), alt.Tooltip('action:N', title='Activity'),
                alt.Tooltip('label_time:N', title='Time'), alt.Tooltip('title:N', title='Event')])
        opening = alt.Chart(pd.DataFrame([{'opened': seed['created_at'], 'label': f'#{result["seed"]} opened'}]))
        rule = opening.mark_rule(strokeDash=[4, 4], color='#8a919c').encode(x=alt.X('opened:T', scale=alt.Scale(type='utc')))
        note = opening.mark_text(align='left', dx=5, dy=-4, baseline='bottom', font='Inter', fontSize=11, color='#5b6370').encode(
            x=alt.X('opened:T', scale=alt.Scale(type='utc')), y=alt.value(0), text='label:N')
        chart = (rule + note + points).properties(
            height=120 + 52 * len({r['report'] for r in rows}), padding={'top': 8, 'left': 4, 'right': 8, 'bottom': 4}
        ).configure_view(stroke=None)
        with st.container(border=True, key='card-timeline'):
            st.altair_chart(chart, width='stretch', alt='GitHub events plotted by date and report history.')
            st.caption(f'Dashed line marks when issue #{result["seed"]} opened. Select a marker to open its GitHub source.')
    st.caption(f'{len(selected)} dated events · chronological order · duplicate observations combined')
    for event in selected:
        text = event.get('text') or ''
        excerpt = text[:420] + ('…' if len(text) > 420 else '')
        reports = ', '.join(f'#{n}' for n in event['reports'])
        category_name = event_category(event)
        st.html(f'''<div class="timeline-card {CATEGORY_CLASS.get(category_name, 'cat-other')}"><div class="timeline-body">
<div class="timeline-date"><span>{html.escape(short_date(event['date']))}</span><span class="sep">·</span><span>{html.escape(category_name)}</span><span class="sep">·</span><span>History of {html.escape(reports)}</span></div>
<div class="timeline-title">{html.escape(event['title'])}</div>
<div class="timeline-copy">{html.escape(excerpt)}</div>
<a href="{html.escape(github_url(event['url'], 'https://github.com/' + result['repository']), quote=True)}" target="_blank" rel="noopener noreferrer">Open source ↗</a></div></div>''')
    if not selected:
        st.info('No saved events of this type.')
    if undated:
        with st.expander(f'{len(undated)} events without a usable timestamp'):
            for event in undated:
                st.markdown(f'- {clean(event["title"])} · [Source]({event["url"]})')


def render_review(connection, result, model, api_key):
    candidates = result['comparisons']
    reviewed = sum('judge' in c for c in candidates)
    scope = review_scope(result, model)
    pending = len(scope[-1])
    if not candidates:
        st.info('No matching reports to compare. Collect more issues or choose another report.')
    elif api_key and pending:
        st.caption(f'Review issue #{result["seed"]} with {model}. Up to {pending} billable requests for the remaining comparisons.')
        if st.button('Run AI review', type='primary', key=f'review-{scope}'):
            with st.spinner('Sending issue evidence to OpenAI and checking citations…'):
                try:
                    result = review_saved(connection, result['repository'], result['seed'], model, api_key,
                                          expected_scope=scope)
                except ReviewConflict as error:
                    st.session_state['review_notice'] = str(error)
                    result = load_investigation(connection, result['repository'], result['seed'])
                st.session_state['result'] = result
            st.rerun()
    elif not api_key and pending:
        st.caption('AI review requires an OpenAI key on the server.')
    error = next((c['judge_error'] for c in candidates if c.get('judge_error')), None)
    if error:
        st.error(f'Review stopped after {reviewed} of {len(candidates)} comparisons. {error}')
    elif reviewed:
        st.success(f"{result['judge_model']} reviewed {reviewed} of {len(candidates)} matches.")


def render_result(connection, result, model, api_key, *, change_issue=None):
    seed = next(s['issue'] for s in result['histories'] if s['number'] == result['seed'])
    candidates = result['comparisons']
    saved = sum(c['history_available'] for c in candidates)
    query = urlencode({'repo': result['repository'], 'issue': result['seed']})
    issue_url = github_url(seed['html_url'], f'https://github.com/{result["repository"]}/issues/{result["seed"]}')
    status, tone = case_status(result)
    st.html(f'<div class="crumbs"><span>{html.escape(result["repository"])}</span><span class="sep">/</span>'
            f'<a href="{html.escape(issue_url, quote=True)}" target="_blank" rel="noopener noreferrer">Issue #{result["seed"]} ↗</a>'
            f'{badge(seed.get("state", "").capitalize(), "green" if seed.get("state") == "open" else "") if seed.get("state") else ""}</div>')
    st.header(seed['title'], anchor=False)
    st.html(f'<div class="finding {tone}"><div><div class="label">Finding</div>'
            f'<div class="chips">{badge(status, tone if tone != "muted" else "")}</div>'
            f'<p>{html.escape(case_conclusion(result))}</p></div></div>')
    st.html(f'<div class="stats">'
            f'<div class="stat"><div class="v">{result["eligible_older_reports"]:,}</div><div class="k">Older reports searched</div></div>'
            f'<div class="stat"><div class="v">{len(candidates)}</div><div class="k">Shortlisted matches</div></div>'
            f'<div class="stat"><div class="v">{saved}<small> / {len(candidates)}</small></div><div class="k">Histories saved</div></div>'
            f'</div>')
    if notice := st.session_state.pop('review_notice', None):
        st.warning(notice)
    with st.container(horizontal=True, gap='small', key='case-actions'):
        if change_issue:
            with st.popover('Change issue', key=f'change-issue-{query}-{result["created_at"]}'):
                change_issue()
        else:
            st.link_button('Change issue', '/')
        with st.popover('AI review'):
            render_review(connection, result, model, api_key)
        histories = {h['number'] for h in result['histories']}
        if any(c['number'] in histories and 'fix_check' not in c for c in result['comparisons']):
            if st.button('Check fixes', help='Check whether each earlier fix reached the version named in this report. '
                                             'Reads GitHub releases, tags and maintainer comments.'):
                try:
                    with st.spinner('Reading releases, tags and maintainer comments…'):
                        st.session_state['result'] = refresh_fix_checks(
                            connection, result['repository'], result['seed'], os.environ.get('GITHUB_TOKEN'))
                except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
                    st.session_state['review_notice'] = f'Fix check failed: {error}'
                st.rerun()
        with st.popover('Share & export'):
            st.markdown(f'[Open saved investigation](?{query})')
            st.download_button('Download investigation', render_investigation(result),
                               file_name=f'infrascope-{result["repository"].replace("/", "-")}-{result["seed"]}.md',
                               mime='text/markdown')
    if change_issue and st.session_state.get('last_error'):
        st.error(st.session_state['last_error'])
    matches, timeline, discussion, coverage = st.tabs(
        ['Matching reports', 'Evidence timeline', 'Discussion', 'Coverage & limits'],
        default='Discussion' if st.query_params.get('view') == 'discussion' else 'Matching reports',
        key=f'report-tabs-{result["repository"]}-{result["seed"]}')
    with matches:
        render_matches(result)
    with timeline:
        render_timeline(result)
    with discussion:
        render_discussion(connection, result, query)
    with coverage:
        st.caption(f'Investigation generated {short_date(result["created_at"])}')
        st.markdown('**Search terms**')
        st.code(result['query'] or 'No usable keyword terms.', language=None, wrap_lines=True)
        if result.get('discovery'):
            st.markdown('**GitHub search for older reports**')
            st.write(discovery_summary(result['discovery']))
        for warning in result.get('reference_lookup_warnings', []):
            st.warning(warning)
        st.caption('Only older reports are candidates. Current text and later discussion make this a retrospective investigation.')
        for snapshot in result['histories']:
            c = snapshot['coverage']
            with st.container(border=True, key=f'card-cov-{snapshot["number"]}'):
                st.markdown(f'**#{snapshot["number"]}** · Collected {short_date(snapshot["collected_at"])}')
                st.write(f'{len(snapshot["comments"])} comments · {len(snapshot["events"])} timeline records · {len(snapshot["linked"])} expanded references')
                yes_no = lambda value: 'Yes' if value else 'No'
                st.caption(f'More comment pages: {yes_no(c["comments_truncated"])} · More timeline pages: {yes_no(c["timeline_truncated"])} · References not expanded: {c["links_not_expanded"]}')
                for warning in snapshot['warnings']:
                    st.warning(warning)
        for failure in result['failures']:
            st.warning(f'#{failure["number"]}: {failure["error"]}')
        st.info('A link, a closed issue, or a merged pull request does not establish an effective fix. Missing evidence does not establish that a bug never occurred.')


def issue_form(connection, repo, use_ai, model, api_key):
    st.session_state.setdefault('issue_input', '')
    with st.form('investigation_form'):
        left, right = st.columns([3, 1])
        with left:
            issue = st.text_input('GitHub repository, issue URL, or issue number', key='issue_input', placeholder='https://github.com/owner/repo')
        with right:
            count = st.number_input('Candidate reports', min_value=1, max_value=10, value=2, step=1)
        saved_only = st.checkbox('Use saved evidence only', value=False, disabled=use_ai, key='offline_mode',
                                 help='No GitHub requests. Turn off to fetch missing discussions; AI review requires a connection.')
        with st.expander('Collection options'):
            refresh = st.checkbox('Refresh existing GitHub snapshots', disabled=saved_only and not use_ai)
            pages = st.number_input('Maximum pages per endpoint', min_value=1, max_value=5, value=1)
            links = st.number_input('Maximum linked records per report', min_value=1, max_value=10, value=3)
            discover = st.checkbox('Search GitHub for older related reports', value=True,
                                   help='Search GitHub by keyword and look up missing references from this report. '
                                        'The linked-record limit caps additional reference lookups.')
        submitted = st.form_submit_button('Continue →', type='primary', width='content', on_click=open_target, args=('issue_input',))
    example = st.session_state.pop('demo_requested', False)
    selected = st.session_state.pop('run_issue', False)
    if submitted or example or selected:
        try:
            if example:
                load_demo(connection)
            number = 16085 if example else parse_issue(issue, repo)
            if use_ai and not example and not model.strip():
                raise ValueError('Enter an OpenAI model in the sidebar before enabling AI review.')
            # Reopening the example keeps an earlier AI review instead of retracing over it.
            saved_example = None
            if example:
                try:
                    saved_example = load_investigation(connection, 'redis/redis', 16085)
                except ValueError:
                    pass
                if saved_example and not any('judge' in c for c in saved_example['comparisons']):
                    saved_example = None
            with st.spinner('Finding older reports and assembling evidence…'):
                result = saved_example or trace_report(connection, repo, number, int(count), int(pages), int(links),
                                      os.environ.get('GITHUB_TOKEN'), True if example else saved_only and not use_ai,
                                      False if example else refresh, None if example or not use_ai else model.strip(),
                                      judge_api_key=api_key if use_ai and not example else None,
                                      discover=discover and not example)
            st.session_state['result'] = result
            st.session_state['last_error'] = None
            st.rerun()
        except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
            st.session_state['last_error'] = str(error)


def investigate(connection, repo, use_ai, model, api_key):
    result = st.session_state.get('result')
    if result:
        render_result(connection, result, model, api_key,
                      change_issue=lambda: issue_form(connection, repo, use_ai, model, api_key))
    else:
        st.caption(repo)
        st.header('Investigate an issue', anchor=False)
        issue_form(connection, repo, use_ai, model, api_key)
        if error := st.session_state.get('last_error'):
            st.error(error)


def search(connection, repo):
    st.header('Search issues', anchor=False)
    st.caption('Search stored titles and descriptions to choose an issue to investigate.')
    with st.form('search_form'):
        query = st.text_input('Search reports', placeholder='Search words from an issue', key='search_query')
        limit = st.slider('Maximum results', 5, 30, 10, step=5)
        submitted = st.form_submit_button('Search collection', type='primary')
    if submitted:
        try:
            st.session_state['search_rows'] = [dict(r) for r in search_issues(connection, repo, query, limit)]
            st.session_state['searched_for'] = query
            st.session_state['search_error'] = None
        except (ValueError, RuntimeError, sqlite3.Error) as error:
            st.session_state['search_error'] = str(error)
            st.session_state.pop('search_rows', None)
    if st.session_state.get('search_error'):
        st.error(st.session_state['search_error'])
    if 'search_rows' in st.session_state:
        rows = st.session_state['search_rows']
        st.caption(f'{len(rows)} results for “{st.session_state["searched_for"]}” · ranked by keyword relevance, not causal confidence')
        if not rows:
            st.info('No matches in the stored collection. Try fewer words or collect more reports.')
        for row in rows:
            with st.container(border=True, key=f'card-search-{row["number"]}'):
                st.html(chips(badge(f'#{row["number"]}', 'plain'),
                              badge(row['state'].capitalize(), 'green' if row['state'] == 'open' else ''),
                              badge('Opened ' + row['created_at'][:10], 'plain')))
                st.markdown('#### ' + clean(row['title']))
                st.markdown(clean(row['excerpt'], 600))
                left, right = st.columns([1, 4])
                left.button('Investigate', key=f'choose_{row["number"]}', type='primary', on_click=investigate_selected, args=(row['number'],))
                right.link_button('Open GitHub ↗', github_url(row['url'], 'https://github.com/' + repo))


def show_commit_review(repo, report):
    commits = report['commits']
    st.header('What changed in this repository?', anchor=False)
    st.caption(f"Reviewed file changes in {len(commits)} of {report['sample']} sampled commits on the default branch.")
    if report['error']:
        st.warning(report['error'])
    if not commits:
        if not report['sample']:
            st.info('GitHub returned no commits on the default branch.')
        return

    paths, signals = findings(commits)
    for signal, matches in signals:
        if len(matches) < 2:
            continue
        files = {path for c in matches for path, f in c['files'].items() if signal in f['signals']}
        with st.container(border=True, key=f'card-signal-{abs(hash(signal))}'):
            st.subheader(signal)
            st.write(f'{len(matches)} commits changed lines with related identifiers across {len(files)} files.')
            newest = matches[0]
            oldest = matches[-1]
            for label, change in [('Earlier', oldest), ('Latest', newest)]:
                st.markdown(f"{label} · [{change['sha'][:7]}](https://github.com/{repo}/commit/{change['sha']}) · {clean(change['title'])}")
            with st.expander('Compare changes · ' + signal):
                for c in matches:
                    st.markdown(f"[{c['sha'][:7]}](https://github.com/{repo}/commit/{c['sha']}) · {clean(c['title'])}")
                    for path, f in c['files'].items():
                        if signal in f['signals']:
                            st.text(path)
                            for side, label in [('-', 'Removed lines'), ('+', 'Added lines')]:
                                words = f['signals'][signal][side]
                                if words:
                                    st.caption(label + ' mentioned ' + ', '.join(clean(w) for w in words))
    if paths:
        st.subheader('Files to inspect')
        st.caption('Files are ordered by how many sampled commits changed them.')
        lookup = dict(paths)
        path = st.selectbox('File history', list(lookup), format_func=lambda p: f'{p} ({len(lookup[p])} commits)',
                            key='file_history_' + repo)
        matches = lookup[path]
        together = sorted(set.intersection(*(set(c['files']) for c in matches)) - {path}) if len(matches) >= 2 else []
        if together:
            st.write(f'Changed alongside this file in all {len(matches)} commits: ' + ', '.join(clean(p) for p in together[:5]))
        for c in matches:
            change = c['files'][path]
            st.markdown(f"[{c['sha'][:7]}](https://github.com/{repo}/commit/{c['sha']}) · {clean(c['title'])}")
            st.caption(f"{change['add']} lines added · {change['remove']} removed")
    st.caption('Counts use the first 100 files per commit. Patterns use the changed lines GitHub supplied. A shared file or identifier alone cannot establish that a bug returned.')


def collection(connection, repo):
    stats = collection_stats(connection, repo)
    if stats['reports']:
        st.header('Issue collection', anchor=False)
        st.caption('Choose an issue to compare it with earlier reports in this repository.')
        a, b = st.columns(2)
        a.metric('Stored reports', f'{stats["reports"]:,}')
        b.metric('Saved discussions', stats['histories'])
        issues = connection.execute(
            'SELECT number, title FROM issues WHERE repository=? ORDER BY created_at DESC, number DESC LIMIT 20',
            (repo,)).fetchall()
        titles = {row['number']: row['title'] for row in issues}
        chosen = st.selectbox('Recently collected issues', list(titles),
                              format_func=lambda n: f'#{n} · {titles[n]}', key=f'recent_{repo}')
        st.button('Investigate this issue', on_click=investigate_selected, args=(chosen,))
    elif 'commit_review' in st.session_state:
        show_commit_review(repo, st.session_state['commit_review'])
    else:
        st.info('Open the repository to load its recent issues and commit evidence.')
    if stats['years']:
        st.subheader('Reports by year opened')
        # A static Altair chart: no wheel zoom capturing page scroll, and a zero-based axis.
        years = alt.Chart(pd.DataFrame(stats['years'])).mark_bar(
            color='#111418', cornerRadiusTopLeft=4, cornerRadiusTopRight=4
        ).encode(
            x=alt.X('Year:O', title=None, axis=alt.Axis(labelAngle=0, labelColor='#5b6370', labelFont='Inter',
                                                        domainColor='#d3d7dd', ticks=False, labelOverlap=True)),
            y=alt.Y('Reports:Q', title='Reports', scale=alt.Scale(domainMin=0, nice=True),
                    axis=alt.Axis(labelColor='#5b6370', titleColor='#5b6370', labelFont='Inter', titleFont='Inter',
                                  titleFontWeight=500, gridColor='#eef0f3', domain=False, ticks=False, tickCount=5)),
            tooltip=[alt.Tooltip('Year:O'), alt.Tooltip('Reports:Q', format=',')]
        ).properties(height=280).configure_view(stroke=None)
        with st.container(border=True, key='card-years'):
            st.altair_chart(years, width='stretch', alt='Number of stored reports by the year they were opened.')
        st.caption(f'From {stats["first"][:10]} to {stats["last"][:10]}. This is a bounded sample, not the complete repository history.')
    with st.expander('Collect additional issues'):
        with st.form('collect_form'):
            pages = st.number_input('GitHub pages to collect', min_value=1, max_value=5, value=1)
            label = st.text_input('Filter by GitHub label (optional)')
            oldest = st.checkbox('Start with the oldest reports')
            submit = st.form_submit_button('Collect from GitHub', type='primary')
            st.caption('Up to 100 records per page before pull requests are excluded. Requires a connection.')
        if submit:
            try:
                with st.spinner('Collecting reports from GitHub…'):
                    records = fetch_issues(repo, pages, os.environ.get('GITHUB_TOKEN'), label.strip() or None, oldest)
                    processed = save_issues(connection, repo, records)
                st.session_state['collection_notice'] = f'Collected {processed} issues from GitHub.'
                st.rerun()
            except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
                st.error(str(error))


def repository_form(*, show_example=False):
    with st.form('open_repo', border=show_example):
        st.text_input('GitHub repository or issue', key='repository_entry',
                      placeholder='https://github.com/owner/repository/issues/123')
        with st.container(horizontal=True, gap='small'):
            st.form_submit_button('Open in InfraScope', type='primary', on_click=open_target, args=('repository_entry',))
            if show_example:
                st.form_submit_button('Try an example', on_click=select_demo)
    if error := st.session_state.get('entry_error'):
        st.error(error)


def main():
    if st.query_params.get('view') == 'blind-review':
        from blind_review_ui import show_review
        show_review()
        return
    database = os.environ.get('INFRASCOPE_DB', str(ROOT / 'data/infrascope.sqlite3'))
    try:
        openai_settings = st.secrets.get('openai', {})
    except FileNotFoundError:
        openai_settings = {}
    api_key = (os.environ.get('OPENAI_API_KEY') or openai_settings.get('api_key', '')).strip()
    model = os.environ.get('OPENAI_MODEL') or openai_settings.get('model') or 'gpt-4.1'
    with st.sidebar:
        st.markdown('[Independent review](?view=blind-review)')
        st.subheader('AI review')
        if not api_key:
            st.session_state['enable_ai'] = False
        use_ai = st.checkbox('Classify and rerank with AI', key='enable_ai', disabled=not bool(api_key))
        if api_key:
            st.caption(f'Uses {model}. Check this box to include AI when you submit an issue. For an open investigation, click Run AI review in the report. Requests are billed to the app owner.')
        else:
            st.caption('The app owner has not configured AI review on this server.')
    try:
        if 'issue' in st.query_params:
            saved_repo = repository_target(st.query_params.get('repo', ''))
            if not saved_repo:
                raise ValueError('A saved investigation link needs a GitHub repository.')
            number = parse_issue(st.query_params['issue'], saved_repo)
            with closing(connect_database(database)) as connection:
                result = load_investigation(connection, saved_repo, number)
                render_result(connection, result, model, api_key)
            return
        repo = st.session_state.get('repo_input')
        if not repo:
            st.html('<section class="hero"><span class="eyebrow"><i></i>Issue history, with sources</span>'
                    '<h1>Has this bug happened before?</h1>'
                    '<p>Paste a GitHub issue. InfraScope finds older reports, the discussions and fixes linked '
                    'to them, and lays the evidence out on one sourced timeline.</p></section>')
            with st.container(key='landing-form'):
                repository_form(show_example=True)
            st.html('<div class="steps">'
                    '<div class="step"><b>1</b><h5>Collect</h5><p>Recent issues, comments and linked pull requests '
                    'are saved locally from GitHub.</p></div>'
                    '<div class="step"><b>2</b><h5>Match</h5><p>Older issues the report links to come first, then keyword '
                    'matches. Each result says why it was picked.</p></div>'
                    '<div class="step"><b>3</b><h5>Review</h5><p>Inspect the timeline, discuss with your team, and optionally '
                    'ask AI to classify matches with cited quotes.</p></div></div>'
                    '<p class="fineprint">Matches are leads, not conclusions. A link or a merged pull request does not prove '
                    'a shared cause or an effective fix.</p>')
            return
        page = st.radio('Workspace', ['Investigate', 'Search reports', 'Collection'],
                        key='workspace', horizontal=True, width='stretch', label_visibility='collapsed')
        if page != 'Investigate':
            owner, name = map(html.escape, repo.split('/'))
            st.html(f'<header class="repo-header"><h1 class="repo-path">'
                    f'<a href="https://github.com/{owner}">{owner}</a> <span>/</span> '
                    f'<a href="https://github.com/{owner}/{name}">{name}</a></h1></header>')
            with st.popover('Change repository'):
                repository_form()
        db = Path(database).expanduser().resolve()
        scope = (str(db), repo)
        with closing(connect_database(db)) as connection:
            if st.session_state.get('scope') != scope:
                for key in ('result', 'search_rows', 'searched_for', 'last_error', 'search_error', 'commit_review', 'collection_notice', 'search_query'):
                    st.session_state.pop(key, None)
                st.session_state['scope'] = scope
                st.session_state['result'] = latest_saved(connection, repo)
            if st.session_state.pop('fetch_sample', False):
                st.session_state.pop('commit_review', None)
                st.session_state.pop('collection_notice', None)
                try:
                    with st.spinner('Loading recent issues from GitHub…'):
                        token = os.environ.get('GITHUB_TOKEN')
                        issues = starting_issues(repo, token)
                        save_issues(connection, repo, issues)
                        st.session_state['collection_notice'] = f'Loaded {len(issues)} recent issues from GitHub.'
                        if not issues and page == 'Collection' and not collection_stats(connection, repo)['reports']:
                            with st.spinner('Comparing changed files across recent commits…'):
                                st.session_state['commit_review'] = review(connection, repo, token)
                except (RuntimeError, ValueError, OSError) as error:
                    st.error(str(error))
            if page == 'Collection' and st.session_state.get('collection_notice'):
                st.caption(st.session_state['collection_notice'])
            if page == 'Investigate':
                investigate(connection, repo, use_ai, model, api_key)
            elif page == 'Search reports':
                search(connection, repo)
            else:
                collection(connection, repo)
    except (ValueError, OSError, sqlite3.Error) as error:
        st.error(str(error))


main()
