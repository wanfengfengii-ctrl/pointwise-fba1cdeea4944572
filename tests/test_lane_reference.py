import threading
from concurrent.futures import ThreadPoolExecutor
from time import sleep

from service import request_json
from tests.transport import LectureCase


class ReferenceCase(LectureCase):
    reference_text = '请到另一厅看领取讲义的答复。'

    def prepare_reference(self, answer_id='A', members=('P', 'R')):
        for question_id in ('P', 'Q', 'R'):
            self.submit(question_id)
        self.confirm('B', ['Q'])
        self.confirm(answer_id, list(members))
        self.host_call('/cutoff')
        return self.host_call(
            '/publish', signing_id='sign',
            reference_answer_id=answer_id, reference_text=self.reference_text,
        )['manifests']

    def cite_body(self, lane, dispatch, request_id):
        return self.lane_body(lane, dispatch_id=dispatch['dispatch_id'], request_id=request_id)

    def cite(self, lane, dispatch, request_id):
        return self.lanes[lane].call('/cite', **self.cite_body(lane, dispatch, request_id))

    def await_cite(self, lane, dispatch, request_id, attempts=200):
        last = None
        for _ in range(attempts):
            status, response = self.lanes[lane].post('/cite',
                                                      self.cite_body(lane, dispatch, request_id))
            if status == 200:
                return response
            last = (status, response)
            if status != 202:
                break
            sleep(0.02)
        raise AssertionError(f'/cite did not settle: {last}')


class TestReferencePublishing(ReferenceCase):
    def test_field_pairing_and_freeze(self):
        for question_id in ('P', 'Q'):
            self.submit(question_id)
        self.confirm('A', ['P'])
        self.host_call('/cutoff')
        self.assert_host_rejected('/publish', 400, 'invalid_input',
                                  signing_id='sign', reference_answer_id='A')
        self.assert_host_rejected('/publish', 400, 'invalid_input',
                                  signing_id='sign', reference_text=self.reference_text)
        self.assert_host_rejected('/publish', 409, 'reference_answer_not_found',
                                  signing_id='sign', reference_answer_id='MISSING',
                                  reference_text=self.reference_text)
        first = self.host_call('/publish', signing_id='sign',
                               reference_answer_id='A', reference_text=self.reference_text)
        # Same signing with the same parameters replays the frozen edition.
        self.assertEqual(self.host_call('/publish', signing_id='sign',
                                        reference_answer_id='A',
                                        reference_text=self.reference_text), first)
        # Frozen configuration rejects changed parameters.
        self.assert_host_rejected('/publish', 409, 'reference_conflict',
                                  signing_id='sign', reference_answer_id='A',
                                  reference_text='换一句援引')
        # Another signing without reference fields retrieves the frozen edition.
        self.assertEqual(self.host_call('/publish', signing_id='second'), first)
        # Explicitly submitting another configuration stays rejected.
        self.assert_host_rejected('/publish', 409, 'reference_conflict',
                                  signing_id='third', reference_answer_id='A',
                                  reference_text='换一句援引')
        for manifest in first['manifests'].values():
            self.assertEqual(manifest['reference'],
                             {'answer_id': 'A', 'text': self.reference_text})

    def test_plain_round_rejects_late_reference(self):
        self.submit('P')
        self.confirm('A', ['P'])
        self.host_call('/cutoff')
        plain = self.host_call('/publish', signing_id='sign')
        self.assertNotIn('reference', plain['manifests']['hall'])
        self.assert_host_rejected('/publish', 409, 'reference_conflict',
                                  signing_id='sign', reference_answer_id='A',
                                  reference_text=self.reference_text)


