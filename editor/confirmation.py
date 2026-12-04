from dataclasses import asdict

from editor.answers import ConfirmedAnswer, get_confirmed_answer, save_confirmed_answer
from editor.groups import claim_members, get_answer_members, resolve_members
from intake.rounds import get_round
from issue.host_store import host_write
from service import Rejected, text


def confirm(db, round_id, draft):
    text(draft.answer_id)
    text(draft.text)
    with host_write(db):
        get_round(db, round_id)
        members = resolve_members(db, round_id, draft.question_ids)
        question_ids = tuple(member.question_id for member in members)
        answer = get_confirmed_answer(db, round_id, draft.answer_id)
        if answer is None:
            answer = ConfirmedAnswer(round_id, draft.answer_id, draft.text)
            save_confirmed_answer(db, answer)
            claim_members(db, answer, members)
        else:
            original = tuple(question_id for question_id, _ in get_answer_members(db, round_id, draft.answer_id))
            if answer.text != draft.text or original != question_ids:
                raise Rejected('answer_conflict')
        return {**asdict(answer), 'question_ids': question_ids}
