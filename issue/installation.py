from dataclasses import asdict, dataclass

from issue.dispatch import LaneDispatch, derive_lane_dispatches, make_dispatch_id, require_lane
from service import Rejected, array, fields, integer, text, texts


@dataclass(frozen=True)
class LaneManifest:
    round_id: str
    version: int
    lane: str
    dispatches: tuple[LaneDispatch, ...]


def build_lane_manifest(snapshot, lane):
    return LaneManifest(snapshot.round_id, snapshot.version, lane, derive_lane_dispatches(snapshot, lane))


def encode_lane_manifest(manifest):
    return asdict(manifest)


def decode_lane_manifest(payload):
    fields(payload, 'round_id', 'version', 'lane', 'dispatches')
    round_id = text(payload['round_id'])
    version = integer(payload['version'], 1)
    lane = require_lane(text(payload['lane']))
    dispatches = []
    seen_answers = set()
    seen_questions = set()
    for position, item in enumerate(array(payload['dispatches']), start=1):
        fields(item, 'dispatch_id', 'position', 'answer_id', 'text', 'question_ids')
        dispatch_id = text(item['dispatch_id'])
        expected_id = make_dispatch_id(round_id, version, lane, position)
        if integer(item['position'], 1) != position or dispatch_id != expected_id:
            raise Rejected('invalid_manifest', 400)
        answer_id = text(item['answer_id'])
        question_ids = texts(item['question_ids'])
        if (answer_id in seen_answers or not question_ids or len(set(question_ids)) != len(question_ids)
                or seen_questions.intersection(question_ids)):
            raise Rejected('invalid_manifest', 400)
        seen_answers.add(answer_id)
        seen_questions.update(question_ids)
        dispatches.append(LaneDispatch(dispatch_id, position, answer_id, text(item['text']), question_ids))
    return LaneManifest(round_id, version, lane, tuple(dispatches))
