"""A session-private annotation workspace for the frozen, blind review packet."""

import copy
import json

import streamlit as st

from judge import LABELS
from review_tasks import compare_human, compare_blind_predictions
from ui_data import ROOT


def pairs(packet):
    return [(case, pair) for case in packet['cases'] for pair in case['pairs']]


def restore(template, draft):
    """Restore annotations only if the reports, pair order and blind packet still match."""
    checked = copy.deepcopy(template)
    source = pairs(draft)
    target = pairs(checked)
    if len(source) != len(target):
        raise ValueError('The draft has a different set of pairs.')
    for (case, pair), (other, saved) in zip(target, source):
        label, reason, reviewer = saved['relationship'], saved['reason'], other['reviewer']
        if (label not in (*LABELS, 'unreviewed') or not isinstance(reason, str)
                or not isinstance(reviewer, str)
                or (label != 'unreviewed' and not (reason.strip() and reviewer.strip()))):
            raise ValueError('Each completed pair needs a label, reason, and reviewer.')
        pair.update(relationship=label, reason=reason)
        case['reviewer'] = reviewer
    if draft != checked:
        raise ValueError('This file does not match the original blind packet.')
    return checked


def show_review():
    template = json.loads((ROOT / 'evaluation/human-review-20.json').read_text())
    state = st.session_state
    if 'blind_packet' not in state:
        state.blind_packet = template
    packet = state.blind_packet
    items = pairs(packet)
    complete = sum(p['relationship'] != 'unreviewed' for _, p in items)
    st.markdown('[Back to InfraScope](/)')
    st.title('Independent issue review')
    st.caption('Read both frozen reports and record your own judgment. The existing annotations are hidden until you finish.')
    st.progress(complete / len(items), text=f'{complete} of {len(items)} pairs reviewed')
    if complete == len(items) and st.button('Compare my completed review', type='primary'):
        state.blind_reveal = True
    if state.get('blind_reveal'):
        reference = json.loads((ROOT / 'evaluation/redis-pairs.json').read_text())
        scores = compare_human(reference, packet)
        st.header('Agreement with the AI-assisted annotations')
        st.metric('Exact agreement', f"{scores['exact_agreement_with_ai']:.0%}")
        st.caption('These are the original development annotations. The 20 selected pairs are a stratified sample. Agreement alone cannot establish model accuracy.')
        st.table(scores['confusion'])
        by_pair = {(c['seed'], p['candidate']): p for c, p in pairs(reference)}
        for case, pair in items:
            ref = by_pair[case['seed'], pair['candidate']]
            if ref['relationship'] != pair['relationship']:
                with st.expander(f"#{case['seed']} and #{pair['candidate']}"):
                    st.write(f"Reviewer · {pair['relationship']}")
                    st.text(pair['reason'])
                    st.write(f"Reference · {ref['relationship']}")
                    st.text(ref['reason'])
        st.header('Compare a model run')
        st.caption('Upload predictions generated from these same frozen reports. Unscored pairs are excluded from the agreement denominator.')
        run_file = st.file_uploader('Model predictions JSON', type=['json'], max_upload_size=8)
        if run_file:
            try:
                run = json.loads(run_file.getvalue())
                rows = compare_blind_predictions(template, packet, run)
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                st.error('Use a judge-pairs run generated from human-review-20.json with report text only.')
            else:
                matched = sum(row['model'] == row['human'] for row in rows)
                if rows:
                    st.metric('Model–reviewer agreement', f'{matched} / {len(rows)}')
                    st.caption(f"{run.get('model', 'Unspecified model')} · {len(rows)} of {len(items)} pairs scored. Inspect the reasoning for each disagreement below.")
                    st.table([{k: row[k] for k in ('pair', 'human', 'model')} for row in rows])
                    for row in rows:
                        if row['human'] != row['model']:
                            with st.expander('Compare reasoning · ' + row['pair']):
                                st.text(row['human_reason'])
                                st.text(row['model_reason'])
                else:
                    st.info('This run has no completed predictions for the 20 reviewed pairs.')
    else:
        with st.expander('Resume from a downloaded draft'):
            upload = st.file_uploader('Review JSON', type=['json'], max_upload_size=2)
            if st.button('Restore draft') and upload:
                try:
                    restored = restore(template, json.loads(upload.getvalue()))
                except (ValueError, TypeError, KeyError, IndexError):
                    st.error('Choose a valid draft exported from this review packet.')
                else:
                    state.blind_packet = restored
                    for key in list(state):
                        if key.startswith('annotation_'):
                            del state[key]
                    st.rerun()
        idx = st.selectbox('Report pair', range(len(items)), format_func=lambda i:
                           f"{i+1} · #{items[i][0]['seed']} and #{items[i][1]['candidate']}")
        case, pair = items[idx]
        records = {r['number']: r for r in packet['records']}
        for column, heading, number in zip(st.columns(2), ['Newer report','Earlier report'], [case['seed'],pair['candidate']]):
            report = records[number]
            with column:
                st.caption(f"{heading} · #{number} · {report['created_at'][:10]}")
                st.text(report['title'])
                with st.container(height=300):
                    st.text(report.get('body') or 'No report description.')
        with st.expander('How to choose a relationship'):
            st.write('Use shared symptoms for matching behavior, same cause for a supported common mechanism, and recurrence when the same fault returns after an effective fix. Choose unrelated for a different fault or uncertain when the evidence is insufficient.')
        with st.form(f'annotation_form_{idx}'):
            name = st.text_input('Reviewer name', value=case['reviewer'] or state.get('blind_name', ''))
            label = st.selectbox('Relationship', LABELS,
                                 index=LABELS.index(pair['relationship']) if pair['relationship'] in LABELS else None,
                                 format_func=lambda x: x.replace('_',' '), key=f'annotation_label_{idx}')
            reason = st.text_area('What in the reports supports your choice?', value=pair['reason'], key=f'annotation_reason_{idx}')
            if st.form_submit_button('Save judgment'):
                if not name.strip() or not label or not reason.strip():
                    st.error('Enter your name, select a relationship, and explain your judgment.')
                elif case['reviewer'] and name.strip() != case['reviewer']:
                    st.error('Use the same reviewer for both pairs in this case.')
                else:
                    pair.update(relationship=label, reason=reason.strip())
                    case['reviewer'] = state.blind_name = name.strip()
                    st.rerun()
    st.download_button('Download review JSON', json.dumps(packet, ensure_ascii=False, indent=2),
                       file_name='my-independent-review.json', mime='application/json')
    st.caption('Download your draft before closing the tab to resume later.')
