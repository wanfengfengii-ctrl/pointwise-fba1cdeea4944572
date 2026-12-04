import json
from dataclasses import asdict, dataclass

from display.loading import get_installation
from display.receipts import EmissionReceipt, decode_emission_receipt, list_receipts
from display.store import lane_write
from issue.dispatch import require_lane
from service import Rejected, array, fields, integer, pack, text


@dataclass(frozen=True)
class CloseResult:
    round_id: str
    lane: str
    version: int
    close_id: str
    cutoff: int
    receipts: tuple[EmissionReceipt, ...]


def encode_close_result(result):
    return asdict(result)


def decode_close_result(payload):
    fields(payload, 'round_id', 'lane', 'version', 'close_id', 'cutoff', 'receipts')
    return CloseResult(
        round_id=text(payload['round_id']),
        lane=require_lane(text(payload['lane'])),
        version=integer(payload['version'], 1),
        close_id=text(payload['close_id']),
        cutoff=integer(payload['cutoff']),
        receipts=tuple(decode_emission_receipt(value) for value in array(payload['receipts'])),
    )


def get_close_snapshot(db, round_id):
    row = db.execute('SELECT close_json FROM lane_closes WHERE round_id = ?', (round_id,)).fetchone()
    if row is None:
        return None
    return decode_close_result(json.loads(row['close_json']))


def close(db, round_id, lane, close_id):
    with lane_write(db):
        request = db.execute('SELECT round_id FROM close_requests WHERE close_id = ?', (close_id,)).fetchone()
        if request is not None and request['round_id'] != round_id:
            raise Rejected('close_conflict')
        installation = get_installation(db, round_id)
        if installation is None:
            raise Rejected('not_installed', 404)
        if installation.manifest.lane != lane:
            raise Rejected('wrong_lane', 400)
        result = get_close_snapshot(db, round_id)
        if result is None:
            firsts = list_receipts(db, round_id, lane)
            cutoff = firsts[-1].sequence if firsts else 0
            result = CloseResult(round_id, lane, installation.manifest.version, close_id, cutoff, firsts)
            db.execute('INSERT INTO lane_closes VALUES (?, ?)', (round_id, pack(encode_close_result(result))))
        if request is None:
            db.execute('INSERT INTO close_requests VALUES (?, ?)', (close_id, round_id))
        return result
