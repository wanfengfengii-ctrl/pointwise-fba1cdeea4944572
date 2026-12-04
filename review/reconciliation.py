from dataclasses import dataclass

from intake.questions import list_accepted_questions
from issue.dispatch import LANES
from issue.host_store import host_write
from issue.playlists import find_round_playlist
from review.archive import Folio, encode_folio, get_sealed_folio, get_verified_closes, save_verified_close, seal_folio
from review.close_evidence import verify_close_result, verify_cross_lane_references
from review.coverage import calculate_coverage
from service import Rejected


@dataclass(frozen=True)
class ReconciliationResult:
    status: str
    missing_lanes: tuple[str, ...]
    folio: Folio | None = None

    def to_payload(self):
        return {
            'status': self.status,
            'missing_lanes': self.missing_lanes,
            'folio': encode_folio(self.folio) if self.folio is not None else None,
        }


def reconcile(db, round_id, folio_id, closes):
    with host_write(db):
        snapshot = find_round_playlist(db, round_id)
        if snapshot is None:
            raise Rejected('playlist_not_found', 404)
        known = get_verified_closes(db, round_id, folio_id)
        additions = {}
        for result in closes:
            # Per-lane evidence (round, version, lane, prefix, provenance) is
            # validated before any write; rejected requests change nothing.
            verified = verify_close_result(snapshot, result)
            old = known.get(result.lane) or additions.get(result.lane)
            if old is None:
                additions[result.lane] = verified
            elif old != verified:
                raise Rejected('evidence_conflict')
        original = get_sealed_folio(db, round_id, folio_id)
        if original is not None:
            return ReconciliationResult('sealed', (), original)
        for verified in additions.values():
            save_verified_close(db, folio_id, verified)
        known.update(additions)
        missing = tuple(lane for lane in LANES if lane not in known)
        if missing:
            return ReconciliationResult('pending', missing)
        complete = {lane: known[lane].result for lane in LANES}
        # Cross-lane reference credit needs both original close pieces.
        verify_cross_lane_references(snapshot, complete)
        questions = list_accepted_questions(db, round_id)
        folio = Folio(
            round_id=round_id,
            folio_id=folio_id,
            version=snapshot.version,
            closes=complete,
            coverage=calculate_coverage(questions, known),
        )
        seal_folio(db, folio)
        return ReconciliationResult('sealed', (), folio)
