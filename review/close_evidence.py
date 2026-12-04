from dataclasses import dataclass

from display.close import CloseResult
from display.receipts import EmissionReceipt
from issue.dispatch import LANES
from issue.installation import build_lane_manifest
from service import Rejected


@dataclass(frozen=True)
class VerifiedClose:
    result: CloseResult


def verify_close_result(snapshot, result):
    if result.round_id != snapshot.round_id or result.version != snapshot.version:
        raise Rejected('invalid_evidence', 400)
    manifest = build_lane_manifest(snapshot, result.lane)
    other_lane = 'waiting' if result.lane == 'hall' else 'hall'
    peer_manifest = build_lane_manifest(snapshot, other_lane)
    peer_dispatch_ids = {dispatch.dispatch_id for dispatch in peer_manifest.dispatches}
    if result.cutoff != len(result.receipts) or result.cutoff > len(manifest.dispatches):
        raise Rejected('invalid_evidence', 400)
    reference = manifest.reference
    reference_answer = reference.answer_id if reference is not None else None
    local_ids = {dispatch.dispatch_id for dispatch in manifest.dispatches}
    commitment_ids = set()
    for sequence, first in enumerate(result.receipts, start=1):
        dispatch = manifest.dispatches[sequence - 1]
        is_reference_item = reference is not None and dispatch.answer_id == reference_answer
        expected = EmissionReceipt(
            round_id=snapshot.round_id,
            lane=result.lane,
            version=snapshot.version,
            dispatch_id=dispatch.dispatch_id,
            sequence=sequence,
            answer_id=dispatch.answer_id,
            text=dispatch.text,
            question_ids=dispatch.question_ids,
        )
        if is_reference_item:
            # The reference item may appear either as its body or as a
            # reference first receipt; all other items are ordinary bodies.
            body_expected = EmissionReceipt(
                **{**expected.__dict__, 'display_kind': 'body'}
            )
            if first == expected or first == body_expected:
                continue
            if first.display_kind != 'reference' or first.text != reference.text \
                    or first.answer_id != dispatch.answer_id \
                    or first.question_ids != dispatch.question_ids \
                    or first.reference_basis is None:
                raise Rejected('invalid_evidence', 400)
            basis = first.reference_basis
            expected_peer_id = peer_manifest.dispatches[sequence - 1].dispatch_id
            if basis.lane != other_lane or basis.dispatch_id != expected_peer_id:
                raise Rejected('invalid_evidence', 400)
            if basis.kind not in ('receipt', 'promise'):
                raise Rejected('invalid_evidence', 400)
            continue
        if first != expected:
            raise Rejected('invalid_evidence', 400)
    for commitment in result.body_commitments:
        if commitment.dispatch_id not in local_ids:
            raise Rejected('invalid_evidence', 400)
        if commitment.basis_lane != other_lane or commitment.basis_dispatch_id not in peer_dispatch_ids:
            raise Rejected('invalid_evidence', 400)
        if commitment.dispatch_id in commitment_ids:
            raise Rejected('invalid_evidence', 400)
        commitment_ids.add(commitment.dispatch_id)
        dispatch = next(item for item in manifest.dispatches
                        if item.dispatch_id == commitment.dispatch_id)
        if dispatch.answer_id != reference_answer:
            raise Rejected('invalid_evidence', 400)
        position = next(index for index, item in enumerate(manifest.dispatches, start=1)
                        if item.dispatch_id == commitment.dispatch_id)
        if commitment.basis_dispatch_id != peer_manifest.dispatches[position - 1].dispatch_id:
            raise Rejected('invalid_evidence', 400)
    # A reference receipt itself means the lane never committed to a body for
    # the same dispatch.
    referenced_ids = {
        first.dispatch_id for first in result.receipts if first.display_kind == 'reference'
    }
    if referenced_ids & commitment_ids:
        raise Rejected('invalid_evidence', 400)
    return VerifiedClose(result)


def verify_cross_lane_references(snapshot, closes):
    from issue.dispatch import LANES
    reference = snapshot.reference
    if reference is None:
        for result in closes.values():
            if any(first.display_kind is not None for first in result.receipts) \
                    or result.body_commitments:
                raise Rejected('invalid_evidence', 400)
        return
    manifests = {lane: build_lane_manifest(snapshot, lane) for lane in LANES}
    dispatch_by_answer = {}
    for lane, manifest in manifests.items():
        for dispatch in manifest.dispatches:
            if dispatch.answer_id == reference.answer_id:
                dispatch_by_answer[lane] = dispatch
    if set(dispatch_by_answer) != set(LANES):
        raise Rejected('invalid_evidence', 400)
    referenced_lanes = [
        lane for lane, result in closes.items()
        if any(first.display_kind == 'reference' for first in result.receipts)
    ]
    if len(referenced_lanes) > 1:
        raise Rejected('invalid_evidence', 400)
    for lane, result in closes.items():
        other = 'waiting' if lane == 'hall' else 'hall'
        other_result = closes[other]
        other_bodies = {
            first.dispatch_id: first
            for first in other_result.receipts
            if first.display_kind != 'reference'
        }
        other_dispatch = dispatch_by_answer[other]
        for first in result.receipts:
            if first.display_kind != 'reference':
                continue
            basis = first.reference_basis
            if basis.lane != other or basis.dispatch_id != other_dispatch.dispatch_id:
                raise Rejected('invalid_evidence', 400)
            body = other_bodies.get(basis.dispatch_id)
            if body is None or body.answer_id != reference.answer_id or body.text != other_dispatch.text:
                raise Rejected('invalid_evidence', 400)
            matching = next((item for item in other_result.body_commitments
                             if item.dispatch_id == basis.dispatch_id), None)
            if basis.kind == 'promise':
                if matching is None or matching.basis_lane != lane \
                        or matching.basis_dispatch_id != first.dispatch_id:
                    raise Rejected('invalid_evidence', 400)
            elif matching is not None:
                raise Rejected('invalid_evidence', 400)
        # Every promise recorded on this lane must back a reference first
        # receipt held by the other lane; a promise without that reference
        # cannot be credited.
        for commitment in result.body_commitments:
            cited = any(
                first.display_kind == 'reference'
                and first.reference_basis.kind == 'promise'
                and first.reference_basis.dispatch_id == commitment.dispatch_id
                and first.dispatch_id == commitment.basis_dispatch_id
                and first.reference_basis.lane == result.lane
                for first in other_result.receipts
            )
            if not cited:
                raise Rejected('invalid_evidence', 400)