class TestReferenceDisplay(ReferenceCase):
    def test_empty_peer_close_rejects_then_body(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a = manifests['hall']['dispatches'][0]
        waiting_a = manifests['waiting']['dispatches'][0]
        closed = self.close_lane('waiting')
        self.assertEqual(closed['cutoff'], 0)
        self.assert_rejected(self.lanes['hall'], '/cite',
                             self.cite_body('hall', hall_a, 'hall-cite'), 409, 'peer_closed')
        self.assertIsNone(self.lookup('hall', hall_a))
        first = self.emit('hall', hall_a)
        self.assertEqual((first['sequence'], first['display_kind'], first['text']),
                         (1, 'body', self.answers['A']))

    def test_cite_first_full_flow_and_replay(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a = manifests['hall']['dispatches'][0]
        waiting_a = manifests['waiting']['dispatches'][0]
        cited = self.cite('hall', hall_a, 'hall-cite')
        self.assertEqual(cited, {
            'round_id': self.round_id, 'lane': 'hall', 'version': 1,
            'dispatch_id': hall_a['dispatch_id'], 'sequence': 1, 'answer_id': 'A',
            'text': self.reference_text, 'question_ids': ['P', 'R'],
            'display_kind': 'reference',
            'reference_basis': {'lane': 'waiting', 'dispatch_id': waiting_a['dispatch_id'],
                                'kind': 'promise'},
        })
        # Same request id with the same parameters replays the first receipt.
        self.assertEqual(self.cite('hall', hall_a, 'hall-cite'), cited)
        self.assertEqual(self.lookup('hall', hall_a), cited)
        # Same request id with changed parameters is rejected.
        self.assert_rejected(self.lanes['hall'], '/cite',
                             self.cite_body('hall', waiting_a, 'hall-cite'),
                             409, 'request_conflict')
        # The body lane can neither close nor turn its commitment into a cite.
        status, _ = self.lanes['waiting'].post(
            '/close', self.lane_body('waiting', close_id='waiting-close'))
        self.assertEqual(status, 409)
        status, _ = self.lanes['waiting'].post(
            '/cite', self.cite_body('waiting', waiting_a, 'waiting-cite'))
        self.assertEqual(status, 409)
        body = self.emit('waiting', waiting_a)
        self.assertEqual((body['sequence'], body['display_kind'], body['text']),
                         (1, 'body', self.answers['A']))
        hall_close = self.close_lane('hall')
        waiting_close = self.close_lane('waiting')
        self.assertEqual(waiting_close['body_commitments'], [{
            'dispatch_id': waiting_a['dispatch_id'], 'basis_lane': 'hall',
            'basis_dispatch_id': hall_a['dispatch_id'], 'basis_kind': 'promise',
        }])
        sealed = self.reconcile(hall_close, waiting_close)['folio']
        self.assertEqual(sealed['coverage']['round_unanswered'], ['Q'])
        self.assertEqual(sealed['coverage']['lanes']['hall']['answered'], ['P', 'R'])
        self.assertEqual(self.host_call('/read', folio_id='folio')['folio'], sealed)

    def test_receipt_basis_after_peer_body_even_when_closed(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a = manifests['hall']['dispatches'][0]
        waiting_a = manifests['waiting']['dispatches'][0]
        body = self.emit('waiting', waiting_a)
        self.assertEqual(body['display_kind'], 'body')
        self.close_lane('waiting')
        cited = self.cite('hall', hall_a, 'hall-cite')
        self.assertEqual(cited['reference_basis'],
                         {'lane': 'waiting', 'dispatch_id': waiting_a['dispatch_id'],
                          'kind': 'receipt'})
        hall_close = self.close_lane('hall')
        # The body lane's close carries no commitment for a receipt basis.
        waiting_close = self.lanes['waiting'].call(
            '/close', **self.lane_body('waiting', close_id='waiting-close'))
        self.assertNotIn('body_commitments', waiting_close)
        sealed = self.reconcile(hall_close, waiting_close)['folio']
        self.assertEqual(sealed['coverage']['lanes']['waiting']['answered'], ['P', 'R'])

    def test_peer_offline_returns_pending_then_settles(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        hall_a = manifests['hall']['dispatches'][0]
        status, response = self.lanes['hall'].post(
            '/cite', self.cite_body('hall', hall_a, 'hall-cite'))
        self.assertEqual((status, response), (202, {'error': 'peer_unavailable'}))
        self.assertIsNone(self.lookup('hall', hall_a))
        self.install('waiting', manifests['waiting'])
        cited = self.await_cite('hall', hall_a, 'hall-cite')
        self.assertEqual(cited['display_kind'], 'reference')

    def test_cite_validation(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a, hall_b = manifests['hall']['dispatches']
        bad = self.lane_body('hall', dispatch_id=hall_a['dispatch_id'])
        self.assert_rejected(self.lanes['hall'], '/cite', bad, 400, 'invalid_input')
        # A non-referenceable answer cannot be cited.
        self.assert_rejected(self.lanes['hall'], '/cite',
                             self.cite_body('hall', hall_b, 'hall-cite-b'),
                             409, 'not_referenceable')
        # Unknown dispatch belongs to no installed playlist.
        self.assert_rejected(self.lanes['hall'], '/cite',
                             self.lane_body('hall', dispatch_id='nope', request_id='x'),
                             409, 'wrong_dispatch')

    def test_cite_without_installation_or_round_is_404(self):
        manifests = self.prepare_reference()
        fresh = self.start_service('display.lane_http', 'fresh-hall',
                                   '--lane', 'hall', '--round', 'never-installed')
        body = {'round_id': 'never-installed', 'lane': 'hall',
                'dispatch_id': 'whatever', 'request_id': 'r'}
        self.assert_rejected(fresh, '/cite', body, 404, 'not_installed')
        # A round the lane was not configured for is a 400 input error.
        other = {'round_id': self.round_id, 'lane': 'hall',
                 'dispatch_id': 'whatever', 'request_id': 'r'}
        self.assert_rejected(fresh, '/cite', other, 400, 'wrong_round')

    def test_plain_manifest_item_is_not_referenceable(self):
        # A round published without reference configuration keeps ordinary
        # emission behavior and refuses citation.
        for question_id in ('P',):
            self.submit(question_id)
        self.confirm('A', ['P'])
        self.host_call('/cutoff')
        manifests = self.host_call('/publish', signing_id='plain')['manifests']
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        dispatch = manifests['hall']['dispatches'][0]
        self.assert_rejected(self.lanes['hall'], '/cite',
                             self.cite_body('hall', dispatch, 'cite'),
                             409, 'not_referenceable')
        first = self.emit('hall', dispatch)
        self.assertNotIn('display_kind', first)

    def test_host_offline_then_lane_disconnect_and_restart(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a = manifests['hall']['dispatches'][0]
        waiting_a = manifests['waiting']['dispatches'][0]
        self.host.stop()
        cited = self.await_cite('hall', hall_a, 'hall-cite')
        self.assertEqual(cited['display_kind'], 'reference')
        # Disconnect the reference lane; the body lane still emits its body.
        self.lanes['hall'].stop()
        body = self.emit('waiting', waiting_a)
        self.assertEqual(body['display_kind'], 'body')
        waiting_close = self.close_lane('waiting')
        self.lanes['hall'].start()
        # Reopening with the original database keeps the first receipt and order.
        self.assertEqual(self.cite('hall', hall_a, 'hall-cite'), cited)
        hall_close = self.close_lane('hall')
        self.host.start()
        sealed = self.reconcile(hall_close, waiting_close)['folio']
        self.host.restart()
        self.assertEqual(self.host_call('/read', folio_id='folio')['folio'], sealed)

    def test_commitment_survives_restart_and_blocks_close_until_body(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a = manifests['hall']['dispatches'][0]
        waiting_a = manifests['waiting']['dispatches'][0]
        # Hall cites while the waiting lane has displayed nothing: it now
        # carries a persistent body commitment.
        self.cite('hall', hall_a, 'hall-cite')
        # Reopen the body lane from its original database; the commitment is
        # durable and still blocks closing.
        self.lanes['waiting'].restart()
        status, _ = self.lanes['waiting'].post(
            '/close', self.lane_body('waiting', close_id='waiting-close'))
        self.assertEqual(status, 409)
        # The original cite request still settles idempotently, then the body
        # lane may display its body and close.
        self.assertEqual(self.cite('hall', hall_a, 'hall-cite')['display_kind'], 'reference')
        self.assertEqual(self.emit('waiting', waiting_a)['display_kind'], 'body')
        hall_close = self.close_lane('hall')
        waiting_close = self.close_lane('waiting')
        sealed = self.reconcile(hall_close, waiting_close)['folio']
        self.assertEqual(sealed['coverage']['round_unanswered'], ['Q'])

    def test_concurrent_opposite_cites_elect_one_reference(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a = manifests['hall']['dispatches'][0]
        waiting_a = manifests['waiting']['dispatches'][0]
        outcomes = {}

        def attempt(lane, dispatch, request_id):
            for _ in range(300):
                status, response = self.lanes[lane].post(
                    '/cite', self.cite_body(lane, dispatch, request_id))
                if status == 200:
                    return ('reference', response)
                if status == 409:
                    return ('rejected', response)
                sleep(0.01)
            return ('timeout', None)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(attempt, 'hall', hall_a, 'hall-cite'),
                pool.submit(attempt, 'waiting', waiting_a, 'waiting-cite'),
            ]
            results = [future.result() for future in futures]
        outcomes = {lane: result for lane, result in zip(('hall', 'waiting'), results)}
        kinds = {lane: result[0] for lane, result in outcomes.items()}
        self.assertEqual(sorted(kinds.values()), ['reference', 'rejected'])
        winner = next(lane for lane, kind in kinds.items() if kind == 'reference')
        loser = 'waiting' if winner == 'hall' else 'hall'
        loser_dispatch = waiting_a if loser == 'waiting' else hall_a
        body = self.emit(loser, loser_dispatch)
        self.assertEqual(body['display_kind'], 'body')
        closes = [self.close_lane('hall'), self.close_lane('waiting')]
        sealed = self.reconcile(*closes)['folio']
        self.assertEqual(sealed['coverage']['round_unanswered'], ['Q'])

    def test_concurrent_identical_cites_collapse_to_one_receipt(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a = manifests['hall']['dispatches'][0]
        barrier = threading.Barrier(2)

        def go():
            barrier.wait()
            return self.await_cite('hall', hall_a, 'same-request')

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = [future.result() for future in [pool.submit(go), pool.submit(go)]]
        self.assertEqual(first, second)
        self.assertEqual(first['display_kind'], 'reference')


class TestReferenceReconciliation(ReferenceCase):
    def _reference_closes(self):
        manifests = self.prepare_reference()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        hall_a = manifests['hall']['dispatches'][0]
        waiting_a = manifests['waiting']['dispatches'][0]
        self.cite('hall', hall_a, 'hall-cite')
        self.emit('waiting', waiting_a)
        return self.close_lane('hall'), self.close_lane('waiting'), hall_a, waiting_a

    def test_tampered_basis_is_rejected_without_progress_change(self):
        hall_close, waiting_close, hall_a, waiting_a = self._reference_closes()
        tampered = {**hall_close}
        tampered['receipts'] = [
            {**hall_close['receipts'][0],
             'reference_basis': {'lane': 'waiting', 'dispatch_id': 'forged', 'kind': 'promise'}}
        ]
        self.assert_host_rejected('/reconcile', 400, 'invalid_evidence',
                                  folio_id='folio', closes=[tampered])
        self.assertEqual(self.host_call('/reconcile', folio_id='folio', closes=[])['missing_lanes'],
                         ['hall', 'waiting'])
        # Genuine pieces still seal the folio.
        sealed = self.reconcile(hall_close, waiting_close)['folio']
        self.assertEqual(sealed['closes'], {'hall': hall_close, 'waiting': waiting_close})

    def test_missing_peer_body_rejects_reference_credit(self):
        hall_close, waiting_close, hall_a, waiting_a = self._reference_closes()
        # Drop the waiting lane's actual body while keeping its promise
        # commitment: the reference basis can no longer be credited.
        tampered_waiting = {
            **waiting_close,
            'cutoff': 0,
            'receipts': [],
        }
        self.assert_host_rejected('/reconcile', 400, 'invalid_evidence',
                                  folio_id='folio', closes=[hall_close, tampered_waiting])
        # Genuine pieces still seal the folio.
        sealed = self.reconcile(hall_close, waiting_close)['folio']
        self.assertEqual(sealed['closes'], {'hall': hall_close, 'waiting': waiting_close})
