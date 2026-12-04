from contextlib import contextmanager
from threading import RLock

from issue.dispatch import require_lane
from service import open_store, write


# Serializes cite/peer-basis/emit/close handling inside one lane process so the
# cross-lane handshake never observes half-applied local state.
LANE_LOCK = RLock()


def open_lane_store(path, lane, *, initialize=False):
    require_lane(lane)
    return open_store(path, f'lane:{lane}', initialize=initialize)


def init_lane_store(db):
    with lane_write(db):
        db.execute('''CREATE TABLE IF NOT EXISTS installations (
            round_id TEXT PRIMARY KEY,
            manifest_json TEXT NOT NULL,
            completed_position INTEGER NOT NULL CHECK (completed_position >= 0)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS first_receipts (
            round_id TEXT NOT NULL REFERENCES installations(round_id),
            lane TEXT NOT NULL,
            dispatch_id TEXT NOT NULL,
            actual_sequence INTEGER NOT NULL CHECK (actual_sequence >= 1),
            receipt_json TEXT NOT NULL,
            PRIMARY KEY (round_id, lane, dispatch_id),
            UNIQUE (round_id, lane, actual_sequence)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS lane_closes (
            round_id TEXT PRIMARY KEY REFERENCES installations(round_id),
            close_json TEXT NOT NULL
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS close_requests (
            close_id TEXT PRIMARY KEY,
            round_id TEXT NOT NULL REFERENCES lane_closes(round_id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS body_commitments (
            round_id TEXT NOT NULL,
            lane TEXT NOT NULL,
            dispatch_id TEXT NOT NULL,
            basis_lane TEXT NOT NULL,
            basis_dispatch_id TEXT NOT NULL,
            basis_kind TEXT NOT NULL CHECK (basis_kind IN ('receipt', 'promise')),
            PRIMARY KEY (round_id, lane, dispatch_id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS cite_requests (
            request_id TEXT PRIMARY KEY,
            round_id TEXT NOT NULL,
            lane TEXT NOT NULL,
            dispatch_id TEXT NOT NULL
        )''')


@contextmanager
def lane_write(db):
    with write(db):
        yield db
