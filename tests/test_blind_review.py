import copy
import json
import unittest
from pathlib import Path

from judge import build_packet, fingerprint
from review_tasks import compare_blind_predictions

try:
    from streamlit.testing.v1 import AppTest
    from blind_review_ui import restore
except ImportError:
    AppTest = None


ROOT = Path(__file__).resolve().parents[1]


class PredictionComparisonTests(unittest.TestCase):
    def test_partial_prediction_must_match_the_reviewers_input(self):
        template = json.loads((ROOT / 'evaluation/human-review-20.json').read_text())
        reviewed = copy.deepcopy(template)
        for case in reviewed['cases']:
            case['reviewer'] = 'test reviewer'
            for pair in case['pairs']:
                pair.update(relationship='uncertain', reason='Test fixture only')
        seed = reviewed['cases'][0]['seed']
        other = reviewed['cases'][0]['pairs'][0]['candidate']
        records = {r['number']: r for r in template['records']}
        packet = build_packet(template['repository'], records[seed], records[other])
        prediction = {'seed': seed, 'candidate': other, 'packet': packet, 'judgment': {
            'relationship': 'unrelated', 'rationale': 'Test fixture only', 'packet_sha256': fingerprint(packet)}}
        run = {'kind': 'pair_judge_run', 'version': 1, 'dry_run': False,
               'dataset_sha256': fingerprint(template), 'predictions': [prediction]}
        rows = compare_blind_predictions(template, reviewed, run)
        self.assertEqual([(r['human'], r['model']) for r in rows], [('uncertain', 'unrelated')])
        run['predictions'].append(prediction)
        with self.assertRaises(ValueError):
            compare_blind_predictions(template, reviewed, run)
        run['predictions'].pop()
        packet['sources'][0]['text'] += 'Extra evidence'
        prediction['judgment']['packet_sha256'] = fingerprint(packet)
        with self.assertRaises(ValueError):
            compare_blind_predictions(template, reviewed, run)


@unittest.skipIf(AppTest is None, 'Install UI dependencies')
class BlindReviewTests(unittest.TestCase):
    def test_save_resume_and_reveal_boundary(self):
        app = AppTest.from_file(str(ROOT / 'streamlit_app.py'))
        app.query_params['view'] = 'blind-review'
        app.run()
        self.assertFalse(app.exception)
        self.assertFalse(any('Compare my completed review' == b.label for b in app.button))
        self.assertIsNone(app.selectbox(key='annotation_label_0').value)
        next(b for b in app.button if b.label == 'Save judgment').click().run()
        self.assertTrue(app.error)
        app.text_input[0].set_value('test reviewer')
        app.selectbox(key='annotation_label_0').set_value('uncertain')
        app.text_area(key='annotation_reason_0').set_value('Synthetic test reason')
        next(b for b in app.button if b.label == 'Save judgment').click().run()
        self.assertFalse(app.exception)
        template = json.loads((ROOT / 'evaluation/human-review-20.json').read_text())
        draft = copy.deepcopy(app.session_state['blind_packet'])
        self.assertEqual(restore(template, draft), draft)
        self.assertEqual(draft['cases'][0]['pairs'][0]['relationship'], 'uncertain')
        self.assertFalse(any('Compare my completed review' == b.label for b in app.button))
        draft['records'][0]['body'] += 'modified'
        with self.assertRaises(ValueError):
            restore(template, draft)
