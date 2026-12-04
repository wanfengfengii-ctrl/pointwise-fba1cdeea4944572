from service import pack
from tests.transport import LectureCase


class TestPreparation(LectureCase):
    def test_group_order(self):
        manifests = self.prepare()
        expected = {lane: [['A', ['P', 'R']], ['B', ['Q']]] for lane in ('hall', 'waiting')}
        actual = {}
        downstream = {}
        for lane, manifest in manifests.items():
            actual[lane] = [[item['answer_id'], item['question_ids']] for item in manifest['dispatches']]
            self.assertEqual([item['position'] for item in manifest['dispatches']], [1, 2])
            self.install(lane, manifest)
            first = self.emit(lane, manifest['dispatches'][0])
            downstream[lane] = [first['sequence'], first['text'], first['question_ids']]
        self.assertEqual(actual, expected)
        downstream_expected = {lane: [1, '九点开放', ['P', 'R']] for lane in ('hall', 'waiting')}
        self.assertEqual(downstream, downstream_expected)
        self.assertNotEqual(manifests['hall']['dispatches'][0]['dispatch_id'],
                            manifests['waiting']['dispatches'][0]['dispatch_id'])
        print('POINTWISE_SCENARIO ' + pack({
            'case_id': 'v1',
            'input': {'accepted': ['P', 'Q', 'R'], 'confirmed': [['B', ['Q']], ['A', ['R', 'P']]]},
            'expected': expected,
            'actual': actual,
            'downstream_expected': downstream_expected,
            'downstream_actual': downstream,
            'code_paths': ['editor/groups.py', 'editor/ordering.py', 'issue/history.py',
                           'issue/dispatch.py', 'display/emission.py'],
            'oracle': '按受理序 P=1、Q=2、R=3 手算，A 最早为 1，B 最早为 2。两路实际首发应分别占序 1 并带 P/R。',
        }))

    def test_original_question_receipt(self):
        first = self.submit('P', '几点开放？')
        self.assertEqual(first, {'round_id': 'S', 'question_id': 'P', 'sequence': 1, 'text': '几点开放？'})
        self.assertEqual(self.submit('P', '几点开放？'), first)
        self.assert_host_rejected('/submit', 409, 'question_conflict', question_id='P', text='在哪里集合？')
        self.assertEqual(self.host_call('/questions'), {'questions': [first]})
        self.host_call('/open', round_id='other')
        other = self.submit('P', '另一场的问题', round_id='other')
        self.assertEqual((other['round_id'], other['sequence'], other['text']), ('other', 1, '另一场的问题'))

    def test_confirmation_overlap(self):
        self.submit('P')
        first = self.confirm('A', ['P'])
        self.assert_host_rejected('/confirm', 409, 'member_claimed', answer_id='B', question_ids=['P'], text='冲突答复')
        self.assertEqual(self.confirm('A', ['P']), first)
        self.assert_host_rejected('/confirm', 409, 'answer_conflict', answer_id='A', question_ids=['P'], text='改写正文')
        self.host_call('/cutoff')
        manifests = self.host_call('/publish', signing_id='sign')['manifests']
        for manifest in manifests.values():
            self.assertEqual([(item['answer_id'], item['question_ids']) for item in manifest['dispatches']], [('A', ['P'])])

    def test_publish_gate(self):
        self.submit('P')
        self.assert_host_rejected('/publish', 409, 'round_open', signing_id='sign')
        self.host_call('/cutoff')
        publication = self.host_call('/publish', signing_id='sign')
        self.assertEqual(publication['version'], 1)
        self.assertEqual({lane: manifest['dispatches'] for lane, manifest in publication['manifests'].items()},
                         {'hall': [], 'waiting': []})

    def test_stable_publication(self):
        self.submit('P')
        self.submit('Q')
        self.confirm('A', ['P'])
        self.host_call('/cutoff')
        original = self.host_call('/publish', signing_id='first')
        late = self.confirm('B', ['Q'])
        self.assertEqual(late['question_ids'], ['Q'])
        self.host.restart()
        self.assertEqual(self.confirm('B', ['Q']), late)
        self.assertEqual(self.host_call('/publish', signing_id='first'), original)
        self.assertEqual(self.host_call('/publish', signing_id='second'), original)
        self.host_call('/open', round_id='another')
        self.host_call('/cutoff', round_id='another')
        self.assert_host_rejected('/publish', 409, 'signing_conflict', signing_id='first', round_id='another')
        self.assertEqual(self.host_call('/publish', signing_id='first'), original)
        self.assertEqual([item['answer_id'] for item in original['manifests']['hall']['dispatches']], ['A'])

    def test_cutoff_replay(self):
        self.assert_host_rejected('/submit', 400, 'invalid_input', question_id='blank', text='  ')
        first = self.submit('P')
        cutoff = self.host_call('/cutoff')
        self.assertFalse(cutoff['accepting'])
        self.assertEqual(self.host_call('/cutoff'), cutoff)
        self.assertEqual(self.host_call('/open'), cutoff)
        self.assertEqual(self.submit('P'), first)
        self.assert_host_rejected('/submit', 409, 'question_conflict', question_id='P', text='更换正文')
        self.assert_host_rejected('/submit', 409, 'intake_cutoff', question_id='Q', text='新问题')
        self.assert_host_rejected('/cutoff', 404, 'round_not_found', round_id='missing')
        self.assertEqual(self.host_call('/questions'), {'questions': [first]})

    def test_reopen_initialization(self):
        first = self.submit('P', '原纸单')
        self.host.restart()
        self.assertTrue(self.host_call('/open')['accepting'])
        self.assertEqual(self.submit('P', '原纸单'), first)
        second = self.submit('Q', '新纸单')
        self.assertEqual(second['sequence'], 2)
        self.assertEqual(self.host_call('/questions')['questions'], [first, second])

    def test_atomic_group(self):
        self.submit('P')
        self.submit('Q')
        self.confirm('B', ['Q'])
        self.assert_host_rejected('/confirm', 409, 'member_claimed', answer_id='A', question_ids=['P', 'Q'], text='非法混组')
        self.confirm('C', ['P'], 'P 的正式答复')
        self.host_call('/cutoff')
        publication = self.host_call('/publish', signing_id='sign')
        expected = [('C', ['P']), ('B', ['Q'])]
        for manifest in publication['manifests'].values():
            self.assertEqual([(item['answer_id'], item['question_ids']) for item in manifest['dispatches']], expected)

    def test_valid_members(self):
        self.host_call('/open', round_id='other')
        self.submit('OTHER', round_id='other')
        self.submit('P')
        self.submit('Q')
        cases = [([], 'empty_group'), (['P', 'OTHER'], 'unknown_member'),
                 (['missing'], 'unknown_member'), (['P', 'P'], 'duplicate_member')]
        for members, code in cases:
            with self.subTest(members=members):
                self.assert_host_rejected('/confirm', 400, code, answer_id='A', question_ids=members, text='答复')
        original = self.confirm('A', ['Q', 'P'])
        self.assertEqual(original['question_ids'], ['P', 'Q'])
        self.assertEqual(self.confirm('A', ['P', 'Q']), original)
