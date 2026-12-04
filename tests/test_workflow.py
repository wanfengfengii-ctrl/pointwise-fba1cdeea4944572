import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from display.lane_http import serve_lane
from issue.host_http import serve_host
from samples.replay import load_sample, replay, running
from service import Rejected, request_json
from tests.transport import HeldPost, LectureCase, ReplyLost, drop_reply


class TestWorkflow(LectureCase):
    def test_full_shift_with_restarts(self):
        manifests = self.prepare(include_unconfirmed=True)
        for lane, manifest in manifests.items():
            self.install(lane, manifest)
        hall_a, hall_b = manifests['hall']['dispatches']
        waiting_a, waiting_b = manifests['waiting']['dispatches']
        held_waiting = HeldPost(self.lanes['waiting'], '/emit', self.emit_body('waiting', waiting_a))
        self.host.stop()
        with self.assertRaises(ReplyLost):
            drop_reply(self.lanes['hall'], '/emit', self.emit_body('hall', hall_a))
        self.lanes['hall'].restart()
        self.assertEqual(self.lookup('hall', hall_a)['text'], '九点开放')
        held_hall = HeldPost(self.lanes['hall'], '/emit', self.emit_body('hall', hall_b))
        self.assertEqual(held_waiting.release()['sequence'], 1)
        self.assertEqual(self.emit('waiting', waiting_b)['sequence'], 2)
        hall_close = self.close_lane('hall')
        with self.assertRaisesRegex(AssertionError, 'lane_closed'):
            held_hall.release()
        self.assertIsNone(self.lookup('hall', hall_b))
        waiting_close = self.close_lane('waiting')
        self.host.start()
        self.assertEqual(self.reconcile(hall_close)['missing_lanes'], ['waiting'])
        self.host.restart()
        sealed = self.reconcile(waiting_close)['folio']
        self.assertEqual(sealed['coverage']['round_unanswered'], ['U'])
        self.assertEqual(sealed['coverage']['lanes']['hall']['unanswered'], ['Q', 'U'])
        self.assertEqual(sealed['closes'], {'hall': hall_close, 'waiting': waiting_close})
        self.assertEqual(self.host_call('/read', folio_id='folio')['folio'], sealed)

    def test_lane_store_identity_and_close_number_binding(self):
        first_manifests = self.prepare()
        self.install('hall', first_manifests['hall'])
        self.close_lane('hall', 'first-close')
        self.lanes['hall'].stop()
        lane_path = self.directory / 'hall.sqlite3'
        with self.assertRaisesRegex(Rejected, 'wrong_store'):
            serve_lane(lane_path, 'waiting', self.round_id)
        with self.assertRaisesRegex(Rejected, 'wrong_store'):
            serve_host(lane_path)
        self.host_call('/open', round_id='another')
        self.host_call('/cutoff', round_id='another')
        another = self.host_call('/publish', round_id='another', signing_id='another-sign')['manifests']['hall']
        hall = self.start_service('display.lane_http', 'hall', '--lane', 'hall', '--round', 'another')
        scope = {'round_id': 'another', 'lane': 'hall'}
        hall.call('/install', **scope, manifest=another)
        self.assert_rejected(hall, '/close', {**scope, 'close_id': 'first-close'}, 409, 'close_conflict')
        closed = hall.call('/close', **scope, close_id='another-close')
        self.assertEqual((closed['round_id'], closed['close_id'], closed['cutoff']), ('another', 'another-close', 0))
        hall.stop()
        self.lanes['hall'].start()
        self.assertEqual(self.close_lane('hall', 'first-close')['round_id'], 'S')


class TestSampleReplay(unittest.TestCase):
    def test_old_round_replay_keeps_existing_records(self):
        sample = load_sample()
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            original, firsts = replay(directory)
            extra = {'round_id': 'extra', 'question_id': 'X', 'text': '场务另收的问题'}
            with running(serve_host(directory / 'host.sqlite3')) as port:
                status, _ = request_json(port, '/open', {'round_id': 'extra'})
                self.assertEqual(status, 200)
                status, accepted = request_json(port, '/submit', extra)
                self.assertEqual((status, accepted), (200, {**extra, 'sequence': 1}))
            self.assertEqual(replay(directory), (original, firsts))
            self.assertEqual(original['coverage']['round_unanswered'], ['U'])
            self.assertEqual(firsts['hall'], [[1, 'A', '周六上午九点开放。', ['P', 'R']]])
            with running(serve_host(directory / 'host.sqlite3')) as port:
                bad = {'round_id': sample['round_id'], 'question_id': 'P', 'text': '冲突的纸单正文'}
                self.assertEqual(request_json(port, '/submit', bad), (409, {'error': 'question_conflict'}))
                self.assertEqual(request_json(port, '/questions', {'round_id': 'extra'}), (200, {'questions': [accepted]}))
                key = {'round_id': sample['round_id'], 'folio_id': sample['folio_id']}
                self.assertEqual(request_json(port, '/read', key), (200, {'folio': original}))
