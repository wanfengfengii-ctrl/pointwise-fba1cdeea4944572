from dataclasses import dataclass

from intake.receipts import QuestionReceipt, find_question_receipt, match_question_retry
from intake.rounds import get_round
from issue.host_store import host_write
from service import Rejected, text


@dataclass(frozen=True)
class Question:
    round_id: str
    question_id: str
    sequence: int
    text: str


def init_questions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS questions (
        round_id TEXT NOT NULL REFERENCES rounds(round_id),
        question_id TEXT NOT NULL,
        sequence INTEGER NOT NULL CHECK (sequence >= 1),
        text TEXT NOT NULL,
        PRIMARY KEY (round_id, question_id),
        UNIQUE (round_id, sequence)
    )''')


def submit(db, round_id, question_id, body):
    text(question_id)
    text(body)
    with host_write(db):
        current = get_round(db, round_id)
        original = find_question_receipt(db, round_id, question_id)
        if original is not None:
            return match_question_retry(original, body)
        if not current.accepting:
            raise Rejected('intake_cutoff')
        sequence = db.execute('''SELECT COALESCE(MAX(sequence), 0) + 1
            FROM questions WHERE round_id = ?''', (round_id,)).fetchone()[0]
        db.execute('INSERT INTO questions VALUES (?, ?, ?, ?)', (round_id, question_id, sequence, body))
        return QuestionReceipt(round_id, question_id, sequence, body)


def get_question(db, round_id, question_id):
    row = db.execute('''SELECT round_id, question_id, sequence, text FROM questions
        WHERE round_id = ? AND question_id = ?''', (round_id, question_id)).fetchone()
    return Question(**dict(row)) if row is not None else None


def list_accepted_questions(db, round_id):
    get_round(db, round_id)
    rows = db.execute('''SELECT round_id, question_id, sequence, text FROM questions
        WHERE round_id = ? ORDER BY sequence''', (round_id,))
    return tuple(Question(**dict(row)) for row in rows)
