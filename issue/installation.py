from dataclasses import asdict, dataclass

from issue.dispatch import LaneDispatch, derive_lane_dispatches, make_dispatch_id, require_lane
from issue.playlists import ReferenceConfig
from service import Rejected, array, fields, integer, text, texts


@dataclass(frozen=True)
class LaneManifest:
    round_id: str
    version: int
    lane: str
    dispatches: tuple[LaneDispatch, ...]
    reference: ReferenceConfig | None = None


def build_lane_manifest(snapshot, lane):
    return LaneManifest(snapshot.round_id, snapshot.version, lane,
                        derive_lane_dispatches(snapshot, lane), snapshot.reference)


def encode_lane_manifest(manifest):
    payload = {
        'round_id': manifest.round_id,
        'version': manifest.version,
        'lane': manifest.lane,
        'dispatches': [asdict(item) for item in manifest.dispatches],
    }
    if manifest.reference is not None:
        payload['reference'] = asdict(manifest.reference)
    return payload


def decode_lane_manifest(payload):
    if not isinstance(payload, dict):
        raise Rejected('invalid_manifest', 400)
    allowed = {'round_id', 'version', 'lane', 'dispatches', 'reference'}
    if not payload.keys() <= allowed or not {'round_id', 'version', 'lane', 'dispatches'} <= payload.keys():
        raise Rejected('invalid_manifest', 400)
    round_id = text(payload['round_id'])
    version = integer(payload['version'], 1)
    lane = require_lane(text(payload['lane']))
    reference = None
    if 'reference' in payload:
        fields(payload['reference'], 'answer_id', 'text')
        reference = ReferenceConfig(text(payload['reference']['answer_id']),
                                    text(payload['reference']['text']))
    dispatches = []
    seen_answers = set()
    seen_questions = set()
    referenced = False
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
        if reference is not None and answer_id == reference.answer_id:
            referenced = True
        seen_answers.add(answer_id)
        seen_questions.update(question_ids)
        dispatches.append(LaneDispatch(dispatch_id, position, answer_id, text(item['text']), question_ids))
    if reference is not None and not referenced:
        raise Rejected('invalid_manifest', 400)
    return LaneManifest(round_id, version, lane, tuple(dispatches), reference)
