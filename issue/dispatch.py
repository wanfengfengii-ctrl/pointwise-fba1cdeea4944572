from dataclasses import dataclass

from service import Rejected, pack


LANES = ('hall', 'waiting')


@dataclass(frozen=True)
class LaneDispatch:
    dispatch_id: str
    position: int
    answer_id: str
    text: str
    question_ids: tuple[str, ...]


def require_lane(lane):
    if lane not in LANES:
        raise Rejected('wrong_lane', 400)
    return lane


def make_dispatch_id(round_id, version, lane, position):
    return pack([round_id, version, lane, position])


def derive_lane_dispatches(snapshot, lane):
    require_lane(lane)
    return tuple(
        LaneDispatch(
            dispatch_id=make_dispatch_id(snapshot.round_id, snapshot.version, lane, item.position),
            position=item.position,
            answer_id=item.answer_id,
            text=item.text,
            question_ids=item.question_ids,
        )
        for item in snapshot.items
    )
