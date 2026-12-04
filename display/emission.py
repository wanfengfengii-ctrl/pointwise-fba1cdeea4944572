from display.citation import locate_dispatch, reference_dispatch
from display.close import get_close_snapshot
from display.loading import advance_position, get_installation
from display.receipts import EmissionReceipt, receipt, save_first_receipt
from display.store import LANE_LOCK, lane_write
from service import Rejected


def emit(db, round_id, lane, dispatch_id):
    with LANE_LOCK:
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
            completed = installation.completed_position
            if completed >= len(installation.manifest.dispatches) or \
                    installation.manifest.dispatches[completed].dispatch_id != dispatch_id:
                belongs_to_lane = locate_dispatch(installation, dispatch_id) is not None
                raise Rejected('out_of_order' if belongs_to_lane else 'wrong_dispatch')
            dispatch = installation.manifest.dispatches[completed]
            first = EmissionReceipt(
                round_id=round_id,
                lane=lane,
                version=installation.manifest.version,
                dispatch_id=dispatch_id,
                sequence=completed + 1,
                answer_id=dispatch.answer_id,
                text=dispatch.text,
                question_ids=dispatch.question_ids,
                display_kind='body' if reference_dispatch(installation, dispatch) else None,
            )
            save_first_receipt(db, first)
            advance_position(db, installation)
            return first
