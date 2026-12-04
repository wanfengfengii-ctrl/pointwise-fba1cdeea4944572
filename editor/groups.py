from intake.questions import get_question
from service import Rejected, text


def init_groups(db):
    db.execute('''CREATE TABLE IF NOT EXISTS answer_members (
        round_id TEXT NOT NULL,
        answer_id TEXT NOT NULL,
        question_id TEXT NOT NULL,
        PRIMARY KEY (round_id, question_id),
        FOREIGN KEY (round_id, answer_id) REFERENCES answers (round_id, answer_id),
        FOREIGN KEY (round_id, question_id) REFERENCES questions (round_id, question_id)
    )''')
    db.execute('''CREATE INDEX IF NOT EXISTS members_by_answer
        ON answer_members (round_id, answer_id)''')


def resolve_members(db, round_id, question_ids):
    if not question_ids:
        raise Rejected('empty_group', 400)
    members = []
    seen = set()
    for question_id in question_ids:
        text(question_id)
        if question_id in seen:
            raise Rejected('duplicate_member', 400)
        seen.add(question_id)
        question = get_question(db, round_id, question_id)
        if question is None:
            raise Rejected('unknown_member', 400)
        members.append(question)
    return tuple(sorted(members, key=lambda question: question.sequence))


def claim_members(db, answer, members):
    for member in members:
        owner = db.execute('''SELECT answer_id FROM answer_members
            WHERE round_id = ? AND question_id = ?''', (answer.round_id, member.question_id)).fetchone()
        if owner is not None:
            raise Rejected('member_claimed')
        db.execute('INSERT INTO answer_members VALUES (?, ?, ?)',
                   (answer.round_id, answer.answer_id, member.question_id))


def get_answer_members(db, round_id, answer_id):
    rows = db.execute('''SELECT q.question_id, q.sequence FROM answer_members AS m
        JOIN questions AS q ON q.round_id = m.round_id AND q.question_id = m.question_id
        WHERE m.round_id = ? AND m.answer_id = ? ORDER BY q.sequence''', (round_id, answer_id))
    return tuple((row['question_id'], row['sequence']) for row in rows)
