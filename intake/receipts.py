from dataclasses import dataclass

from service import Rejected


@dataclass(frozen=True)
class QuestionReceipt:
    round_id: str
    question_id: str
    sequence: int
    text: str


def find_question_receipt(db, round_id, question_id):
    row = db.execute('''SELECT sequence, text FROM questions
        WHERE round_id = ? AND question_id = ?''', (round_id, question_id)).fetchone()
    if row is None:
        return None
    return QuestionReceipt(round_id, question_id, row['sequence'], row['text'])


def match_question_retry(original, body):
    if original.text != body:
        raise Rejected('question_conflict')
    return original
