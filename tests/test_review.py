from copy import deepcopy

from tests.transport import LectureCase


class TestReview(LectureCase):
    def test_missing_lane(self):
        manifests = self.prepare()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        self.emit('hall', manifests['hall']['dispatches'][0])
        self.emit('waiting', manifests['waiting']['dispatches'][0])
        hall = self.close_lane('hall')
        waiting = self.close_lane('waiting')
        self.assertIsNone(self.host_call('/read', folio_id='missing')['folio'])
        self.assertEqual(self.reconcile(hall), {'status': 'pending', 'missing_lanes': ['waiting'], 'folio': None})
        self.assertIsNone(self.host_call('/read', folio_id='folio')['folio'])
        self.host.restart()
        self.assertEqual(self.reconcile()['missing_lanes'], ['waiting'])
        result = self.reconcile(waiting)
        self.assertEqual(result['status'], 'sealed')
        self.assertEqual(result['missing_lanes'], [])
        self.assertEqual(result['folio']['closes'], {'hall': hall, 'waiting': waiting})
        self.assertEqual(result['folio']['coverage']['round_unanswered'], ['Q'])

    def test_prefix_evidence(self):
        manifests = self.prepare()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        self.emit('hall', manifests['hall']['dispatches'][0])
        for dispatch in manifests['waiting']['dispatches']:
            self.emit('waiting', dispatch)
        hall = self.close_lane('hall')
        waiting = self.close_lane('waiting')
        self.assertEqual(self.reconcile(hall)['missing_lanes'], ['waiting'])
        truncated = deepcopy(waiting)
        del truncated['receipts'][0]
        reordered = deepcopy(waiting)
        reordered['receipts'].reverse()
        wrong_version = {**waiting, 'version': 2}
        wrong_round = {**waiting, 'round_id': 'another'}
        wrong_lane = {**waiting, 'lane': 'hall'}
        wrong_text = deepcopy(waiting)
        wrong_text['receipts'][0]['text'] = '不符的文字'
        for invalid in (truncated, reordered, wrong_version, wrong_round, wrong_lane, wrong_text):
            with self.subTest(invalid=invalid):
                self.assert_host_rejected('/reconcile', 400, 'invalid_evidence', folio_id='folio', closes=[invalid])
                self.assertEqual(self.reconcile()['missing_lanes'], ['waiting'])
        self.assert_host_rejected('/reconcile', 400, 'invalid_evidence', folio_id='other', closes=[hall, truncated])
        self.assertEqual(self.reconcile(folio_id='other')['missing_lanes'], ['hall', 'waiting'])
        result = self.reconcile(waiting)
        firsts = result['folio']['closes']['waiting']['receipts']
        self.assertEqual([(first['sequence'], first['answer_id']) for first in firsts], [(1, 'A'), (2, 'B')])

    def test_stable_folio(self):
        manifests = self.prepare()
        for lane, manifest in manifests.items():
            self.install(lane, manifest)
        self.emit('hall', manifests['hall']['dispatches'][0])
        hall = self.close_lane('hall', 'first-close')
        self.lanes['hall'].restart()
        self.assertEqual(self.close_lane('hall', 'first-close'), hall)
        self.assertEqual(self.close_lane('hall', 'second-close'), hall)
        waiting = self.close_lane('waiting')
        sealed = self.reconcile(hall, waiting)
        for lane in self.lanes.values():
            lane.stop()
        self.host.restart()
        self.assertEqual(self.host_call('/read', folio_id='folio')['folio'], sealed['folio'])
        self.assertEqual(self.reconcile(waiting, hall), sealed)
        conflict = {**hall, 'close_id': 'different-first-close'}
        self.assert_host_rejected('/reconcile', 409, 'evidence_conflict', folio_id='folio', closes=[conflict])
        self.assertEqual(self.host_call('/read', folio_id='folio')['folio'], sealed['folio'])

    def test_issued_is_not_displayed(self):
        manifests = self.prepare()
        closes = []
        for lane, manifest in manifests.items():
            self.assertEqual([item['answer_id'] for item in manifest['dispatches']], ['A', 'B'])
            self.install(lane, manifest)
            first = self.emit(lane, manifest['dispatches'][0])
            closed = self.close_lane(lane)
            self.assertEqual(closed['receipts'], [first])
            closes.append(closed)
        frozen = self.reconcile(*closes)['folio']
        self.assertEqual(frozen['coverage'], {
            'lanes': {lane: {'answered': ['P', 'R'], 'unanswered': ['Q']} for lane in manifests},
            'round_unanswered': ['Q'],
        })
        self.host.restart()
        self.assertEqual(self.host_call('/read', folio_id='folio')['folio'], frozen)

    def test_asymmetric_coverage(self):
        manifests = self.prepare(include_unconfirmed=True)
        for lane, manifest in manifests.items():
            self.install(lane, manifest)
            self.emit(lane, manifest['dispatches'][0])
        self.emit('waiting', manifests['waiting']['dispatches'][1])
        frozen = self.reconcile(self.close_lane('hall'), self.close_lane('waiting'))['folio']
        self.assertEqual(frozen['coverage'], {
            'lanes': {
                'hall': {'answered': ['P', 'R'], 'unanswered': ['Q', 'U']},
                'waiting': {'answered': ['P', 'Q', 'R'], 'unanswered': ['U']},
            },
            'round_unanswered': ['U'],
        })
        self.assertEqual([item['answer_id'] for item in frozen['closes']['waiting']['receipts']], ['A', 'B'])

    def test_empty_round(self):
        self.host_call('/cutoff')
        manifests = self.host_call('/publish', signing_id='sign')['manifests']
        closes = []
        for lane, manifest in manifests.items():
            self.assertEqual(manifest['dispatches'], [])
            self.install(lane, manifest)
            closed = self.close_lane(lane)
            self.assertEqual((closed['cutoff'], closed['receipts']), (0, []))
            closes.append(closed)
        frozen = self.reconcile(*closes)['folio']
        self.assertEqual(frozen['coverage'], {
            'lanes': {lane: {'answered': [], 'unanswered': []} for lane in manifests},
            'round_unanswered': [],
        })
        self.assertEqual(self.host_call('/read', folio_id='folio')['folio'], frozen)

    def test_closed_first_emission(self):
        manifest = self.prepare()['hall']
        self.install('hall', manifest)
        a, b = manifest['dispatches']
        first = self.emit('hall', a)
        close = self.close_lane('hall')
        hall = self.lanes['hall'].restart()
        self.assert_rejected(hall, '/emit', self.emit_body('hall', b), 409, 'lane_closed')
        self.assertIsNone(self.lookup('hall', b))
        self.assertEqual(self.emit('hall', a), first)
        self.assertEqual(self.lookup('hall', a), first)
        self.assertEqual(self.close_lane('hall'), close)
        self.assertEqual(close['receipts'], [first])
