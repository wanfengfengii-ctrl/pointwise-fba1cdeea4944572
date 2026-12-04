from dataclasses import dataclass


@dataclass(frozen=True)
class BodyCommitment:
    round_id: str
    lane: str
    dispatch_id: str
    basis_lane: str
    basis_dispatch_id: str
    basis_kind: str

    def to_payload(self):
        # The close piece must carry the local dispatch; the remaining fields
        # let the host reconcile the cited basis against actual evidence.
        return {
            'dispatch_id': self.dispatch_id,
            'basis_lane': self.basis_lane,
            'basis_dispatch_id': self.basis_dispatch_id,
            'basis_kind': self.basis_kind,
        }


def add_commitment(db, commitment):
    db.execute('INSERT OR IGNORE INTO body_commitments VALUES (?, ?, ?, ?, ?, ?)', (
        commitment.round_id, commitment.lane, commitment.dispatch_id,
        commitment.basis_lane, commitment.basis_dispatch_id, commitment.basis_kind,
    ))


def get_commitment(db, round_id, lane, dispatch_id):
    row = db.execute('''SELECT round_id, lane, dispatch_id, basis_lane, basis_dispatch_id, basis_kind
        FROM body_commitments WHERE round_id = ? AND lane = ? AND dispatch_id = ?''',
                     (round_id, lane, dispatch_id)).fetchone()
    if row is None:
        return None
    return BodyCommitment(**dict(row))


def list_commitments(db, round_id, lane):
    rows = db.execute('''SELECT round_id, lane, dispatch_id, basis_lane, basis_dispatch_id, basis_kind
        FROM body_commitments WHERE round_id = ? AND lane = ? ORDER BY dispatch_id''',
                      (round_id, lane))
    return tuple(BodyCommitment(**dict(row)) for row in rows)
