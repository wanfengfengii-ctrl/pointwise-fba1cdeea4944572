from dataclasses import dataclass

from editor.answers import list_confirmed_answers
from editor.groups import get_answer_members


@dataclass(frozen=True)
class OrderedAnswer:
    answer_id: str
    text: str
    question_ids: tuple[str, ...]
    earliest_sequence: int


def order_confirmed_answers(db, round_id):
    candidates = []
    for answer in list_confirmed_answers(db, round_id):
        members = get_answer_members(db, round_id, answer.answer_id)
        candidates.append(OrderedAnswer(
            answer_id=answer.answer_id,
            text=answer.text,
            question_ids=tuple(question_id for question_id, _ in members),
            earliest_sequence=members[0][1],
        ))
    return tuple(sorted(candidates, key=lambda answer: answer.earliest_sequence))
