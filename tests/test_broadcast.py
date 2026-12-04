from copy import deepcopy

from tests.transport import HeldPost, LectureCase, ReplyLost, drop_reply


class TestBroadcast(LectureCase):
    def test_lane_identity(self):
        manifests = self.prepare()
        waiting = self.start_lane('waiting')
        self.assert_rejected(waiting, '/install', self.lane_body('waiting', manifest=manifests['hall']), 400, 'wrong_lane')
        self.install('waiting', manifests['waiting'])
        foreign = manifests['hall']['dispatches'][0]
        local = manifests['waiting']['dispatches'][0]
        self.assert_rejected(waiting, '/emit', self.emit_body('waiting', foreign), 409, 'wrong_dispatch')
        self.assertIsNone(self.lookup('waiting', foreign))
        self.assertIsNone(self.lookup('waiting', local))
        first = self.emit('waiting', local)
        self.assertEqual((first['lane'], first['sequence'], first['dispatch_id']), ('waiting', 1, local['dispatch_id']))
        self.assert_rejected(waiting, '/receipt', self.emit_body('hall', foreign), 400, 'wrong_lane')

    def test_install_idempotence(self):
        manifest = self.prepare()['hall']
        hall = self.start_lane('hall')
        wrong_round = self.lane_body('hall', manifest=manifest, round_id='other')
        self.assert_rejected(hall, '/install', wrong_round, 400, 'wrong_round')
        forged = deepcopy(manifest)
        forged['dispatches'][0]['position'] = 2
        self.assert_rejected(hall, '/install', self.lane_body('hall', manifest=forged), 400, 'invalid_manifest')
        original = self.install('hall', manifest)
        self.assertEqual(original['start_position'], 1)
        first = self.emit('hall', manifest['dispatches'][0])
        hall.restart()
        self.assertEqual(self.install('hall', manifest), original)
        changed = deepcopy(manifest)
        changed['dispatches'][0]['text'] = '另一份固定清单'
        self.assert_rejected(hall, '/install', self.lane_body('hall', manifest=changed), 409, 'installation_conflict')
        self.assertEqual(self.lookup('hall', manifest['dispatches'][0]), first)
        self.assertEqual(self.emit('hall', manifest['dispatches'][1])['sequence'], 2)

    def test_receipt_after_lost_reply(self):
        manifest = self.prepare()['hall']
        self.install('hall', manifest)
        hall = self.lanes['hall']
        first_item, second_item = manifest['dispatches']
        with self.assertRaises(ReplyLost):
            drop_reply(hall, '/emit', self.emit_body('hall', first_item))
        hall.restart()
        first = self.lookup('hall', first_item)
        self.assertEqual(first, {
            'round_id': 'S', 'lane': 'hall', 'version': 1, 'dispatch_id': first_item['dispatch_id'],
            'sequence': 1, 'answer_id': 'A', 'text': '九点开放', 'question_ids': ['P', 'R'],
        })
        self.assertEqual(self.emit('hall', first_item), first)
        second = self.emit('hall', second_item)
        self.assertEqual((second['sequence'], second['answer_id'], second['text']), (2, 'B', '出口领取讲义'))
        self.assertEqual(self.close_lane('hall')['receipts'], [first, second])

    def test_replay_no_write(self):
        manifest = self.prepare()['hall']
        self.install('hall', manifest)
        a, b = manifest['dispatches']
        self.assertIsNone(self.lookup('hall', a))
        self.assertIsNone(self.lookup('hall', a))
        first = self.emit('hall', a)
        self.assertEqual(first['sequence'], 1)
        self.assertEqual(self.emit('hall', a), first)
        self.assertEqual(self.lookup('hall', a), first)
        self.assertIsNone(self.lookup('hall', b))
        close = self.close_lane('hall')
        self.assertEqual((close['cutoff'], close['receipts']), (1, [first]))

    def test_other_lane_offline(self):
        manifests = self.prepare()
        for lane, manifest in manifests.items():
            self.install(lane, manifest)
        hall_a, hall_b = manifests['hall']['dispatches']
        waiting_a, waiting_b = manifests['waiting']['dispatches']
        first = self.emit('hall', hall_a)
        self.lanes['hall'].stop()
        waiting_first = self.emit('waiting', waiting_a)
        waiting_second = self.emit('waiting', waiting_b)
        self.assertEqual([(item['sequence'], item['answer_id']) for item in (waiting_first, waiting_second)], [(1, 'A'), (2, 'B')])
        self.lanes['hall'].start()
        self.assertEqual(self.lookup('hall', hall_a), first)
        self.assertEqual(self.emit('hall', hall_b)['sequence'], 2)

    def test_first_order(self):
        manifests = self.prepare()
        self.install('hall', manifests['hall'])
        self.install('waiting', manifests['waiting'])
        self.lanes['hall'].stop()
        waiting = self.lanes['waiting']
        a, b = manifests['waiting']['dispatches']
        held_a = HeldPost(waiting, '/emit', self.emit_body('waiting', a))
        self.assert_rejected(waiting, '/emit', self.emit_body('waiting', b), 409, 'out_of_order')
        self.assertIsNone(self.lookup('waiting', a))
        self.assertIsNone(self.lookup('waiting', b))
        self.assertEqual((held_a.release()['sequence'], self.emit('waiting', b)['sequence']), (1, 2))

    def test_host_offline(self):
        manifests = self.prepare()
        for lane, manifest in manifests.items():
            self.install(lane, manifest)
        self.host.stop()
        for lane, manifest in manifests.items():
            with self.subTest(lane=lane):
                self.lanes[lane].restart()
                first = self.emit(lane, manifest['dispatches'][0])
                self.assertEqual((first['lane'], first['sequence'], first['answer_id']), (lane, 1, 'A'))
