import json
from dataclasses import dataclass

from display.body_commitments import BodyCommitment, list_commitments
from display.loading import get_installation
from display.receipts import EmissionReceipt, decode_emission_receipt, encode_receipt, list_receipts
from display.store import LANE_LOCK, lane_write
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
    body_commitments: tuple = ()


def encode_close_result(result):
    payload = {
        'round_id': result.round_id,
        'lane': result.lane,
        'version': result.version,
        'close_id': result.close_id,
        'cutoff': result.cutoff,
        'receipts': [encode_receipt(first) for first in result.receipts],
    }
    if result.body_commitments:
        payload['body_commitments'] = [item.to_payload() for item in result.body_commitments]
    return payload


def decode_body_commitment(payload):
    fields(payload, 'dispatch_id', 'basis_lane', 'basis_dispatch_id', 'basis_kind')
    kind = text(payload['basis_kind'])
    if kind not in ('receipt', 'promise'):
        raise Rejected('invalid_evidence', 400)
    return BodyCommitment(
        round_id=None,
        lane=None,
        dispatch_id=text(payload['dispatch_id']),
        basis_lane=require_lane(text(payload['basis_lane'])),
        basis_dispatch_id=text(payload['basis_dispatch_id']),
        basis_kind=kind,
    )


def decode_close_result(payload):
    if not isinstance(payload, dict):
        raise Rejected('invalid_evidence', 400)
    allowed = {'round_id', 'lane', 'version', 'close_id', 'cutoff', 'receipts', 'body_commitments'}
    required = {'round_id', 'lane', 'version', 'close_id', 'cutoff', 'receipts'}
    if not payload.keys() <= allowed or not required <= payload.keys():
        raise Rejected('invalid_evidence', 400)
    commitments = tuple(
        decode_body_commitment(value) for value in array(payload.get('body_commitments', []))
    )
    return CloseResult(
        round_id=text(payload['round_id']),
        lane=require_lane(text(payload['lane'])),
        version=integer(payload['version'], 1),
        close_id=text(payload['close_id']),
        cutoff=integer(payload['cutoff']),
        receipts=tuple(decode_emission_receipt(value) for value in array(payload['receipts'])),
        body_commitments=commitments,
    )


def get_close_snapshot(db, round_id):
    row = db.execute('SELECT close_json FROM lane_closes WHERE round_id = ?', (round_id,)).fetchone()
    if row is None:
        return None
    return decode_close_result(json.loads(row['close_json']))


def close(db, round_id, lane, close_id):
    with LANE_LOCK:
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
            if result is not None:
                if request is None:
                    db.execute('INSERT INTO close_requests VALUES (?, ?)', (close_id, round_id))
                return result
            firsts = list_receipts(db, round_id, lane)
            displayed = {first.dispatch_id for first in firsts}
            outstanding = tuple(
                commitment for commitment in list_commitments(db, round_id, lane)
                if commitment.dispatch_id not in displayed
            )
            if outstanding:
                raise Rejected('body_committed')
            cutoff = firsts[-1].sequence if firsts else 0
            commitments = list_commitments(db, round_id, lane)
            result = CloseResult(round_id, lane, installation.manifest.version,
                                 close_id, cutoff, firsts, commitments)
            db.execute('INSERT INTO lane_closes VALUES (?, ?)', (round_id, pack(encode_close_result(result))))
            db.execute('INSERT INTO close_requests VALUES (?, ?)', (close_id, round_id))
            return result
