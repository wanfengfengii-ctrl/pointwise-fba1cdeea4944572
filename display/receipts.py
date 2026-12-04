import json
from dataclasses import asdict, dataclass
from typing import Optional

from issue.dispatch import require_lane
from service import Rejected, fields, integer, pack, text, texts


@dataclass(frozen=True)
class ReferenceBasis:
    lane: str
    dispatch_id: str
    kind: str  # 'receipt' or 'promise'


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
    display_kind: Optional[str] = None
    reference_basis: Optional[ReferenceBasis] = None


def decode_reference_basis(payload):
    fields(payload, 'lane', 'dispatch_id', 'kind')
    lane = require_lane(text(payload['lane']))
    dispatch_id = text(payload['dispatch_id'])
    kind = text(payload['kind'])
    if kind not in ('receipt', 'promise'):
        raise Rejected('invalid_evidence', 400)
    return ReferenceBasis(lane, dispatch_id, kind)


def encode_receipt(first):
    payload = {
        'round_id': first.round_id,
        'lane': first.lane,
        'version': first.version,
        'dispatch_id': first.dispatch_id,
        'sequence': first.sequence,
        'answer_id': first.answer_id,
        'text': first.text,
        'question_ids': first.question_ids,
    }
    if first.display_kind is not None:
        payload['display_kind'] = first.display_kind
    if first.reference_basis is not None:
        payload['reference_basis'] = asdict(first.reference_basis)
    return payload


def decode_emission_receipt(payload):
    if not isinstance(payload, dict):
        raise Rejected('invalid_evidence', 400)
    allowed = {'round_id', 'lane', 'version', 'dispatch_id', 'sequence',
               'answer_id', 'text', 'question_ids', 'display_kind', 'reference_basis'}
    required = {'round_id', 'lane', 'version', 'dispatch_id', 'sequence',
                'answer_id', 'text', 'question_ids'}
    if not payload.keys() <= allowed or not required <= payload.keys():
        raise Rejected('invalid_evidence', 400)
    display_kind = payload.get('display_kind')
    basis_payload = payload.get('reference_basis')
    if display_kind not in (None, 'body', 'reference'):
        raise Rejected('invalid_evidence', 400)
    if (display_kind == 'reference') != (basis_payload is not None):
        raise Rejected('invalid_evidence', 400)
    basis = decode_reference_basis(basis_payload) if basis_payload is not None else None
    return EmissionReceipt(
        round_id=text(payload['round_id']),
        lane=require_lane(text(payload['lane'])),
        version=integer(payload['version'], 1),
        dispatch_id=text(payload['dispatch_id']),
        sequence=integer(payload['sequence'], 1),
        answer_id=text(payload['answer_id']),
        text=text(payload['text']),
        question_ids=texts(payload['question_ids']),
        display_kind=display_kind,
        reference_basis=basis,
    )


def save_first_receipt(db, first):
    db.execute('INSERT INTO first_receipts VALUES (?, ?, ?, ?, ?)', (
        first.round_id, first.lane, first.dispatch_id, first.sequence, pack(encode_receipt(first)),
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
