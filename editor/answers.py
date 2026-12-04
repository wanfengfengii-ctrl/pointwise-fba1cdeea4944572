from dataclasses import dataclass


@dataclass(frozen=True)
class AnswerDraft:
    answer_id: str
    question_ids: tuple[str, ...]
    text: str


@dataclass(frozen=True)
class ConfirmedAnswer:
    round_id: str
    answer_id: str
    text: str


def init_answers(db):
    db.execute('''CREATE TABLE IF NOT EXISTS answers (
        round_id TEXT NOT NULL REFERENCES rounds(round_id),
        answer_id TEXT NOT NULL,
        text TEXT NOT NULL,
        PRIMARY KEY (round_id, answer_id)
    )''')


def get_confirmed_answer(db, round_id, answer_id):
    row = db.execute('''SELECT round_id, answer_id, text FROM answers
        WHERE round_id = ? AND answer_id = ?''', (round_id, answer_id)).fetchone()
    return ConfirmedAnswer(**dict(row)) if row is not None else None


def save_confirmed_answer(db, answer):
    db.execute('INSERT INTO answers VALUES (?, ?, ?)', (answer.round_id, answer.answer_id, answer.text))


def list_confirmed_answers(db, round_id):
    rows = db.execute('SELECT round_id, answer_id, text FROM answers WHERE round_id = ?', (round_id,))
    return tuple(ConfirmedAnswer(**dict(row)) for row in rows)
