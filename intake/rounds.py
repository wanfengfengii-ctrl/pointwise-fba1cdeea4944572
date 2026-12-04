from dataclasses import dataclass

from issue.host_store import host_write
from service import Rejected, text


@dataclass(frozen=True)
class Round:
    round_id: str
    accepting: bool


def init_rounds(db):
    db.execute('''CREATE TABLE IF NOT EXISTS rounds (
        round_id TEXT PRIMARY KEY,
        accepting INTEGER NOT NULL CHECK (accepting IN (0, 1))
    )''')


def open_round(db, round_id):
    text(round_id)
    with host_write(db):
        db.execute('INSERT OR IGNORE INTO rounds VALUES (?, 1)', (round_id,))
        return get_round(db, round_id)


def get_round(db, round_id):
    row = db.execute('SELECT accepting FROM rounds WHERE round_id = ?', (round_id,)).fetchone()
    if row is None:
        raise Rejected('round_not_found', 404)
    return Round(round_id, bool(row['accepting']))
