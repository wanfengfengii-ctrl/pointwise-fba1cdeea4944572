from display.body_commitments import BodyCommitment, add_commitment, get_commitment
from display.close import get_close_snapshot
from display.loading import advance_position, get_installation
from display.peering import find_peer, other_lane, peer_post
from display.receipts import (EmissionReceipt, ReferenceBasis, receipt, save_first_receipt)
from display.store import LANE_LOCK, lane_write
from service import Rejected, pack


def locate_dispatch(installation, dispatch_id):
    for item in installation.manifest.dispatches:
        if item.dispatch_id == dispatch_id:
            return item
    return None


def reference_dispatch(installation, dispatch):
    reference = installation.manifest.reference
    return reference is not None and dispatch.answer_id == reference.answer_id


def remember_request(db, request_id, round_id, lane, dispatch_id):
    db.execute('INSERT INTO cite_requests VALUES (?, ?, ?, ?)',
               (request_id, round_id, lane, dispatch_id))


def find_request(db, request_id):
    row = db.execute('''SELECT round_id, lane, dispatch_id FROM cite_requests
        WHERE request_id = ?''', (request_id,)).fetchone()
    return None if row is None else dict(row)


def cite(db, store_path, round_id, lane, dispatch_id, request_id):
    with LANE_LOCK:
        with lane_write(db):
            stored = find_request(db, request_id)
            if stored is not None:
                if (stored['round_id'], stored['lane'], stored['dispatch_id']) != (round_id, lane, dispatch_id):
                    raise Rejected('request_conflict')
                original = receipt(db, round_id, lane, dispatch_id)
                if original is not None:
                    return original
                raise Rejected('request_conflict')
            installation = get_installation(db, round_id)
            if installation is None:
                raise Rejected('not_installed', 404)
            if installation.manifest.lane != lane:
                raise Rejected('wrong_lane', 400)
            dispatch = locate_dispatch(installation, dispatch_id)
            if dispatch is None:
                raise Rejected('wrong_dispatch')
            if get_close_snapshot(db, round_id) is not None:
                raise Rejected('lane_closed')
            if get_commitment(db, round_id, lane, dispatch_id) is not None:
                raise Rejected('body_committed')
            local_first = receipt(db, round_id, lane, dispatch_id)
            if local_first is not None:
                # An already displayed item never turns into a reference.
                raise Rejected('out_of_order')
            if not reference_dispatch(installation, dispatch):
                raise Rejected('not_referenceable')
            completed = installation.completed_position
            if dispatch.position != completed + 1:
                raise Rejected('out_of_order')
            reference = installation.manifest.reference
            peer = find_peer(store_path, round_id, lane)
            if peer is None:
                raise Rejected('peer_unavailable', 202)
            peer_body = {
                'round_id': round_id,
                'lane': other_lane(lane),
                'dispatch_id': _peer_dispatch_id(installation, lane, dispatch.position),
                'requester_lane': lane,
            }
            status, answer = peer_post(peer.port, '/peer/basis', peer_body)
            if status == 202:
                raise Rejected(answer.get('error', 'reference_pending'), 202)
            if status != 200:
                raise Rejected(answer.get('error', 'reference_unavailable'), status)
            kind = answer['kind']
            if kind not in ('receipt', 'promise'):
                raise Rejected('peer_unavailable', 202)
            basis = ReferenceBasis(
                lane=answer['lane'],
                dispatch_id=answer['dispatch_id'],
                kind=kind,
            )
            first = EmissionReceipt(
                round_id=round_id,
                lane=lane,
                version=installation.manifest.version,
                dispatch_id=dispatch_id,
                sequence=completed + 1,
                answer_id=dispatch.answer_id,
                text=reference.text,
                question_ids=dispatch.question_ids,
                display_kind='reference',
                reference_basis=basis,
            )
            save_first_receipt(db, first)
            advance_position(db, installation)
            remember_request(db, request_id, round_id, lane, dispatch_id)
            return first


def _peer_dispatch_id(installation, lane, position):
    # Dispatch ids are self-describing packs [round, version, lane, position].
    return pack([installation.manifest.round_id, installation.manifest.version,
                 other_lane(lane), position])


def peer_basis(db, round_id, lane, dispatch_id, requester_lane):
    acquired = LANE_LOCK.acquire(blocking=False)
    if not acquired:
        raise Rejected('reference_pending', 202)
    try:
        with lane_write(db):
            if requester_lane != other_lane(lane):
                raise Rejected('wrong_lane', 400)
            installation = get_installation(db, round_id)
            if installation is None:
                raise Rejected('not_installed', 404)
            dispatch = locate_dispatch(installation, dispatch_id)
            if dispatch is None:
                raise Rejected('wrong_dispatch')
            first = receipt(db, round_id, lane, dispatch_id)
            if first is not None:
                if first.display_kind == 'reference':
                    # We already cited the peer for this item: only one
                    # reference first receipt may exist per answer.
                    raise Rejected('reference_taken')
                return {
                    'lane': lane,
                    'dispatch_id': dispatch_id,
                    'kind': 'receipt',
                }
            if get_close_snapshot(db, round_id) is not None:
                raise Rejected('peer_closed')
            commitment = get_commitment(db, round_id, lane, dispatch_id)
            if commitment is None:
                commitment = BodyCommitment(
                    round_id=round_id,
                    lane=lane,
                    dispatch_id=dispatch_id,
                    basis_lane=requester_lane,
                    basis_dispatch_id=_peer_dispatch_id(installation, lane, dispatch.position),
                    basis_kind='promise',
                )
                add_commitment(db, commitment)
            return {
                'lane': lane,
                'dispatch_id': dispatch_id,
                'kind': 'promise',
            }
    finally:
        LANE_LOCK.release()
