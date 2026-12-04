from display.close import get_close_snapshot
from display.loading import advance_position, get_installation, get_next_dispatch
from display.receipts import EmissionReceipt, receipt, save_first_receipt
from display.store import lane_write
from service import Rejected


def emit(db, round_id, lane, dispatch_id):
    with lane_write(db):
        original = receipt(db, round_id, lane, dispatch_id)
        if original is not None:
            return original
        installation = get_installation(db, round_id)
        if installation is None:
            raise Rejected('not_installed', 404)
        if installation.manifest.lane != lane:
            raise Rejected('wrong_lane', 400)
        if get_close_snapshot(db, round_id) is not None:
            raise Rejected('lane_closed')
        dispatch = get_next_dispatch(installation)
        if dispatch is None or dispatch.dispatch_id != dispatch_id:
            belongs_to_lane = any(item.dispatch_id == dispatch_id for item in installation.manifest.dispatches)
            raise Rejected('out_of_order' if belongs_to_lane else 'wrong_dispatch')
        first = EmissionReceipt(
            round_id=round_id,
            lane=lane,
            version=installation.manifest.version,
            dispatch_id=dispatch_id,
            sequence=installation.completed_position + 1,
            answer_id=dispatch.answer_id,
            text=dispatch.text,
            question_ids=dispatch.question_ids,
        )
        save_first_receipt(db, first)
        advance_position(db, installation)
        return first
