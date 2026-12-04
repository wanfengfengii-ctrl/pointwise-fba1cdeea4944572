import json
from dataclasses import asdict, dataclass

from editor.ordering import order_confirmed_answers
from service import pack, text


@dataclass(frozen=True)
class PlaylistItem:
    position: int
    answer_id: str
    text: str
    question_ids: tuple[str, ...]


@dataclass(frozen=True)
class ReferenceConfig:
    answer_id: str
    text: str


@dataclass(frozen=True)
class PlaylistSnapshot:
    round_id: str
    version: int
    items: tuple[PlaylistItem, ...]
    reference: ReferenceConfig | None = None


def init_playlists(db):
    db.execute('''CREATE TABLE IF NOT EXISTS playlists (
        round_id TEXT PRIMARY KEY REFERENCES rounds(round_id),
        version INTEGER NOT NULL CHECK (version > 0),
        items_json TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS reference_configs (
        round_id TEXT PRIMARY KEY REFERENCES playlists(round_id),
        answer_id TEXT NOT NULL,
        reference_text TEXT NOT NULL
    )''')


def make_playlist_snapshot(db, round_id):
    items = tuple(
        PlaylistItem(position, answer.answer_id, answer.text, answer.question_ids)
        for position, answer in enumerate(order_confirmed_answers(db, round_id), start=1)
    )
    return PlaylistSnapshot(round_id, 1, items)


def save_playlist(db, snapshot):
    encoded = pack([asdict(item) for item in snapshot.items])
    db.execute('INSERT INTO playlists VALUES (?, ?, ?)', (snapshot.round_id, snapshot.version, encoded))
    if snapshot.reference is not None:
        db.execute('INSERT INTO reference_configs VALUES (?, ?, ?)',
                   (snapshot.round_id, snapshot.reference.answer_id, snapshot.reference.text))


def find_round_playlist(db, round_id):
    row = db.execute('SELECT version, items_json FROM playlists WHERE round_id = ?', (round_id,)).fetchone()
    if row is None:
        return None
    items = tuple(
        PlaylistItem(item['position'], item['answer_id'], item['text'], tuple(item['question_ids']))
        for item in json.loads(row['items_json'])
    )
    reference_row = db.execute('''SELECT answer_id, reference_text FROM reference_configs
        WHERE round_id = ?''', (round_id,)).fetchone()
    reference = None
    if reference_row is not None:
        reference = ReferenceConfig(text(reference_row['answer_id']), text(reference_row['reference_text']))
    return PlaylistSnapshot(round_id, row['version'], items, reference)
