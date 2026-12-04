import json
from dataclasses import asdict, dataclass

from issue.dispatch import require_lane
from service import fields, integer, pack, text, texts


@dataclass(frozen=True)
class EmissionReceipt:
    round_id: str
    lane: str
    version: int
    dispatch_id: str
    sequence: int
    answer_id: str
    text: str
    question_ids: tuple[str, ...]


def decode_emission_receipt(payload):
    fields(payload, 'round_id', 'lane', 'version', 'dispatch_id', 'sequence',
           'answer_id', 'text', 'question_ids')
    return EmissionReceipt(
        round_id=text(payload['round_id']),
        lane=require_lane(text(payload['lane'])),
        version=integer(payload['version'], 1),
        dispatch_id=text(payload['dispatch_id']),
        sequence=integer(payload['sequence'], 1),
        answer_id=text(payload['answer_id']),
        text=text(payload['text']),
        question_ids=texts(payload['question_ids']),
    )


def save_first_receipt(db, first):
    db.execute('INSERT INTO first_receipts VALUES (?, ?, ?, ?, ?)', (
        first.round_id, first.lane, first.dispatch_id, first.sequence, pack(asdict(first)),
    ))


def receipt(db, round_id, lane, dispatch_id):
    row = db.execute('''SELECT receipt_json FROM first_receipts
        WHERE round_id = ? AND lane = ? AND dispatch_id = ?''', (round_id, lane, dispatch_id)).fetchone()
    if row is None:
        return None
    return decode_emission_receipt(json.loads(row['receipt_json']))


def list_receipts(db, round_id, lane):
    rows = db.execute('''SELECT receipt_json FROM first_receipts
        WHERE round_id = ? AND lane = ? ORDER BY actual_sequence''', (round_id, lane))
    return tuple(decode_emission_receipt(json.loads(row['receipt_json'])) for row in rows)
