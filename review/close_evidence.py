from dataclasses import dataclass

from display.close import CloseResult
from display.receipts import EmissionReceipt
from issue.installation import build_lane_manifest
from service import Rejected


@dataclass(frozen=True)
class VerifiedClose:
    result: CloseResult


def verify_close_result(snapshot, result):
    if result.round_id != snapshot.round_id or result.version != snapshot.version:
        raise Rejected('invalid_evidence', 400)
    manifest = build_lane_manifest(snapshot, result.lane)
    if result.cutoff != len(result.receipts) or result.cutoff > len(manifest.dispatches):
        raise Rejected('invalid_evidence', 400)
    for sequence, first in enumerate(result.receipts, start=1):
        dispatch = manifest.dispatches[sequence - 1]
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
        if first != expected:
            raise Rejected('invalid_evidence', 400)
    return VerifiedClose(result)
